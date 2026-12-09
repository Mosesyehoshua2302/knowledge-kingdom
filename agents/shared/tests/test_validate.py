"""Tasks 1, 1.1 and 6: gap analysis schema, error branch and source-citation check."""
import copy

import pytest

from agents.shared.validate import SchemaError, parse_json, validate

VALID = {
    "matched_skills": [{"skill": "Python", "evidence": "Built ETL in Python", "source": "resume:v1:skills:0"}],
    "critical_gaps": [{"skill": "Kubernetes", "importance": "required", "source": "jd:s:requirements:0"}],
    "verification_points": [{"claim": "Cut cost 30%", "probe_focus": "How measured", "source": "resume:v1:experience:1:bullet:1"}],
    "competencies": [{"name": "Ownership", "source": "jd:s:responsibilities:0"}],
    "company": "Acme",
    "fit_score": 70,
    "fit_rationale": "Good match.",
}
IDS = {"resume:v1:skills:0", "jd:s:requirements:0", "resume:v1:experience:1:bullet:1", "jd:s:responsibilities:0"}


def bad(**changes):
    out = copy.deepcopy(VALID)
    out.update(changes)
    return out


def test_valid_payload_passes():
    assert validate("gap_analysis", VALID) is VALID


def test_empty_arrays_and_company_are_valid():
    payload = bad(matched_skills=[], critical_gaps=[], verification_points=[], competencies=[], company="")
    validate("gap_analysis", payload)


def test_error_branch_is_valid():
    validate("gap_analysis", {"error": "resume not found"})


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"error": ""},
        {"error": "x", "company": "Acme"},
        bad(fit_score=101),
        bad(fit_score=-1),
        bad(fit_score=70.5),
        bad(fit_score="70"),
        bad(critical_gaps=[{"skill": "K8s", "importance": "nice", "source": "jd:s:requirements:0"}]),
        bad(matched_skills=[{"skill": "Python", "source": "resume:v1:skills:0"}]),
        bad(competencies=[{"name": "x", "source": ""}]),
        bad(extra="field"),
        [],
        "text",
    ],
)
def test_invalid_payloads_are_rejected(payload):
    with pytest.raises(SchemaError):
        validate("gap_analysis", payload)


def test_missing_field_is_rejected():
    payload = copy.deepcopy(VALID)
    del payload["fit_rationale"]
    with pytest.raises(SchemaError):
        validate("gap_analysis", payload)


def test_error_message_names_the_field():
    with pytest.raises(SchemaError, match="fit_score"):
        validate("gap_analysis", bad(fit_score=101))


def test_unknown_schema():
    with pytest.raises(SchemaError, match="unknown schema"):
        validate("nope", {})


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        '{"a": ',
        "```json\n{}",  # fence never closed
        "Here you go:\n```json\n{}\n```",  # prose before the fence
        "```json\n{}\n```\nHope that helps.",  # prose after the fence
        'Sure. {"a": 1}',  # prose around bare JSON
        "```json\n{} extra\n```",  # junk inside the fence
    ],
)
def test_parse_json_rejects_non_json(text):
    with pytest.raises(SchemaError, match="not valid JSON"):
        parse_json(text)


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}',
        '  {"a": 1}\n',
        '```json\n{"a": 1}\n```',  # what Sonnet 4.6 sends
        '```JSON\n{"a": 1}\n```\n',
        '```\n{"a": 1}\n```',
        '\n```json\n{\n  "a": 1\n}\n```  ',
    ],
)
def test_parse_json_accepts_bare_or_one_fence(text):
    assert parse_json(text) == {"a": 1}


def test_sources_in_retrieved_set_pass():
    validate("gap_analysis", VALID, allowed_sources=IDS)


@pytest.mark.parametrize("field", ["matched_skills", "critical_gaps", "verification_points", "competencies"])
def test_unknown_source_is_rejected_in_every_list(field):
    payload = copy.deepcopy(VALID)
    payload[field][0]["source"] = "resume:v9:made:up"
    with pytest.raises(SchemaError, match=f"{field}/0/source"):
        validate("gap_analysis", payload, allowed_sources=IDS)


def test_error_result_needs_no_sources():
    validate("gap_analysis", {"error": "no resume"}, allowed_sources=set())
