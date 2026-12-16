"""Focus topics: the choices shown to the user before Technical, Behavioral and Experience are built.

Built in code from the Profiler's gap analysis, so no model decides what the user can pick.
"""
import hashlib
import re
from . import validate

TOPIC_TABS = ("technical", "behavioral", "experience")


def normalise(label: str) -> str:
    """Lower case, letters and digits only, and a trailing plural 's' dropped, so 'APIs' and 'api' merge."""
    words = re.sub(r"[^a-z0-9]+", " ", str(label).lower()).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def topic_id(tab: str, label: str) -> str:
    return hashlib.sha1(f"{tab}:{normalise(label)}".encode()).hexdigest()[:10]


def _prefix(tab: str, session_id: str, index_version) -> str:
    # Technical and Behavioral cite JD chunks of this session, Experience cites resume chunks of this index version.
    if tab == "experience":
        return f"resume:v{index_version}:"
    return f"jd:{session_id}:"


def _merge(tab: str, items: list[tuple[str, str, bool, str]], prefix: str) -> list[dict]:
    """items: (label, kind, critical, source). Returns topics in first-seen order after merging duplicates."""
    merged: dict[str, dict] = {}
    for label, kind, critical, source in items:
        label = " ".join(str(label).split())
        if not label or not isinstance(source, str) or not source.startswith(prefix):
            continue
        key = normalise(label)
        if not key:
            continue
        topic = merged.get(key)
        if topic is None:
            merged[key] = {
                "topic_id": topic_id(tab, label), "label": label, "kind": kind,
                "critical": critical, "sources": [source],
            }
            continue
        if source not in topic["sources"]:
            topic["sources"].append(source)
        topic["critical"] = topic["critical"] or critical
        if kind == "gap":
            topic["kind"] = "gap"
    return list(merged.values())


def build_focus_topics(gap_analysis: dict, session_id: str, index_version) -> dict:
    """Turn a gap analysis into {technical, behavioral, experience} topic lists.

    A source is kept only when it looks like a chunk of this session (see _prefix); a topic left
    with no source is dropped. Technical: critical gaps (required first), other gaps, then matched
    skills. Behavioral: competencies. Experience: verification points.
    """
    gap = gap_analysis if isinstance(gap_analysis, dict) and "error" not in gap_analysis else {}
    gaps = gap.get("critical_gaps") or []
    required = [g for g in gaps if g.get("importance") == "required"]
    preferred = [g for g in gaps if g.get("importance") != "required"]
    technical = (
        [(g["skill"], "gap", True, g["source"]) for g in required]
        + [(g["skill"], "gap", False, g["source"]) for g in preferred]
        + [(m["skill"], "skill", False, m["source"]) for m in gap.get("matched_skills") or []]
    )
    behavioral = [(c["name"], "competency", False, c["source"]) for c in gap.get("competencies") or []]
    experience = [(v["claim"], "claim", False, v["source"]) for v in gap.get("verification_points") or []]
    out = {
        "technical": _merge("technical", technical, _prefix("technical", session_id, index_version)),
        "behavioral": _merge("behavioral", behavioral, _prefix("behavioral", session_id, index_version)),
        "experience": _merge("experience", experience, _prefix("experience", session_id, index_version)),
    }
    validate.validate("focus_topics", out)
    return out
