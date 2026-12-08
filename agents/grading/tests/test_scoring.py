"""Scoring and deferred feedback: pure functions, table tests."""
from decimal import Decimal

import pytest

from agents.grading.feedback import attach_deferred_feedback
from agents.grading.scoring import answered_cards, compute_scores


def card(card_type="technical", difficulty="intermediate", score=80, hint=False, cid="c"):
    return {"card_id": cid, "card_type": card_type, "difficulty": difficulty, "score": score, "hint_used": hint}


@pytest.mark.parametrize(
    "cards, expected",
    [
        ([card(difficulty="basic", score=100), card(difficulty="advanced", score=0)], 25),  # (100*1 + 0*3) / 4
        ([card(difficulty="intermediate", score=90), card(difficulty="basic", score=60)], 80),  # (180 + 60) / 3
        ([card(difficulty="advanced", score=100, hint=True)], 90),
        ([card(score=75, hint=True)], 68),  # 67.5 rounds half up
        ([card(score=75), card(score=76)], 76),  # 75.5 rounds half up
        ([card(score=Decimal("85"), difficulty="advanced"), card(score=Decimal("70"), difficulty="basic")], 81),  # 325/4 = 81.25
    ],
)
def test_domain_score(cards, expected):
    assert compute_scores(cards)["domain_scores"]["technical"] == expected


def test_domain_without_answers_is_null_and_left_out_of_readiness():
    out = compute_scores([card("technical", score=80)])
    assert out["domain_scores"] == {"technical": 80, "behavioral": None, "experience": None, "company": None}
    assert out["readiness_score"] == 80
    assert out["answered_counts"] == {"technical": 1, "behavioral": 0, "experience": 0, "company": 0}


def test_readiness_is_weighted_by_answered_count():
    cards = [card("technical", score=90, cid="a"), card("technical", score=90, cid="b"), card("technical", score=90, cid="c"), card("behavioral", score=50, cid="d")]
    out = compute_scores(cards)
    assert out["domain_scores"]["technical"] == 90 and out["domain_scores"]["behavioral"] == 50
    assert out["readiness_score"] == 80  # (90*3 + 50*1) / 4


def test_readiness_rounds_half_up():
    out = compute_scores([card("technical", score=61, cid="a"), card("behavioral", score=60, cid="b")])
    assert out["readiness_score"] == 61  # 60.5


def test_nothing_answered_gives_all_null():
    out = compute_scores([])
    assert out["readiness_score"] is None
    assert set(out["domain_scores"].values()) == {None}


def test_decimal_input_gives_int_output():
    out = compute_scores([card(score=Decimal("77"), difficulty="advanced")])
    assert out["domain_scores"]["technical"] == 77 and type(out["readiness_score"]) is int


def _session():
    def ev(score, deferred, text):
        return {"score": score, "feedback": text, "feedback_deferred": deferred, "outcome": "cleared"}

    return {
        "mode": "learning",
        "flashcards": [
            {"card_id": "t1", "card_type": "technical", "difficulty": "basic", "hint_used": True},
            {"card_id": "b1", "card_type": "behavioral", "difficulty": "advanced", "hint_used": False},
            {"card_id": "b1-f", "card_type": "behavioral", "difficulty": "advanced", "parent_card_id": "b1"},
            {"card_id": "e1", "card_type": "experience", "difficulty": "basic"},
        ],
        "attempts": {
            "a1": {"card_id": "t1", "status": "applied", "applied_at": "2026-01-01T10:00:00Z", "evaluation": ev(10, True, "old")},
            "a2": {"card_id": "t1", "status": "applied", "applied_at": "2026-01-01T11:00:00Z", "evaluation": ev(Decimal(80), True, "Say more about indexes.")},
            "a3": {"card_id": "b1", "status": "applied", "applied_at": "2026-01-01T12:00:00Z", "evaluation": ev(60, False, "Shown already.")},
            "a4": {"card_id": "b1-f", "status": "applied", "applied_at": "2026-01-01T12:30:00Z", "evaluation": ev(40, True, "Name the result.")},
            "a5": {"card_id": "e1", "status": "processing"},
        },
    }


def test_answered_cards_use_latest_applied_attempt_and_count_follow_ups():
    got = answered_cards(_session())
    assert [(c["card_id"], c["score"], c["hint_used"]) for c in got] == [("t1", 80, True), ("b1", 60, False), ("b1-f", 40, False)]


def test_deferred_feedback_follows_the_stored_flag_in_card_order():
    assert attach_deferred_feedback(_session()) == [
        {"card_id": "t1", "domain": "technical", "feedback": "Say more about indexes."},
        {"card_id": "b1-f", "domain": "behavioral", "feedback": "Name the result."},
    ]


def test_learning_session_attaches_nothing():
    s = _session()
    for a in s["attempts"].values():
        if "evaluation" in a:
            a["evaluation"]["feedback_deferred"] = False
    assert attach_deferred_feedback(s) == []
