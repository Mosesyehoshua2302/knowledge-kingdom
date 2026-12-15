"""Behavioral Specialist: STAR-based questions on the JD's competencies.
A fixed sequence, not a tool loop: retrieve JD chunks (one query per competency
plus two general ones), then one model call. The company brief is optional. If
the Company tab failed, the Router sends `company_brief_missing` and the cards
come from the competencies alone; the result says so in `metadata`.
`handler(event)` has two actions, `generate` (default) and `evaluate`, as in the
other specialists. Generation writes nothing; WriteTab stores the cards.
"""
import json
import re
from itertools import permutations
from pathlib import Path
from agents.shared import state
from agents.shared.jd_tools import Context
from agents.shared.model import BedrockModel
from agents.shared.specialist import (
    Specialist,
    SpecialistError,
    batch_spec,
    card_count,
    focus_labels,
    focus_sources,
    order_key,
    trim_chunks,
)
from .tools import BehavioralTools
PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
GENERAL_QUERIES = ("responsibilities", "requirements")
MAX_CHUNKS = 40
MODEL_ENV = "BEHAVIORAL_MODEL_ID"
STAR = ("situation", "task", "action", "result")
MISSING_LINE = "COMPANY_BRIEF: missing, use the competencies alone"
def _has_word(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text, re.I) is not None
class BehavioralSpecialist(Specialist):
    card_type = "behavioral"
    id_prefix = "beh"
    own_prompt = PROMPT
    def __init__(self, model, competencies: list[str] | None = None):
        super().__init__(model)
        self.competencies = [c for c in (competencies or []) if c]
    def _names_competency(self, criterion: str) -> bool:
        if self.competencies:
            return any(c.lower() in criterion.lower() for c in self.competencies)
        return _has_word(criterion, "competency")
    def format_notes(self) -> str:
        """Spell out the STAR shape that extra_card_errors checks, so the model writes it first time."""
        if self.competencies:
            names = ", ".join(json.dumps(c) for c in self.competencies)
            fifth = f'"Competency: <one of these names, written exactly: {names}> ..."'
        else:
            fifth = '"Competency: ..."'
        return (
            "For behavioral cards, evaluation_criteria is exactly 5 strings in this order:\n"
            '  "Situation: ...", "Task: ...", "Action: ...", "Result: ...", ' + fifth
        )

    def extra_card_errors(self, card: dict, where: str) -> list[str]:
        """Five criteria: one each for S, T, A, R, plus one that names the competency."""
        criteria = card["evaluation_criteria"]
        if len(criteria) != 5:
            return [f"{where}: {len(criteria)} evaluation_criteria, behavioral cards need exactly 5 "
                    "(Situation, Task, Action, Result and the competency)"]
        for picks in permutations(range(5), 4):
            if all(_has_word(criteria[i], w) for i, w in zip(picks, STAR)):
                (rest,) = set(range(5)) - set(picks)
                if self._names_competency(criteria[rest]):
                    return []
        return [f"{where}: evaluation_criteria must name Situation, Task, Action and Result "
                "in one criterion each, plus one criterion that names the competency"]
    def render_generation(self, brief: dict, chunks: dict[str, str]) -> str:
        lines = ["COMPETENCIES", json.dumps(brief.get("competencies") or [], indent=2), ""]
        company = brief.get("company_brief")
        if company:
            lines += ["COMPANY_BRIEF", json.dumps(company, indent=2, default=str)]
        else:
            lines += [MISSING_LINE]
        lines += [
            "",
            *(["FOCUS_TOPICS", json.dumps(focus_labels(brief))] if focus_labels(brief) else []),
            "COVERED_TOPICS", json.dumps(brief.get("covered_topics") or []),
            "DIFFICULTY", str(brief.get("difficulty")),
            "MODE", str(brief.get("mode")),
            "",
            "CHUNKS",
        ]
        lines += [f"[{cid}] {chunks[cid]}" for cid in sorted(chunks, key=order_key)]
        return "\n".join(lines)
def _competency_names(brief: dict) -> list[str]:
    names = []
    for c in brief.get("competencies") or []:
        name = c.get("name") if isinstance(c, dict) else None
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names
def _gather(tools: BehavioralTools, names: list[str], brief: dict | None = None) -> dict[str, str]:
    """The user's focus topics first (label queries, then their source chunks), then the competencies and general
    queries. The source chunks are kept through the MAX_CHUNKS cut."""
    for label in focus_labels(brief or {}):
        tools.retrieve_jd(label)
    sources = focus_sources(brief or {})
    for chunk_id in sources:
        tools.fetch_jd_chunk(chunk_id)
    for name in names:
        tools.retrieve_jd(name)
    for query in GENERAL_QUERIES:
        tools.retrieve_jd(query)
    return trim_chunks(tools.retrieved, sources, MAX_CHUNKS)
def run_generate(ctx: Context, brief: dict, model, retriever=None, batch=None) -> dict:
    tools = BehavioralTools(ctx, brief, retriever)
    names = _competency_names(brief)
    try:
        chunks = _gather(tools, names, brief)
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    if not chunks:
        return {"error": "job description not found or empty for this session"}
    # The company brief comes from the Router's brief through the tool, not from a second read.
    company = tools.read_company_brief()
    seen = {**brief, "company_brief": company}
    try:
        cards = BehavioralSpecialist(model, names).generate_with_backups(seen, chunks, batch)[0]
    except SpecialistError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
    return {"cards": cards, "metadata": {"company_brief": "used" if company else "missing"}}
def run_evaluate(ctx: Context, card: dict, transcript: str, mode: str, model, retriever=None) -> dict:
    tools = BehavioralTools(ctx, {}, retriever)
    try:
        tools.retrieve_jd(str(card.get("prompt_content") or "responsibilities"))
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    try:
        return BehavioralSpecialist(model).evaluate(card, transcript, mode, dict(tools.retrieved))
    except (SpecialistError, ValueError) as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
def handler(event: dict, model=None, retriever=None) -> dict:
    try:
        user_id, session_id = event["user_id"], event["session_id"]
        if not all(isinstance(v, str) and v.strip() for v in (user_id, session_id)):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    action = event.get("action", "generate")
    if action not in ("generate", "evaluate"):
        return {"error": f"unknown action: {action!r}"}
    if action == "generate" and event.get("tab", "behavioral") != "behavioral":
        return {"error": "this agent only builds the behavioral tab"}
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        return {"error": "session not found"}
    ctx = Context(user_id, session_id)
    model = model or BedrockModel(MODEL_ENV)
    if action == "generate":
        brief = event.get("brief")
        if not isinstance(brief, dict):
            return {"error": "brief is required"}
        try:
            card_count(brief)
            batch = batch_spec(event.get("batch"))
        except ValueError as exc:
            return {"error": str(exc)}
        return run_generate(ctx, brief, model, retriever, batch)
    card, transcript = event.get("card"), event.get("transcript")
    if not isinstance(card, dict):
        return {"error": "card is required"}
    return run_evaluate(ctx, card, transcript, session.get("mode", "learning"), model, retriever)
def build_app():
    """AgentCore Runtime app. Imported lazily so local runs and tests need no SDK."""
    from bedrock_agentcore.runtime import BedrockAgentCoreApp
    app = BedrockAgentCoreApp()
    @app.entrypoint
    def invoke(payload: dict) -> str:
        return json.dumps(handler(payload))
    return app
if __name__ == "__main__":
    build_app().run()
