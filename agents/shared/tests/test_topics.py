"""Focus topics built from a gap analysis: sources kept and dropped, merging, stable ids, order."""
import copy
import pytest
from agents.shared import validate
from agents.shared.topics import build_focus_topics, normalise, topic_id

SID = "s1"
JD = f"jd:{SID}:requirements:"
RES = "resume:v2:experience:"


def gap(**over):
    base = {
        "matched_skills": [{"skill": "Python", "evidence": "e", "source": JD + "1"}],
        "critical_gaps": [
            {"skill": "Kubernetes", "importance": "preferred", "source": JD + "2"},
            {"skill": "Terraform", "importance": "required", "source": JD + "3"},
        ],
        "verification_points": [{"claim": "Cut latency 40%", "probe_focus": "how", "source": RES + "0"}],
        "competencies": [{"name": "Ownership", "source": JD + "4"}],
        "company": "Acme", "fit_score": 60, "fit_rationale": "ok",
    }
    base.update(over)
    return base


def build(g, version=2, session=SID):
    return build_focus_topics(g, session, version)


def test_sources_are_kept_and_topics_have_the_schema_shape():
    out = build(gap())
    assert out["experience"][0]["sources"] == [RES + "0"]
    assert out["behavioral"][0]["kind"] == "competency"
    validate.validate("focus_topics", out)


def test_critical_gaps_come_first_and_are_marked():
    labels = [(t["label"], t["critical"]) for t in build(gap())["technical"]]
    assert labels == [("Terraform", True), ("Kubernetes", False), ("Python", False)]


def test_sources_from_another_session_or_version_are_dropped():
    g = gap(
        critical_gaps=[{"skill": "Go", "importance": "required", "source": "jd:other:requirements:1"}],
        matched_skills=[],
        verification_points=[{"claim": "Led a team", "probe_focus": "x", "source": "resume:v1:experience:0"}],
    )
    out = build(g)
    assert out["technical"] == []
    assert out["experience"] == []


def test_a_session_id_that_only_starts_the_same_is_not_a_match():
    g = gap(critical_gaps=[{"skill": "Go", "importance": "required", "source": "jd:s10:requirements:1"}], matched_skills=[])
    assert build(g)["technical"] == []


def test_duplicate_labels_merge_ignoring_case_and_plural():
    g = gap(
        critical_gaps=[
            {"skill": "REST APIs", "importance": "preferred", "source": JD + "1"},
            {"skill": "rest api", "importance": "required", "source": JD + "2"},
        ],
        matched_skills=[{"skill": "Rest  APIs", "evidence": "e", "source": JD + "5"}],
    )
    topics = build(g)["technical"]
    assert len(topics) == 1
    # Required gaps are read first, so the required spelling and its source lead.
    assert topics[0]["label"] == "rest api"
    assert topics[0]["sources"] == [JD + "2", JD + "1", JD + "5"]
    assert topics[0]["critical"] is True and topics[0]["kind"] == "gap"


def test_ids_are_stable_across_runs_and_reordering():
    first = {t["label"]: t["topic_id"] for t in build(gap())["technical"]}
    g = gap()
    g["critical_gaps"].reverse()
    second = {t["label"]: t["topic_id"] for t in build(g)["technical"]}
    assert first == second == {label: topic_id("technical", label) for label in first}
    assert topic_id("technical", "Python") != topic_id("behavioral", "Python")


def test_empty_gap_analysis_gives_empty_lists():
    empty = gap(matched_skills=[], critical_gaps=[], verification_points=[], competencies=[])
    assert build(empty) == {"technical": [], "behavioral": [], "experience": []}
    assert build({}) == {"technical": [], "behavioral": [], "experience": []}
    assert build({"error": "no resume"}) == {"technical": [], "behavioral": [], "experience": []}


def test_input_is_not_changed():
    g = gap()
    before = copy.deepcopy(g)
    build(g)
    assert g == before


@pytest.mark.parametrize("a,b", [("APIs", "api"), ("Machine  Learning", "machine-learning"), ("AWS", "aws")])
def test_normalise_treats_these_as_equal(a, b):
    assert normalise(a) == normalise(b)
