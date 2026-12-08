"""Stand-in specialists for local runs and tests. They are not deployed.

Each returns fixture cards that pass cards.schema.json. The real specialists
arrive with specs 05 and 08.
"""
PREFIX = {"technical": "tech", "behavioral": "beh", "experience": "exp", "company": "co"}
CARD_COUNT = 8

_UNKNOWN = {"text": None, "status": "unknown", "source": None, "date": None}
_FACT = {"status": "sourced", "source": "jd:fixture:about:0", "date": "2025-01-01"}
COMPANY_BRIEF = {
    "mission": {"text": "Fixture mission.", **_FACT},
    "values": [{"text": "Fixture value", **_FACT}],
    "products": [{"text": "Fixture product", **_FACT}],
    "recent_news": [_UNKNOWN],
    "likely_themes": [{"text": "Fixture theme", **_FACT}],
}


class StubFailure(Exception):
    """Raised by a stub told to fail, to exercise the failure path."""


def _card(tab: str, n: int) -> dict:
    return {
        "card_id": f"{PREFIX[tab]}-{n:04d}",
        "card_type": tab,
        "difficulty": "intermediate",
        "prompt_content": f"Fixture {tab} question {n}.",
        "evaluation_criteria": ["Concept one", "Concept two", "Concept three"],
        "hint": "Think about the core concept.",
        "hint_used": False,
        "context_pointer": f"fixture:{tab}:{n}",
        "status": "not_started",
        "parent_card_id": None,
    }


def stub_specialist(tab: str, fail: bool = False, brief: dict | None = None) -> dict:
    """Return {"cards": [...]} for `tab`. Company also returns `company_brief`."""
    if tab not in PREFIX:
        raise ValueError(f"unknown tab: {tab!r}")
    if fail:
        raise StubFailure(f"{tab} stub failed on purpose")
    out = {"cards": [_card(tab, n) for n in range(1, CARD_COUNT + 1)]}
    if tab == "company":
        out["company_brief"] = dict(COMPANY_BRIEF)
    return out
