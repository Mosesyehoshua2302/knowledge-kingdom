"""Which cards a one-tab rebuild keeps (spec 10). Pure functions on a session row, no data access."""


def applied_card_ids(session: dict) -> set:
    """Card ids that have an applied attempt."""
    return {
        a.get("card_id")
        for a in (session.get("attempts") or {}).values()
        if isinstance(a, dict) and a.get("status") == "applied"
    }


def is_open(card: dict, applied: set) -> bool:
    """A card the user has not touched: not started, no hint used and no applied attempt."""
    return (
        card.get("status", "not_started") == "not_started"
        and not card.get("hint_used")
        and card.get("card_id") not in applied
    )


def answered_count(session: dict, tab: str) -> int:
    """Cards of this tab a rebuild keeps (every card that is not open)."""
    applied = applied_card_ids(session)
    return sum(1 for c in session.get("flashcards") or [] if c.get("tab") == tab and not is_open(c, applied))
