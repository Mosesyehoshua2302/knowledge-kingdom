"""Limits and helpers for the grading handlers."""
import re
from datetime import datetime, timezone

# A deferred feedback entry is cut to this many characters in the WebSocket event only.
# The stored grade keeps the full text.
EVENT_FEEDBACK_CHARS = 300
TREND_POINTS = 10
FAILED_MESSAGE = "We could not build your grade this time. Please try again."

# Step Functions execution names allow letters, digits, '-' and '_' safely, up to 80 characters.
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_NAME_LIMIT = 80


def now_iso() -> str:
    """UTC time with microseconds. It is the sort key of the grade, so two runs never share one."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def execution_name(session_id: str, graded_at: str) -> str:
    """Session id plus the start time, cut to 80 characters. The time part is never cut."""
    stamp = _UNSAFE.sub("", graded_at)
    head = _UNSAFE.sub("-", session_id)[: _NAME_LIMIT - len(stamp) - 1]
    return f"{head}-{stamp}"
