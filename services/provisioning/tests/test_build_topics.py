"""BuildTopics: topics written from the stored gap analysis, scoped to the user."""
import pytest
from agents.shared import state
from provisioning import handlers

GAP = {
    "matched_skills": [],
    "critical_gaps": [{"skill": "Terraform", "importance": "required", "source": "jd:s1:requirements:1"}],
    "verification_points": [{"claim": "Cut latency", "probe_focus": "how", "source": "resume:v1:experience:0"}],
    "competencies": [{"name": "Ownership", "source": "jd:s1:requirements:2"}],
    "company": "Acme", "fit_score": 50, "fit_rationale": "ok",
}


def ev(user="user-a"):
    return {"user_id": user, "session_id": "s1"}


def seed(cloud, user="user-a", **extra):
    cloud["sessions"].update_item(
        Key={"user_id": user, "session_id": "s1"},
        UpdateExpression="SET gap_analysis = :g, index_version = :v" + "".join(f", {k} = :{k}" for k in extra),
        ExpressionAttributeValues={":g": GAP, ":v": 1, **{f":{k}": v for k, v in extra.items()}},
    )


def test_topics_are_written_with_sources_kept(cloud):
    seed(cloud)
    out = handlers.build_topics(ev(), None)
    assert out == {"topics": {"technical": 1, "behavioral": 1, "experience": 1}}
    topics = state.read_session("user-a", "s1")["focus_topics"]
    assert topics["technical"][0]["label"] == "Terraform"
    assert topics["technical"][0]["sources"] == ["jd:s1:requirements:1"]
    assert topics["experience"][0]["sources"] == ["resume:v1:experience:0"]


def test_a_rerun_keeps_the_ids_and_a_saved_focus(cloud):
    seed(cloud)
    handlers.build_topics(ev(), None)
    first = state.read_session("user-a", "s1")["focus_topics"]
    saved = {"technical": {"topic_ids": [first["technical"][0]["topic_id"]], "count": 13}}
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET focus = :f, focus_chosen_at = :t",
        ExpressionAttributeValues={":f": saved, ":t": "2025-01-01T00:00:00Z"},
    )
    handlers.build_topics(ev(), None)
    row = state.read_session("user-a", "s1")
    assert row["focus_topics"] == first
    assert row["focus"] == saved


def test_another_users_session_is_not_written(cloud):
    seed(cloud)
    seed(cloud, user="user-b")
    handlers.build_topics(ev("user-a"), None)
    assert "focus_topics" not in state.read_session("user-b", "s1")


def test_a_missing_session_raises_and_creates_nothing(cloud):
    with pytest.raises(ValueError):
        handlers.build_topics({"user_id": "user-a", "session_id": "nope"}, None)
    assert state.read_session("user-a", "nope") == {}


def test_a_session_without_a_gap_analysis_gets_empty_lists(cloud):
    handlers.build_topics(ev(), None)
    assert state.read_session("user-a", "s1")["focus_topics"] == {"technical": [], "behavioral": [], "experience": []}
