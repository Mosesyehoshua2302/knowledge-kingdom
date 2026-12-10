"""SessionState writes for the voice loop. Every function takes user_id and session_id first.

Attempts live in the session row as `attempts.{attempt_id}`. The transcript and the
evaluation sit there, beside each other, and not in the Evaluation Result schema.
The attempt `status` moves: awaiting_upload -> processing -> transcribed -> applied,
or ends in failed_transcription, failed_evaluation or superseded.
A card can be answered again until its tab is submitted. The first applied attempt for a
card moves the tab's level and streak; later ones only change the card and topic coverage.
"""
import time

from agents.shared import difficulty, state, validate

from . import common
from .common import SUBMITTED, card_tab, tab_submitted

OPEN_CARD = ("not_started", "in_progress")
NEW_STATUS = {"cleared": "cleared", "failed": "failed", "follow_up": "in_progress"}
MAX_TOPICS = 10
MAX_TOPIC_CHARS = 80
_TRIES = 5
_ROW = state._ROW_EXISTS


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _check(user_id: str, session_id: str) -> None:
    for value in (user_id, session_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("user_id and session_id are required")


def _key(user_id: str, session_id: str) -> dict:
    return {"user_id": user_id, "session_id": session_id}


def _lost_condition(exc: Exception) -> bool:
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def find_card(session: dict, card_id: str) -> tuple[int, dict] | None:
    """Position and body of a card in the session's flashcard list."""
    for i, card in enumerate(session.get("flashcards") or []):
        if card.get("card_id") == card_id:
            return i, card
    return None


# Stops a write on a tab the user has submitted. Needs #t (the tab) and :submitted in the expression.
NOT_SUBMITTED = "(attribute_not_exists(tab_status.#t) OR tab_status.#t <> :submitted)"
def has_follow_up(session: dict, card_id: str) -> bool:
    return any(c.get("parent_card_id") == card_id for c in session.get("flashcards") or [])


# Attempts
def create_attempt(user_id: str, session_id: str, attempt_id: str, record: dict) -> bool:
    """Write a new attempt. Returns False when that attempt id already exists."""
    _check(user_id, session_id)
    table = state.table()
    table.update_item(
        Key=_key(user_id, session_id),
        UpdateExpression="SET attempts = if_not_exists(attempts, :empty)",
        ConditionExpression=_ROW,
        ExpressionAttributeValues={":empty": {}},
    )
    try:
        table.update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET attempts.#a = :r, last_active_at = :now",
            ConditionExpression=_ROW + " AND attribute_not_exists(attempts.#a)",
            ExpressionAttributeNames={"#a": attempt_id},
            ExpressionAttributeValues={":r": {**record, "created_at": now(), "updated_at": now()}, ":now": now()},
        )
    except Exception as exc:
        if _lost_condition(exc):
            return False
        raise
    return True


def get_attempt(user_id: str, session_id: str, attempt_id: str) -> dict:
    _check(user_id, session_id)
    return (state.read_session(user_id, session_id).get("attempts") or {}).get(attempt_id, {})


def claim_attempt(user_id: str, session_id: str, attempt_id: str) -> bool:
    """Move awaiting_upload to processing. Only one caller wins, so a repeated S3 event starts nothing."""
    _check(user_id, session_id)
    try:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET attempts.#a.#st = :p, attempts.#a.updated_at = :now",
            ConditionExpression=_ROW + " AND attempts.#a.#st = :aw",
            ExpressionAttributeNames={"#a": attempt_id, "#st": "status"},
            ExpressionAttributeValues={":p": "processing", ":aw": "awaiting_upload", ":now": now()},
        )
    except Exception as exc:
        if _lost_condition(exc):
            return False
        raise
    return True


def update_attempt(user_id: str, session_id: str, attempt_id: str, fields: dict, only_from: tuple = ()) -> bool:
    """Set fields on an existing attempt. `only_from` limits it to attempts in one of those statuses."""
    _check(user_id, session_id)
    names = {"#a": attempt_id, "#st": "status"}
    values = {":now": now()}
    sets = ["attempts.#a.updated_at = :now"]
    for n, (field, value) in enumerate({k: v for k, v in fields.items() if v is not None}.items()):
        names[f"#f{n}"] = field
        values[f":v{n}"] = value
        sets.append(f"attempts.#a.#f{n} = :v{n}")
    condition = _ROW + " AND attribute_exists(attempts.#a)"
    if only_from:
        condition += " AND attempts.#a.#st IN (" + ", ".join(f":o{n}" for n in range(len(only_from))) + ")"
        values.update({f":o{n}": s for n, s in enumerate(only_from)})
    try:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET " + ", ".join(sets),
            ConditionExpression=condition,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )
    except Exception as exc:
        if _lost_condition(exc):
            return False
        raise
    return True


def mark_card_in_progress(user_id: str, session_id: str, card_id: str) -> None:
    """A not_started card becomes in_progress when an answer arrives. Any other status is left alone."""
    session = state.read_session(user_id, session_id)
    found = find_card(session, card_id)
    if not found:
        return
    try:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression=f"SET flashcards[{found[0]}].#st = :ip",
            ConditionExpression=_ROW + f" AND flashcards[{found[0]}].card_id = :c AND flashcards[{found[0]}].#st = :ns",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":ip": "in_progress", ":ns": "not_started", ":c": card_id},
        )
    except Exception as exc:
        if not _lost_condition(exc):
            raise


# Hints
def mark_hint_used(user_id: str, session_id: str, card_id: str) -> bool:
    """Set hint_used on an open card, but only while the session is in Learning mode. False when nothing changed."""
    _check(user_id, session_id)
    found = find_card(state.read_session(user_id, session_id), card_id)
    if not found:
        return False
    i = found[0]
    try:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression=f"SET flashcards[{i}].hint_used = :t, last_active_at = :now",
            ConditionExpression=(
                _ROW + f" AND flashcards[{i}].card_id = :c AND flashcards[{i}].#st IN (:ns, :ip) AND #m = :learning AND " + NOT_SUBMITTED
            ),
            ExpressionAttributeNames={"#st": "status", "#m": "mode", "#t": card_tab(found[1])},
            ExpressionAttributeValues={
                ":t": True, ":c": card_id, ":ns": "not_started", ":ip": "in_progress", ":learning": "learning",
                ":now": now(), ":submitted": SUBMITTED,
            },
        )
    except Exception as exc:
        if _lost_condition(exc):
            return False
        raise
    return True


# Tab submit
def mark_tab_submitted(user_id: str, session_id: str, tab: str) -> bool:
    """Set the tab to submitted. False when the tab is not in a state that can be submitted. Safe to repeat."""
    _check(user_id, session_id)
    try:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET tab_status.#t = :submitted, last_active_at = :now",
            ConditionExpression=_ROW + " AND tab_status.#t IN (:r, :ip, :c)",
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues={":submitted": SUBMITTED, ":r": "ready", ":ip": "in_progress", ":c": "complete", ":now": now()},
        )
    except Exception as exc:
        if _lost_condition(exc):
            return False
        raise
    return True
# ApplyResult
def _topics(result: dict) -> list[str]:
    seen = []
    for topic in result.get("topics_covered") or []:
        text = " ".join(str(topic).lower().split())[:MAX_TOPIC_CHARS]
        if text and text not in seen:
            seen.append(text)
    return seen[:MAX_TOPICS]


def _ensure_maps(user_id: str, session_id: str, session: dict, tab: str) -> None:
    """Make sure the maps the main write reaches into exist, so nested paths never fail."""
    missing = [m for m in ("difficulty", "streak", "topic_coverage") if not isinstance(session.get(m), dict)]
    if missing:
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET " + ", ".join(f"{m} = if_not_exists({m}, :empty)" for m in missing),
            ConditionExpression=_ROW,
            ExpressionAttributeValues={":empty": {}},
        )
    if tab not in (session.get("difficulty") or {}) or tab not in (session.get("streak") or {}):
        state.table().update_item(
            Key=_key(user_id, session_id),
            UpdateExpression="SET difficulty.#t = if_not_exists(difficulty.#t, :lvl), streak.#t = if_not_exists(streak.#t, :zero)",
            ConditionExpression=_ROW,
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues={":lvl": difficulty.DEFAULT_LEVEL, ":zero": 0},
        )


def apply_result(user_id: str, session_id: str, attempt_id: str, result: dict, agent: str) -> dict:
    """Apply one validated evaluation to the session. Safe to call twice for the same attempt.

    Writes, in this order: the follow-up card (once, flagged on the attempt), then a
    single conditional update with the card status, the tab's level and streak,
    topic coverage and the attempt's `applied` mark. The condition checks the
    attempt is not applied yet, the tab is not submitted, the card still has the
    status we read and (for a first answer) the level and streak are what we
    computed from, so a repeat or a race changes nothing twice.
    Returns {"applied": bool, "reason": ...}.
    """
    _check(user_id, session_id)
    validate.validate("evaluation_result", result)
    outcome = result["outcome"]
    for _ in range(_TRIES):
        session = state.read_session(user_id, session_id)
        attempt = (session.get("attempts") or {}).get(attempt_id)
        if not attempt:
            raise LookupError("attempt not found")
        if attempt.get("status") == "applied":
            return {"applied": False, "reason": "already_applied"}
        if attempt.get("status") not in ("processing", "transcribed"):
            return {"applied": False, "reason": "attempt_not_open"}
        card_id = attempt["card_id"]
        if result["card_id"] != card_id:
            raise ValueError("evaluation is for a different card")
        found = find_card(session, card_id)
        if not found:
            raise LookupError("card not found")
        i, card = found
        tab = card_tab(card)
        if tab_submitted(session, tab):
            # The user submitted this tab while the answer was being evaluated. The tab stays as submitted.
            update_attempt(user_id, session_id, attempt_id, {"status": "superseded"}, only_from=("processing", "transcribed"))
            return {"applied": False, "reason": "tab_submitted"}
        # Only the first applied attempt for a card moves the level and streak. A re-answer does not.
        reanswer = any(
            other.get("status") == "applied" and other.get("card_id") == card_id and other_id != attempt_id
            for other_id, other in (session.get("attempts") or {}).items()
        )
        _ensure_maps(user_id, session_id, session, tab)
        old_level = (session.get("difficulty") or {}).get(tab, difficulty.DEFAULT_LEVEL)
        old_streak = int((session.get("streak") or {}).get(tab, 0))  # DynamoDB returns Decimal; the rule wants int
        if reanswer:
            level, streak = old_level, old_streak
        else:
            level, streak = difficulty.next_state(old_level, old_streak, outcome)
        names = {"#a": attempt_id, "#t": tab, "#st": "status"}
        # The card must still have the status we read, so two attempts settling one card cannot both count as the first.
        guard = f"{_ROW} AND flashcards[{i}].card_id = :cid AND flashcards[{i}].#st = :cur AND " + NOT_SUBMITTED
        base_values = {":cid": card_id, ":cur": card.get("status", "not_started"), ":applied": "applied", ":submitted": SUBMITTED}
        follow = result.get("follow_up_card")
        if outcome == "follow_up" and follow and not reanswer and not attempt.get("followup_added"):
            try:
                state.table().update_item(
                    Key=_key(user_id, session_id),
                    UpdateExpression="SET flashcards = list_append(flashcards, :fu), attempts.#a.followup_added = :t",
                    ConditionExpression=guard + " AND attempts.#a.#st <> :applied AND attribute_not_exists(attempts.#a.followup_added)",
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues={**base_values, ":fu": [{**follow, "tab": tab}], ":t": True},
                )
            except Exception as exc:
                if _lost_condition(exc):
                    continue  # re-read and decide again
                raise
        mode = session.get("mode", "learning")
        stored = {**result, "feedback_deferred": bool(result["feedback_deferred"]) or mode == "grill"}
        # A re-answer cannot open a follow-up, so a follow_up outcome there counts as a miss on the card.
        new_status = "failed" if reanswer and outcome == "follow_up" else NEW_STATUS[outcome]
        values = {**base_values, ":newstatus": new_status, ":now": now(), ":ev": stored, ":outcome": outcome}
        sets = [
            f"flashcards[{i}].#st = :newstatus",
            "last_active_at = :now",
            "attempts.#a.#st = :applied",
            "attempts.#a.evaluation = :ev",
            "attempts.#a.outcome = :outcome",
            "attempts.#a.applied_at = :now",
        ]
        for n, topic in enumerate(_topics(result)):
            names[f"#k{n}"] = topic
            values[f":k{n}"] = {"status": "covered", "agent": agent}
            sets.append(f"topic_coverage.#k{n} = if_not_exists(topic_coverage.#k{n}, :k{n})")
        condition = guard + " AND attempts.#a.#st <> :applied"
        if not reanswer:
            sets += ["difficulty.#t = :lvl", "streak.#t = :str"]
            values.update({":lvl": level, ":str": streak, ":oldlvl": old_level, ":oldstr": old_streak})
            condition += " AND difficulty.#t = :oldlvl AND streak.#t = :oldstr"
        try:
            state.table().update_item(
                Key=_key(user_id, session_id),
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression=condition,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except Exception as exc:
            if _lost_condition(exc):
                continue
            raise
        return {"applied": True, "outcome": outcome, "level": level, "streak": streak, "reanswer": reanswer}
    raise RuntimeError("could not apply the result: the session kept changing")
