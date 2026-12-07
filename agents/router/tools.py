"""Router tools.

The scope (user_id, session_id) is fixed when the tools are built, from the
invocation. The tool methods never take either id, so the model cannot point
them at another user or session.
"""
from dataclasses import dataclass
from decimal import Decimal

from agents.shared import difficulty, state

from . import brief


@dataclass(frozen=True)
class Context:
    user_id: str
    session_id: str

    def __post_init__(self):
        for value in (self.user_id, self.session_id):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("user_id and session_id are required")


def _plain(value):
    """DynamoDB returns numbers as Decimal; hand back plain ints and floats so results serialize."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


class SessionNotFound(LookupError):
    """No session row exists for this user and session id."""


class RouterTools:
    def __init__(self, ctx: Context):
        self._ctx = ctx

    def _session(self) -> dict:
        row = state.read_session(self._ctx.user_id, self._ctx.session_id)
        if not row:
            raise SessionNotFound("session not found")
        return row

    def read_session(self) -> dict:
        """Session state without the cards, so card text never passes through the Router."""
        row = self._session()
        return _plain({k: v for k, v in row.items() if k != "flashcards"})

    def build_brief(self, tab: str) -> dict:
        """Brief for one tab. Topic coverage is read fresh from state on every call."""
        c = self._ctx
        session = self._session()
        session = {**session, "topic_coverage": state.read_topic_coverage(c.user_id, c.session_id)}
        return _plain(brief.build_brief(tab, session))

    def set_mode(self, mode: str) -> dict:
        state.set_mode(self._ctx.user_id, self._ctx.session_id, mode)
        return {"mode": mode}

    def next_difficulty(self, tab: str, outcome: str) -> dict:
        """What the tab's difficulty and streak become after `outcome`. Reads only, writes nothing."""
        if tab not in brief.TABS:
            raise ValueError(f"unknown tab: {tab!r}")
        session = self._session()
        level = (session.get("difficulty") or {}).get(tab)
        streak = (session.get("streak") or {}).get(tab)
        return difficulty.next_difficulty(level, int(streak) if streak is not None else None, outcome)
