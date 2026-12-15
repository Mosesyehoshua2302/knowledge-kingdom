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


def test_behavioral_goes_ahead_when_the_company_tab_failed():
    session = {**{k: v for k, v in SESSION.items() if k != "company_brief"}, "tab_status": {"company": "failed"}}
    b = build_brief("behavioral", session)
    assert b["company_brief"] is None
    assert b["company_brief_missing"] is True
    assert b["competencies"] == [{"name": "Ownership", "source": "j2"}]


def test_behavioral_still_waits_while_the_company_tab_is_provisioning():
    session = {**{k: v for k, v in SESSION.items() if k != "company_brief"}, "tab_status": {"company": "provisioning"}}
    with pytest.raises(BriefNotReady):
        build_brief("behavioral", session)


def test_company_brief_wins_over_a_failed_status():
    b = build_brief("behavioral", {**SESSION, "tab_status": {"company": "failed"}})
    assert b["company_brief"] == {"mission": "Ship it"}
    assert "company_brief_missing" not in b


def test_unknown_tab():
    with pytest.raises(ValueError):
        build_brief("grading", SESSION)


# Spec 10 task 5: focus topics and card count

from decimal import Decimal

TOPICS = {
    "technical": [
        {"topic_id": "t1", "label": "Kafka", "kind": "gap", "critical": True, "sources": ["jd:s1:requirements:1"]},
        {"topic_id": "t2", "label": "Go", "kind": "skill", "critical": False, "sources": ["jd:s1:requirements:2"]},
    ],
    "behavioral": [{"topic_id": "b1", "label": "Ownership", "kind": "competency", "critical": False, "sources": ["jd:s1:about:0"]}],
    "experience": [{"topic_id": "e1", "label": "cut latency 40%", "kind": "claim", "critical": False, "sources": ["resume:v1:exp:0"]}],
}
FOCUS = {
    "technical": {"topic_ids": ["t1", "unknown", "b1"], "count": Decimal(13)},
    "behavioral": {"topic_ids": ["b1"], "count": 4},
    "experience": {"topic_ids": [], "count": 10},
}
PICKED = {**SESSION, "focus_topics": TOPICS, "focus": FOCUS, "flashcards": []}


@pytest.mark.parametrize("tab", ["technical", "behavioral", "experience"])
def test_focus_tabs_get_only_focus_topics_and_card_count_as_new_fields(tab):
    assert set(build_brief(tab, PICKED)) == ALLOWED[tab] | ALWAYS | {"focus_topics", "card_count"}


def test_focus_topics_are_the_picked_ones_with_their_sources():
    b = build_brief("technical", PICKED)
    assert b["focus_topics"] == [{"label": "Kafka", "sources": ["jd:s1:requirements:1"]}]  # unknown and other-tab ids ignored
    assert b["card_count"] == 13 and type(b["card_count"]) is int
    assert build_brief("behavioral", PICKED)["focus_topics"] == [{"label": "Ownership", "sources": ["jd:s1:about:0"]}]
    assert build_brief("experience", PICKED)["focus_topics"] == []
    assert build_brief("experience", PICKED)["card_count"] == 10


def test_other_tabs_topics_never_leak():
    text = str(build_brief("technical", PICKED))
    assert "Ownership" not in text and "latency" not in text and "Go" not in text


def test_company_gets_no_focus_fields():
    assert set(build_brief("company", PICKED)) == ALLOWED["company"] | ALWAYS


def test_no_focus_means_no_card_count():
    b = build_brief("technical", {**SESSION, "focus_topics": TOPICS})
    assert "card_count" not in b and "focus_topics" not in b


def test_rebuild_counts_only_new_cards():
    answered = [
        {"card_id": "tech-0001", "tab": "technical", "status": "cleared"},
        {"card_id": "tech-0002", "tab": "technical", "status": "not_started", "hint_used": True},
        {"card_id": "tech-0003", "tab": "technical", "status": "not_started"},
        {"card_id": "beh-0001", "tab": "behavioral", "status": "failed"},
    ]
    session = {**PICKED, "flashcards": answered}
    assert build_brief("technical", session)["card_count"] == 11
    assert build_brief("behavioral", session)["card_count"] == 3


def test_grill_brief_has_no_criteria():
    cards = [{"card_id": "tech-0001", "tab": "technical", "status": "cleared", "evaluation_criteria": ["SECRET-CRIT"]}]
    for tab in ("technical", "behavioral", "experience", "company"):
        text = str(build_brief(tab, {**PICKED, "mode": "grill", "flashcards": cards}))
        assert "SECRET-CRIT" not in text and "evaluation_criteria" not in text
