"""Spec 04 task 1: the adaptive difficulty rule."""
import pytest

from agents.shared.difficulty import next_difficulty, next_state

CASES = [
    # level, streak, outcome, expected level, expected streak
    ("intermediate", 0, "cleared", "intermediate", 1),
    ("intermediate", 1, "cleared", "advanced", 0),
    ("intermediate", 0, "failed", "intermediate", -1),
    ("intermediate", -1, "failed", "basic", 0),
    ("intermediate", 1, "failed", "intermediate", -1),  # mixed resets
    ("intermediate", -1, "cleared", "intermediate", 1),  # mixed resets
    ("basic", 0, "cleared", "basic", 1),
    ("basic", 1, "cleared", "intermediate", 0),
    ("basic", -1, "failed", "basic", 0),  # clamped at the bottom
    ("advanced", 1, "cleared", "advanced", 0),  # clamped at the top
    ("advanced", -1, "failed", "intermediate", 0),
    ("advanced", 0, "failed", "advanced", -1),
    ("intermediate", 1, "follow_up", "intermediate", 1),  # no-op
    ("intermediate", -1, "follow_up", "intermediate", -1),
    ("basic", 0, "nonsense", "basic", 0),
    (None, None, "cleared", "intermediate", 1),  # missing level
    (None, None, "failed", "intermediate", -1),
    ("weird", 0, "follow_up", "intermediate", 0),
]


@pytest.mark.parametrize("level,streak,outcome,exp_level,exp_streak", CASES)
def test_table(level, streak, outcome, exp_level, exp_streak):
    assert next_state(level, streak, outcome) == (exp_level, exp_streak)


def test_two_cleared_in_a_row_move_up_then_start_over():
    state = ("intermediate", 0)
    for _ in range(2):
        state = next_state(*state, "cleared")
    assert state == ("advanced", 0)


def test_two_failed_in_a_row_move_down():
    state = ("intermediate", 0)
    for _ in range(2):
        state = next_state(*state, "failed")
    assert state == ("basic", 0)


def test_fail_clear_fail_never_moves():
    state = ("intermediate", 0)
    for outcome in ("failed", "cleared", "failed", "cleared"):
        state = next_state(*state, outcome)
    assert state == ("intermediate", 1)


def test_row_shape():
    assert next_difficulty("intermediate", 1, "cleared") == {"difficulty": "advanced", "streak": 0}
