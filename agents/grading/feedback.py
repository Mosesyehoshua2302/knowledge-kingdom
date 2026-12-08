"""Deferred feedback for the debrief. It comes from stored evaluations, never from the model."""
from .scoring import DOMAINS, latest_applied


def attach_deferred_feedback(session: dict) -> list[dict]:
    """Feedback saved with feedback_deferred true (Grill answers), verbatim, in card order.

    Feedback that was shown during practice is not repeated. The stored flag decides,
    not the session's current mode, so a session that switched modes is handled.
    """
    latest = latest_applied(session)
    out = []
    for card in session.get("flashcards") or []:
        attempt = latest.get(card.get("card_id"))
        if attempt is None or card.get("card_type") not in DOMAINS:
            continue
        evaluation = attempt["evaluation"]
        if evaluation.get("feedback_deferred") is True:
            out.append({"card_id": card["card_id"], "domain": card["card_type"], "feedback": evaluation["feedback"]})
    return out
