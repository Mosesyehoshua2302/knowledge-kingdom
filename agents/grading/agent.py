"""Grading Agent: the debrief at the end of a session.

A fixed sequence, not a tool loop. Code reads the session and the user's last
five grades, computes every number (scores, comparison, deferred feedback), and
the model writes the rationale and the improvement plan around them. The output
is rejected when it disagrees with the computed numbers. The model gets one
retry with the problem list.

`handler(event)` takes only user_id and session_id from the invocation and
returns `{"grade": {...}}` or `{"error": ...}`. It writes nothing: the
WriteGrade step stores the grade.
"""
import json
import logging
from decimal import Decimal
from pathlib import Path

from agents.shared import guardrail, state, validate
from agents.shared.model import BedrockModel

from .feedback import attach_deferred_feedback
from .scoring import DOMAINS, answered_cards, compute_scores, latest_applied

PROMPT = (Path(__file__).parent / "prompt.txt").read_text().rstrip("\n")
log = logging.getLogger(__name__)
MODEL_ENV = "GRADING_MODEL_ID"
HISTORY_LIMIT = 5

REPLY_FORMAT = """REPLY FORMAT
Return one JSON object with exactly these keys: session_id, mode, readiness_score, domain_scores, rationale,
improvement_plan, comparison, deferred_feedback.
- session_id, mode, readiness_score, domain_scores and comparison.change, comparison.delta, comparison.previous_count:
  copy the COMPUTED values below exactly. Do not recalculate them.
- rationale: one paragraph.
- improvement_plan: {"weaknesses": [{"domain", "weakness", "practice", "retry_card_ids"}]}, at most three, using only
  card ids from this session.
- comparison.summary: one or two sentences on how this grade compares with the previous ones.
- deferred_feedback: return [] (it is attached separately)."""


class GradingError(Exception):
    """The model could not produce a grade that matches the computed numbers."""


def written_text(grade: dict) -> str:
    """The model-written parts of a grade: rationale, comparison summary and the plan."""
    parts = [grade.get("rationale") or "", (grade.get("comparison") or {}).get("summary") or ""]
    for w in (grade.get("improvement_plan") or {}).get("weaknesses") or []:
        parts += [w.get("weakness") or "", w.get("practice") or ""]
    return "\n".join(parts)


def _plain(value):
    """DynamoDB Decimals to int or float, for JSON."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def compare(readiness: int | None, previous: list[dict]) -> dict:
    """The comparison, in code. `previous` is newest first."""
    last = previous[0].get("readiness_score") if previous else None
    if readiness is None or last is None:
        return {"previous_count": len(previous), "change": "first_grade", "delta": None}
    delta = int(readiness) - int(last)
    change = "improved" if delta > 0 else "declined" if delta < 0 else "unchanged"
    return {"previous_count": len(previous), "change": change, "delta": delta}


def check_grade(grade: dict, session_id: str, mode: str, scores: dict, comparison: dict, card_ids: set[str]) -> list[str]:
    """Problems with a model grade, or [] when it matches the computed values."""
    problems = []
    if grade.get("session_id") != session_id:
        problems.append(f"session_id must be {session_id!r}")
    if grade.get("mode") != mode:
        problems.append(f"mode must be {mode!r}")
    if grade.get("readiness_score") != scores["readiness_score"]:
        problems.append(f"readiness_score must be {scores['readiness_score']}")
    if grade.get("domain_scores") != scores["domain_scores"]:
        problems.append(f"domain_scores must be {json.dumps(scores['domain_scores'])}")
    given = grade.get("comparison") or {}
    for key in ("previous_count", "change", "delta"):
        if given.get(key) != comparison[key]:
            problems.append(f"comparison.{key} must be {json.dumps(comparison[key])}")
    weaknesses = (grade.get("improvement_plan") or {}).get("weaknesses") or []
    if len(weaknesses) > 3:
        problems.append("improvement_plan has more than three weaknesses")
    for w in weaknesses:
        unknown = [c for c in w.get("retry_card_ids") or [] if c not in card_ids]
        if unknown:
            problems.append(f"retry_card_ids are not cards of this session: {unknown}")
    return problems


def _history(session: dict) -> list[dict]:
    latest = latest_applied(session)
    rows = []
    for card in session.get("flashcards") or []:
        attempt = latest.get(card.get("card_id"))
        row = {
            "card_id": card.get("card_id"),
            "domain": card.get("card_type"),
            "difficulty": card.get("difficulty"),
            "question": card.get("prompt_content"),
            "hint_used": bool(card.get("hint_used")),
            "status": card.get("status"),
            "parent_card_id": card.get("parent_card_id"),
        }
        if attempt:
            ev = attempt["evaluation"]
            row["transcript"] = attempt.get("transcript")
            row["evaluation"] = {
                k: ev.get(k) for k in ("outcome", "score", "criteria_met", "criteria_missed", "feedback")
            }
        rows.append(row)
    return rows


def _render(session_id: str, mode: str, session: dict, scores: dict, comparison: dict, previous: list[dict]) -> str:
    past = [
        {
            "graded_at": g.get("graded_at"),
            "readiness_score": g.get("readiness_score"),
            "domain_scores": g.get("domain_scores"),
            "mode": g.get("mode"),
        }
        for g in previous
    ]
    body = {
        "session_id": session_id,
        "mode": mode,
        "computed": {**scores, "comparison": comparison},
        "cards": _history(session),
        "previous_grades_newest_first": past,
    }
    return REPLY_FORMAT + "\n\nSESSION HISTORY\n" + json.dumps(body, default=_plain, indent=1)


def run_grade(user_id: str, session_id: str, session: dict, previous: list[dict], model) -> dict:
    mode = session.get("mode", "learning")
    scores = compute_scores(answered_cards(session))
    comparison = compare(scores["readiness_score"], previous)
    card_ids = {c.get("card_id") for c in session.get("flashcards") or []}
    user = _render(session_id, mode, session, scores, comparison, previous)
    problems: list[str] = []
    blocked = False
    for attempt in range(2):
        prompt = user if not problems else user + "\n\nYour last answer had these problems. Fix them and reply again:\n- " + "\n- ".join(problems)
        raw = model.complete(PROMPT, prompt)
        try:
            grade = validate.validate("grade", validate.parse_json(raw))
        except validate.SchemaError as exc:
            problems = [str(exc)]
            continue
        problems = check_grade(grade, session_id, mode, scores, comparison, card_ids)
        blocked = False
        if not problems:
            # Topics and content filters only. The scores are already checked against code, and
            # the plan's practice advice is not in the history, so contextual grounding would block it.
            verdict = guardrail.apply(written_text(grade), None)
            if not verdict.allowed:
                log.warning("guardrail blocked grade guardrail_id=%s", verdict.guardrail_id)
                blocked = True
                problems = ["a content check blocked the rationale or plan; rewrite them using only facts from the session history"]
        if not problems:
            # Deferred feedback comes from stored evaluations, never from the model.
            grade = {**grade, "deferred_feedback": attach_deferred_feedback(session)}
            return validate.validate("grade", grade)
    if blocked:
        raise GradingError("the grade text was blocked by the content check twice")
    raise GradingError("the model's grade did not match the computed scores: " + "; ".join(problems))


def handler(event: dict, model=None) -> dict:
    try:
        user_id, session_id = event["user_id"], event["session_id"]
        if not all(isinstance(v, str) and v.strip() for v in (user_id, session_id)):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        return {"error": "session not found"}
    try:
        previous = state.read_recent_grades(user_id, HISTORY_LIMIT)
    except Exception as exc:
        return {"error": f"could not read grading history: {type(exc).__name__}"}
    try:
        model = model or BedrockModel(MODEL_ENV)
        return {"grade": run_grade(user_id, session_id, session, previous, model)}
    except GradingError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}


def build_app():
    """AgentCore Runtime app. Imported lazily so local runs and tests need no SDK."""
    from bedrock_agentcore.runtime import BedrockAgentCoreApp

    app = BedrockAgentCoreApp()

    @app.entrypoint
    def invoke(payload: dict) -> str:
        return json.dumps(handler(payload), default=_plain)

    return app


if __name__ == "__main__":
    build_app().run()
