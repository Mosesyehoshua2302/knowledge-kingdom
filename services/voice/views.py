"""The response builder. It is the only place that decides what the client sees.

Every API response and every WebSocket event about a card or an answer is built
here from stored data. Fields are copied from an allow list, so a new field in
the stored record never reaches the client by accident. In Grill mode nothing
about the outcome, score, feedback, hint or criteria is returned, until the user
submits the tab. A submitted tab shows its deferred feedback, and no other tab does.
"""
OPEN = ("not_started", "in_progress")
CARD_FIELDS = ("card_id", "card_type", "tab", "difficulty", "prompt_content", "hint_used", "parent_card_id")

REASONS = {
    "empty_transcript": "We could not hear anything in that recording. Please record your answer again.",
    "too_long": "That recording is longer than 3 minutes. Please record a shorter answer.",
    "too_large": "That recording is too large. Please record a shorter answer.",
    "transcription_failed": "We could not transcribe that recording. Please record your answer again.",
    "specialist_unavailable": "This card cannot be evaluated yet. Your answer is saved, please try again later.",
    "evaluation_failed": "We could not evaluate that answer. Please try again.",
}


def card_view(card: dict, mode: str, submitted: bool = False) -> dict:
    """A card as the client may see it. The answer key (criteria) and context pointer stay server side.
    `submitted` is true when the card's tab has been submitted: Grill then shows how the card went, and no hint is offered.
    """
    out = {k: card[k] for k in CARD_FIELDS if k in card}
    status = card.get("status", "not_started")
    if mode != "learning" and status in ("cleared", "failed") and not submitted:
        status = "answered"  # Grill hides how the card went until the tab is submitted
    out["status"] = status
    out["hint_available"] = mode == "learning" and status in OPEN and not submitted
    return out


def progress_view(session: dict, tab: str) -> dict | None:
    """How far a tab being built has got: {percent, step, updated_at}. None once the tab is ready, in use or failed.
    Only a percent, a fixed label and a timestamp are returned, in either mode.
    A tab with no progress yet reports 0% and the session's last activity time, so the client can tell a stall.
    """
    if (session.get("tab_status") or {}).get(tab) not in (None, "provisioning"):
        return None
    stored = (session.get("tab_progress") or {}).get(tab)
    if stored:
        return {"percent": int(stored["percent"]), "step": stored["step"], "updated_at": stored.get("updated_at")}
    step = "Reading your documents" if session.get("index_status") == "indexing" else "Waiting to start"
    return {"percent": 0, "step": step, "updated_at": session.get("last_active_at")}


def feedback_visible(mode: str, evaluation: dict | None) -> bool:
    """Feedback is shown only in Learning mode and only when the stored record says it was not deferred."""
    return mode == "learning" and bool(evaluation) and evaluation.get("feedback_deferred") is False


def evaluation_event(mode: str, session_id: str, attempt: dict) -> dict:
    """Payload of `evaluation_ready`. Grill gets a neutral acknowledgement and nothing else."""
    base = {"session_id": session_id, "card_id": attempt.get("card_id"), "attempt_id": attempt.get("attempt_id")}
    evaluation = attempt.get("evaluation")
    if not feedback_visible(mode, evaluation):
        return {**base, "status": "received"}
    follow = evaluation.get("follow_up_card")
    return {
        **base,
        "status": "evaluated",
        "outcome": evaluation["outcome"],
        "score": int(evaluation["score"]),  # DynamoDB hands back Decimal
        "feedback": evaluation["feedback"],
        "criteria_met": evaluation["criteria_met"],
        "criteria_missed": evaluation["criteria_missed"],
        "follow_up_card": card_view(follow, mode) if follow else None,
    }


def failure_event(session_id: str, attempt: dict, reason: str) -> dict:
    """Payload of `evaluation_failed`. A reason code and a plain message, nothing from the evaluation."""
    return {
        "session_id": session_id,
        "card_id": attempt.get("card_id"),
        "attempt_id": attempt.get("attempt_id"),
        "reason": reason,
        "message": REASONS.get(reason, REASONS["evaluation_failed"]),
    }


def newest_applied(session: dict) -> dict[str, dict]:
    """The newest applied attempt for each card, with its id. The newest one is the one that counts."""
    newest: dict[str, dict] = {}
    for attempt_id, attempt in (session.get("attempts") or {}).items():
        if attempt.get("status") != "applied":
            continue
        seen = newest.get(attempt.get("card_id"))
        if seen is None or str(attempt.get("applied_at", "")) >= str(seen.get("applied_at", "")):
            newest[attempt.get("card_id")] = {**attempt, "attempt_id": attempt_id}
    return newest
def _answer_counts(session: dict) -> dict[str, int]:
    counts: dict[str, int] = {}
    for attempt in (session.get("attempts") or {}).values():
        if attempt.get("status") == "applied":
            counts[attempt.get("card_id")] = counts.get(attempt.get("card_id"), 0) + 1
    return counts
def revealed_evaluation(session_id: str, attempt: dict, mode: str) -> dict:
    """The evaluation of an answer on a submitted tab. Only called for a submitted tab, in either mode.
    Grill shows the held score and feedback but never the criteria, which are the answer key.
    """
    evaluation = attempt["evaluation"]
    grill = mode != "learning"
    return {
        "session_id": session_id,
        "card_id": attempt.get("card_id"),
        "attempt_id": attempt.get("attempt_id"),
        "status": "evaluated",
        "outcome": evaluation["outcome"],
        "score": int(evaluation["score"]),
        "feedback": evaluation["feedback"],
        "criteria_met": [] if grill else evaluation["criteria_met"],
        "criteria_missed": [] if grill else evaluation["criteria_missed"],
        "follow_up_card": None,
    }
def cards_view(session: dict, tab: str) -> list[dict]:
    """Cards of one tab. In Learning mode a settled card carries its evaluation, so a missed event can be recovered.
    On a submitted tab every answered card carries its evaluation, deferred feedback included.
    """
    mode = session.get("mode", "learning")
    submitted = (session.get("tab_status") or {}).get(tab) == "submitted"
    newest = newest_applied(session)
    counts = _answer_counts(session)
    out = []
    for card in session.get("flashcards") or []:
        if card.get("tab") != tab:
            continue
        view = card_view(card, mode, submitted)
        view["answers"] = counts.get(card.get("card_id"), 0)
        attempt = newest.get(card.get("card_id"))
        if attempt and isinstance(attempt.get("evaluation"), dict):
            if submitted:
                view["evaluation"] = revealed_evaluation(session.get("session_id"), attempt, mode)
            elif feedback_visible(mode, attempt.get("evaluation")):
                view["evaluation"] = evaluation_event(mode, session.get("session_id"), attempt)
        out.append(view)
    return out
def submit_view(session: dict, tab: str, score: int | None, answered: int, skipped: int) -> dict:
    """Response of POST .../submit. The tab is submitted, so its feedback is shown in either mode."""
    session_id = session.get("session_id")
    newest = newest_applied(session)
    feedback = []
    for card in session.get("flashcards") or []:
        attempt = newest.get(card.get("card_id"))
        if card.get("tab") != tab or not attempt or not isinstance(attempt.get("evaluation"), dict):
            continue
        entry = revealed_evaluation(session_id, attempt, session.get("mode", "learning"))
        feedback.append(
            {
                "card_id": entry["card_id"],
                "difficulty": card.get("difficulty"),
                "hint_used": bool(card.get("hint_used")),
                "outcome": entry["outcome"],
                "score": entry["score"],
                "feedback": entry["feedback"],
                "criteria_met": entry["criteria_met"],
                "criteria_missed": entry["criteria_missed"],
            }
        )
    return {"session_id": session_id, "tab": tab, "score": score, "answered": answered, "skipped": skipped, "feedback": feedback}
def hint_view(card: dict) -> dict:
    return {"card_id": card["card_id"], "hint": card["hint"], "hint_used": True}


def answer_ticket(attempt_id: str, upload: dict, limits: dict) -> dict:
    return {"attempt_id": attempt_id, "upload": upload, "limits": limits}
