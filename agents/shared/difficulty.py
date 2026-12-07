"""Adaptive difficulty. Two cleared cards in a row move a tab up, two failed cards move it down.

`streak` is a signed count: +n for n cleared cards in a row, -n for n failed
cards in a row. When it reaches 2 either way the level moves one step and the
streak starts again at 0.
"""
LEVELS = ("basic", "intermediate", "advanced")
DEFAULT_LEVEL = "intermediate"
STEP_AT = 2


def next_state(level: str | None, streak: int | None, outcome: str) -> tuple[str, int]:
    """Return the (level, streak) after one evaluated card.

    A missing level means intermediate and a missing streak means 0. Outcomes
    other than cleared or failed (follow_up, anything unknown) change nothing.
    """
    level = level if level in LEVELS else DEFAULT_LEVEL
    streak = streak if isinstance(streak, int) and not isinstance(streak, bool) else 0
    if outcome == "cleared":
        streak = streak + 1 if streak > 0 else 1
    elif outcome == "failed":
        streak = streak - 1 if streak < 0 else -1
    else:
        return level, streak
    if abs(streak) >= STEP_AT:
        i = LEVELS.index(level) + (1 if streak > 0 else -1)
        level = LEVELS[max(0, min(len(LEVELS) - 1, i))]
        streak = 0
    return level, streak


def next_difficulty(tab_difficulty: str | None, tab_streak: int | None, outcome: str) -> dict:
    """Same rule, returned in the shape the session row stores for one tab."""
    level, streak = next_state(tab_difficulty, tab_streak, outcome)
    return {"difficulty": level, "streak": streak}
