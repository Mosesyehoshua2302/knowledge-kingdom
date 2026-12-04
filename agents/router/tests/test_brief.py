"""Spec 04 task 4: briefs carry only the allow-listed fields."""
import pytest

from agents.router.brief import BriefNotReady, build_brief

SESSION = {
    "user_id": "user-a",
    "session_id": "s1",
    "job_title": "Backend Engineer",
    "mode": "grill",
    "gap_analysis": {
        "matched_skills": [{"skill": "Go", "evidence": "SECRET-MATCH", "source": "r1"}],
        "critical_gaps": [{"skill": "Kafka", "importance": "required", "source": "j1"}],
        "verification_points": [{"claim": "cut latency 40%", "probe_focus": "how", "source": "r2"}],
        "competencies": [{"name": "Ownership", "source": "j2"}],
        "company": "Acme",
        "fit_score": 61,
        "fit_rationale": "SECRET-RATIONALE",
    },
    "company_brief": {"mission": "Ship it"},
    "topic_coverage": {
        "kafka": {"status": "covered", "agent": "technical"},
        "sql": {"status": "open", "agent": "technical"},
    },
    "difficulty": {"technical": "advanced"},
    "flashcards": [{"card_id": "x", "prompt_content": "SECRET-CARD"}],
    "tab_status": {"technical": "ready"},
}

# tab -> (fields expected beyond the always-present three)
ALLOWED = {
    "technical": {"critical_gaps"},
    "behavioral": {"competencies", "company_brief"},
    "experience": {"verification_points"},
    "company": {"company"},
}
ALWAYS = {"covered_topics", "difficulty", "mode"}


@pytest.mark.parametrize("tab", sorted(ALLOWED))
def test_allow_list(tab):
    assert set(build_brief(tab, SESSION)) == ALLOWED[tab] | ALWAYS


@pytest.mark.parametrize("tab", sorted(ALLOWED))
def test_nothing_else_leaks(tab):
    text = str(build_brief(tab, SESSION))
    for secret in ("SECRET", "fit_score", "matched_skills", "flashcards", "user-a", "Backend Engineer"):
        assert secret not in text


def test_always_fields():
    b = build_brief("technical", SESSION)
    assert b["covered_topics"] == ["kafka"]
    assert b["difficulty"] == "advanced"
    assert b["mode"] == "grill"


def test_defaults():
    b = build_brief("company", {"gap_analysis": {"company": "Acme"}})
    assert b == {"company": "Acme", "covered_topics": [], "difficulty": "intermediate", "mode": "learning"}


def test_behavioral_waits_for_company_brief():
    session = {k: v for k, v in SESSION.items() if k != "company_brief"}
    with pytest.raises(BriefNotReady):
        build_brief("behavioral", session)


def test_unknown_tab():
    with pytest.raises(ValueError):
        build_brief("grading", SESSION)
