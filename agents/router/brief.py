"""Per-tab briefs. Each specialist gets only the fields on its allow-list.

Always added: covered_topics, difficulty (the tab's level) and mode. Nothing
else from the session is copied, so fit_score, matched_skills, other tabs'
data and cards never reach a specialist.
"""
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


class BriefNotReady(Exception):
    """The Behavioral brief needs the company brief, which is not written yet."""


def _covered_topics(topic_coverage: dict) -> list[str]:
    return sorted(t for t, v in (topic_coverage or {}).items() if isinstance(v, dict) and v.get("status") == COVERED)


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
    brief["covered_topics"] = _covered_topics(session.get("topic_coverage"))
    brief["difficulty"] = (session.get("difficulty") or {}).get(tab, DEFAULT_LEVEL)
    brief["mode"] = session.get("mode", "learning")
    return brief
