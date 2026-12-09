"""Spec 09 task 6: one Bedrock guardrail, applied by the specialists and the Grading Agent."""
import json

import pytest

from conftest import ENV, make_app
from stacks import build_app
from stacks.agents import AGENTS, _pascal
from stacks.security import CONTENT_FILTERS, DENIED_TOPICS, GUARDRAIL_BLOCKED_MESSAGE

GUARDED = {"experience_auditor", "technical", "behavioral", "company_researcher", "grading"}


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _guardrail(templates):
    found = templates["security"].find_resources("AWS::Bedrock::Guardrail")
    assert len(found) == 1
    return next(iter(found.values()))["Properties"]


def test_one_guardrail_and_one_version(templates):
    _guardrail(templates)
    templates["security"].resource_count_is("AWS::Bedrock::GuardrailVersion", 1)


def test_denied_topics_and_plain_messages(templates):
    props = _guardrail(templates)
    topics = props["TopicPolicyConfig"]["TopicsConfig"]
    assert [t["Name"] for t in topics] == [name for name, _, _ in DENIED_TOPICS]
    assert {t["Type"] for t in topics} == {"DENY"}
    assert all(len(t["Definition"]) <= 200 for t in topics)
    assert props["BlockedInputMessaging"] == props["BlockedOutputsMessaging"] == GUARDRAIL_BLOCKED_MESSAGE


def test_content_filters_are_strict_by_default(templates):
    filters = {f["Type"]: f for f in _guardrail(templates)["ContentPolicyConfig"]["FiltersConfig"]}
    assert set(filters) == {*CONTENT_FILTERS, "PROMPT_ATTACK"}
    for kind in CONTENT_FILTERS:
        assert filters[kind]["InputStrength"] == filters[kind]["OutputStrength"] == "HIGH"
    assert filters["PROMPT_ATTACK"]["OutputStrength"] == "NONE"


def test_contextual_grounding_thresholds(templates):
    filters = {f["Type"]: f["Threshold"] for f in _guardrail(templates)["ContextualGroundingPolicyConfig"]["FiltersConfig"]}
    assert filters == {"GROUNDING": 0.8, "RELEVANCE": 0.5}


def test_thresholds_come_from_context():
    from aws_cdk.assertions import Template

    app = make_app(guardrail_grounding_threshold=0.6, guardrail_filter_strength="medium")
    props = Template.from_stack(build_app(app, env=ENV, nag=False)["security"]).find_resources("AWS::Bedrock::Guardrail")
    props = next(iter(props.values()))["Properties"]
    assert {f["Type"]: f["Threshold"] for f in props["ContextualGroundingPolicyConfig"]["FiltersConfig"]}["GROUNDING"] == 0.6
    assert {f["InputStrength"] for f in props["ContentPolicyConfig"]["FiltersConfig"]} == {"MEDIUM"}


@pytest.mark.parametrize("overrides", [{"guardrail_grounding_threshold": 1}, {"guardrail_filter_strength": "max"}])
def test_bad_guardrail_context_fails(overrides):
    with pytest.raises(ValueError, match="guardrail"):
        build_app(make_app(**overrides), env=ENV, nag=False)


def test_only_writing_agents_may_apply_it_and_only_on_that_guardrail(templates):
    owners = set()
    for res in templates["agents"].find_resources("AWS::IAM::Policy").values():
        owner = res["Properties"]["Roles"][0]["Ref"]
        for stmt in _as_list(res["Properties"]["PolicyDocument"]["Statement"]):
            if "bedrock:ApplyGuardrail" in _as_list(stmt["Action"]):
                assert _as_list(stmt["Action"]) == ["bedrock:ApplyGuardrail"]
                resource = json.dumps(stmt["Resource"])
                assert "GuardrailArn" in resource and "*" not in resource
                assert "RuntimeRole" in owner
                owners.add(owner)
    expected = {_pascal(s.name) for s in AGENTS if s.name in GUARDED}
    assert {next(p for p in expected if o.startswith(f"{p}RuntimeRole")) for o in owners} == expected
    assert len(owners) == len(GUARDED)


@pytest.mark.parametrize("name", sorted(GUARDED))
def test_guarded_runtimes_get_the_id_and_version(templates, name):
    runtimes = templates["agents"].find_resources("AWS::BedrockAgentCore::Runtime")
    env = next(r for r in runtimes.values() if r["Properties"]["AgentRuntimeName"] == f"interview_coach_dev_{name}")[
        "Properties"
    ]["EnvironmentVariables"]
    assert "GuardrailId" in json.dumps(env["GUARDRAIL_ID"])
    assert "Version" in json.dumps(env["GUARDRAIL_VERSION"])


@pytest.mark.parametrize("name", ["profiler", "router"])
def test_other_runtimes_do_not_get_it(templates, name):
    runtimes = templates["agents"].find_resources("AWS::BedrockAgentCore::Runtime")
    env = next(r for r in runtimes.values() if r["Properties"]["AgentRuntimeName"] == f"interview_coach_dev_{name}")[
        "Properties"
    ]["EnvironmentVariables"]
    assert "GUARDRAIL_ID" not in env
