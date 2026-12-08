"""Company brief schema: sourced and unknown facts, and the shapes it must refuse."""
import copy

import pytest

from agents.shared.validate import SchemaError, validate

UNKNOWN = {"text": None, "status": "unknown", "source": None, "date": None}
SOURCED = {"text": "Opened a lab.", "status": "sourced", "source": "https://news.example.com/a", "date": "2025-11-03"}
VALID = {"mission": SOURCED, "values": [], "products": [SOURCED], "recent_news": [UNKNOWN], "likely_themes": [UNKNOWN]}


def bad(**changes):
    out = copy.deepcopy(VALID)
    out.update(changes)
    return out


def test_valid_and_all_unknown_briefs_pass():
    validate("company_brief", VALID)
    validate("company_brief", bad(mission=UNKNOWN, products=[], likely_themes=[]))


@pytest.mark.parametrize(
    "payload",
    [
        bad(recent_news=[]),
        bad(mission={**SOURCED, "date": "2025-13-01"}),
        bad(mission={**SOURCED, "source": None}),
        bad(mission={**UNKNOWN, "text": "invented"}),
        bad(mission={"text": "x", "status": "sourced"}),
        bad(extra=[]),
    ],
)
def test_malformed_briefs_fail(payload):
    with pytest.raises(SchemaError):
        validate("company_brief", payload)
