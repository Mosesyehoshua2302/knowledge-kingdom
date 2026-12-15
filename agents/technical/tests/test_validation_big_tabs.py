"""Tabs built in batches (spec 10) hold 4 to 24 cards, so Technical validation must not assume a card count."""
import pytest

from agents.technical import validation
from agents.technical.tests.test_validation import Model, card, reply, run


def long_tab(n):
    return [card(i, f"Question number {i} about topic{i} in detail", "c1") for i in range(1, n + 1)]


@pytest.mark.parametrize("n", [4, 20, 24])
def test_validation_covers_every_card_of_a_big_tab_inside_the_call_budget(n):
    out = run(long_tab(n), Model(default=reply("valid")))
    summary = out["metadata"]["validation"]
    assert [c["card_id"] for c in out["cards"]] == [f"tech-{i:04d}" for i in range(1, n + 1)]
    assert {c["validation"] for c in out["cards"]} == {"valid"}
    assert len(out["validation_log"]) == n
    # One check per valid card, so the default budget of 120 calls is nowhere near used.
    assert summary["model_calls"] == n and summary["budget_hit"] is False


def test_the_call_budget_covers_the_worst_case_for_24_cards():
    # Each card is checked at most MAX_CHECKS_PER_SLOT times. Replacements for a card draw on the same slot.
    assert validation.MAX_CALLS_PER_TAB >= 24 * validation.MAX_CHECKS_PER_SLOT


def test_validation_skips_answered_cards_in_a_20_card_tab():
    cards = long_tab(20)
    cards[4]["status"] = "cleared"
    cards[9]["status"] = "failed"
    out = run(cards, Model(default=reply("valid")))
    assert len(out["cards"]) == 20
    assert out["cards"][4] == cards[4] and out["cards"][9] == cards[9]
    assert out["metadata"]["validation"]["model_calls"] == 18
