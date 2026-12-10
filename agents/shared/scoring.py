"""Readiness scoring, in code. The model never computes these numbers.

Each answered card counts for its score times a difficulty weight (basic 1,
intermediate 2, advanced 3). A hint cuts that card's score by 10 percent. A
domain score is the weighted average of its cards. The readiness score is the
mean of the domain scores that have answers, weighted by how many cards each
domain answered. Everything rounds half up, once, at the end. DynamoDB hands
back Decimal, so the maths uses Decimal throughout.
"""
from decimal import ROUND_HALF_UP, Decimal

DOMAINS = ("technical", "behavioral", "experience", "company")
WEIGHTS = {"basic": 1, "intermediate": 2, "advanced": 3}
HINT_FACTOR = Decimal("0.9")


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def latest_applied(session: dict) -> dict[str, dict]:
    """The latest applied attempt (with an evaluation) for each card of this session."""
    card_ids = {c.get("card_id") for c in session.get("flashcards") or []}
    latest: dict[str, dict] = {}
    for attempt in (session.get("attempts") or {}).values():
        if attempt.get("status") != "applied" or attempt.get("card_id") not in card_ids:
            continue
        if not isinstance(attempt.get("evaluation"), dict):
            continue
        seen = latest.get(attempt["card_id"])
        if seen is None or str(attempt.get("applied_at", "")) >= str(seen.get("applied_at", "")):
            latest[attempt["card_id"]] = attempt
    return latest


def answered_cards(session: dict) -> list[dict]:
    """The answered cards of a session row, in card order.

    A card is answered when it has an applied attempt. Follow-up cards are cards of their own.
    """
    latest = latest_applied(session)
    answered = []
    for card in session.get("flashcards") or []:
        attempt = latest.get(card.get("card_id"))
        if attempt is None or card.get("card_type") not in DOMAINS or card.get("difficulty") not in WEIGHTS:
            continue
        answered.append(
            {
                "card_id": card["card_id"],
                "card_type": card["card_type"],
                "difficulty": card["difficulty"],
                "score": attempt["evaluation"]["score"],
                "hint_used": bool(card.get("hint_used")),
            }
        )
    return answered


def compute_scores(answered: list[dict]) -> dict:
    """Return {domain_scores, readiness_score, answered_counts}. A domain with no answers is None."""
    totals = {d: Decimal(0) for d in DOMAINS}
    weights = {d: 0 for d in DOMAINS}
    counts = {d: 0 for d in DOMAINS}
    for card in answered:
        domain = card["card_type"]
        weight = WEIGHTS[card["difficulty"]]
        factor = HINT_FACTOR if card.get("hint_used") else Decimal(1)
        totals[domain] += Decimal(str(card["score"])) * factor * weight
        weights[domain] += weight
        counts[domain] += 1
    exact = {d: (totals[d] / weights[d] if weights[d] else None) for d in DOMAINS}
    present = [d for d in DOMAINS if exact[d] is not None]
    readiness = None
    if present:
        readiness = _round(sum(exact[d] * counts[d] for d in present) / sum(counts[d] for d in present))
    return {
        "domain_scores": {d: (None if exact[d] is None else _round(exact[d])) for d in DOMAINS},
        "readiness_score": readiness,
        "answered_counts": counts,
    }
