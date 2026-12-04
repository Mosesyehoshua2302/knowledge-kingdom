"""Spec 04 task 5: stub specialists."""
import pytest

from agents.shared.validate import validate
from agents.stubs.specialists import StubFailure, stub_specialist

TABS = ["technical", "behavioral", "experience", "company"]


@pytest.mark.parametrize("tab", TABS)
def test_cards_pass_the_schema(tab):
    out = stub_specialist(tab)
    validate("cards", {"cards": out["cards"]})
    assert len(out["cards"]) == 8
    assert {c["card_type"] for c in out["cards"]} == {tab}
    assert len({c["card_id"] for c in out["cards"]}) == 8


def test_only_company_returns_a_brief():
    assert "company_brief" in stub_specialist("company")
    for tab in TABS[:3]:
        assert "company_brief" not in stub_specialist(tab)


@pytest.mark.parametrize("tab", TABS)
def test_fail_raises(tab):
    with pytest.raises(StubFailure):
        stub_specialist(tab, fail=True)


def test_unknown_tab():
    with pytest.raises(ValueError):
        stub_specialist("grading")
