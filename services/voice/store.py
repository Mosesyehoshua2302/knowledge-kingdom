"""SessionState writes for the voice loop. Every function takes user_id and session_id first.

Attempts live in the session row as `attempts.{attempt_id}`. The transcript and the
evaluation sit there, beside each other, and not in the Evaluation Result schema.
The attempt `status` moves: awaiting_upload -> processing -> transcribed -> applied,
or ends in failed_transcription, failed_evaluation or superseded.
"""
import time

from agents.shared import difficulty, state, validate

from . import common

OPEN_CARD = ("not_started", "in_progress")
NEW_STATUS = {"cleared": "cleared", "failed": "failed", "follow_up": "in_progress"}
MAX_TOPICS = 10
MAX_TOPIC_CHARS = 80
_TRIES = 5
_ROW = "attribute_exists(user_id) AND attribute_exists(session_id)"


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
                _ROW + f" AND flashcards[{i}].card_id = :c AND flashcards[{i}].#st IN (:ns, :ip) AND #m = :learning"
            ),
            ExpressionAttributeNames={"#st": "status", "#m": "mode"},
            ExpressionAttributeValues={":t": True, ":c": card_id, ":ns": "not_started", ":ip": "in_progress", ":learning": "learning", ":now": now()},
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
    attempt is not applied yet, the card is still open and the level and streak
    are what we computed from, so a repeat or a race changes nothing twice.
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
        if card.get("status") not in OPEN_CARD:
            # Another attempt already settled this card.
            update_attempt(user_id, session_id, attempt_id, {"status": "superseded"}, only_from=("processing", "transcribed"))
            return {"applied": False, "reason": "superseded"}
        tab = card.get("tab") or card.get("card_type")
        _ensure_maps(user_id, session_id, session, tab)
        old_level = (session.get("difficulty") or {}).get(tab, difficulty.DEFAULT_LEVEL)
        old_streak = int((session.get("streak") or {}).get(tab, 0))  # DynamoDB returns Decimal; the rule wants int
        level, streak = difficulty.next_state(old_level, old_streak, outcome)
        names = {"#a": attempt_id, "#t": tab, "#st": "status"}
        guard = (
            f"{_ROW} AND flashcards[{i}].card_id = :cid AND flashcards[{i}].#st IN (:ns, :ip)"
        )
        base_values = {":cid": card_id, ":ns": "not_started", ":ip": "in_progress", ":applied": "applied"}
        follow = result.get("follow_up_card")
        if outcome == "follow_up" and follow and not attempt.get("followup_added"):
            try:
                state.table().update_item(
                    Key=_key(user_id, session_id),
                    UpdateExpression="SET flashcards = list_append(flashcards, :fu), attempts.#a.followup_added = :t",
                    ConditionExpression=guard + " AND attempts.#a.#st <> :applied AND attribute_not_exists(attempts.#a.followup_added)",
                    ExpressionAttributeNames={"#a": attempt_id, "#st": "status"},
                    ExpressionAttributeValues={**base_values, ":fu": [{**follow, "tab": tab}], ":t": True},
                )
            except Exception as exc:
                if _lost_condition(exc):
                    continue  # re-read and decide again
                raise
        mode = session.get("mode", "learning")
        stored = {**result, "feedback_deferred": bool(result["feedback_deferred"]) or mode == "grill"}
        values = {
            **base_values,
            ":newstatus": NEW_STATUS[outcome],
            ":lvl": level,
            ":str": streak,
            ":oldlvl": old_level,
            ":oldstr": old_streak,
            ":now": now(),
            ":ev": stored,
            ":outcome": outcome,
        }
        sets = [
            f"flashcards[{i}].#st = :newstatus",
            "difficulty.#t = :lvl",
            "streak.#t = :str",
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
        try:
            state.table().update_item(
                Key=_key(user_id, session_id),
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression=guard + " AND attempts.#a.#st <> :applied AND difficulty.#t = :oldlvl AND streak.#t = :oldstr",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except Exception as exc:
            if _lost_condition(exc):
                continue
            raise
        return {"applied": True, "outcome": outcome, "level": level, "streak": streak}
    raise RuntimeError("could not apply the result: the session kept changing")
