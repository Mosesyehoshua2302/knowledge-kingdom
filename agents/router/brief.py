"""Per-tab briefs. Each specialist gets only the fields on its allow-list.

Always added: covered_topics, difficulty (the tab's level) and mode. Technical,
Behavioral and Experience also get focus_topics (the labels and source chunk ids
of the topics the user picked) and card_count (how many new cards to make) once
the user has made a pick. Nothing else from the session is copied, so fit_score,
matched_skills, other tabs' data and cards never reach a specialist.
"""
import re
from decimal import Decimal

from agents.shared.difficulty import DEFAULT_LEVEL

TABS = ("technical", "behavioral", "experience", "company")
# gap_analysis field (or session field) each tab may see.
ALLOW_LIST = {
    "technical": ("critical_gaps",),
    "behavioral": ("competencies", "company_brief"),
    "experience": ("verification_points",),
    "company": ("company",),
}
COVERED = "covered"
FOCUS_TABS = ("technical", "behavioral", "experience")


class BriefNotReady(Exception):
    """The Behavioral brief needs the company brief, which is not written yet."""


def _covered_topics(topic_coverage: dict) -> list[str]:
    return sorted(t for t, v in (topic_coverage or {}).items() if isinstance(v, dict) and v.get("status") == COVERED)


def _answered(cards, tab: str) -> int:
    """Cards of this tab the user has touched. A rebuild keeps them, so they count toward the total."""
    return sum(
        1
        for c in cards or []
        if isinstance(c, dict) and c.get("tab") == tab and (c.get("status", "not_started") != "not_started" or c.get("hint_used"))
    )


def _last_card_number(cards, tab: str) -> int:
    """The highest number in the ids of this tab's cards (tech-0007 gives 7). New cards continue after it."""
    best = 0
    for c in cards or []:
        if isinstance(c, dict) and c.get("tab") == tab:
            found = re.search(r"-(\d+)$", str(c.get("card_id", "")))
            if found:
                best = max(best, int(found.group(1)))
    return best


def _focus_fields(tab: str, session: dict) -> dict:
    """focus_topics and card_count from the user's pick. Empty when no pick was saved (older sessions)."""
    pick = (session.get("focus") or {}).get(tab)
    if tab not in FOCUS_TABS or not isinstance(pick, dict):
        return {}
    count = pick.get("count")
    if isinstance(count, Decimal) and count == count.to_integral_value():
        count = int(count)  # DynamoDB hands numbers back as Decimal
    if isinstance(count, bool) or not isinstance(count, int):
        return {}
    known = {t.get("topic_id"): t for t in (session.get("focus_topics") or {}).get(tab) or [] if isinstance(t, dict)}
    topics = []
    for tid in pick.get("topic_ids") or []:
        topic = known.get(tid)  # an id that is not in this session's topics is ignored
        if topic:
            topics.append({"label": topic.get("label"), "sources": list(topic.get("sources") or [])})
    fields = {"focus_topics": topics, "card_count": max(count - _answered(session.get("flashcards"), tab), 0)}
    start = _last_card_number(session.get("flashcards"), tab)
    if start:
        fields["card_id_start"] = start  # a rebuild keeps answered cards, so new ids go after theirs
    return fields


def build_brief(tab: str, session: dict) -> dict:
    """Build the brief for one tab from the session row."""
    if tab not in ALLOW_LIST:
        raise ValueError(f"unknown tab: {tab!r}")
    gap = session.get("gap_analysis") or {}
    brief: dict = {}
    for field in ALLOW_LIST[tab]:
        if field == "company_brief":
            if session.get("company_brief"):
                brief[field] = session["company_brief"]
            elif (session.get("tab_status") or {}).get("company") == "failed":
                # The company tab failed for good: Behavioral goes ahead on the competencies alone.
                brief[field] = None
                brief["company_brief_missing"] = True
            else:
                raise BriefNotReady("company brief is not ready")
        else:
            brief[field] = gap.get(field, "" if field == "company" else [])
    brief.update(_focus_fields(tab, session))
    brief["covered_topics"] = _covered_topics(session.get("topic_coverage"))
    brief["difficulty"] = (session.get("difficulty") or {}).get(tab, DEFAULT_LEVEL)
    brief["mode"] = session.get("mode", "learning")
    return brief
