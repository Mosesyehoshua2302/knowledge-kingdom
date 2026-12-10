"""AgentCore Runtime stack: one runtime per AgentSpec, each with its own roles."""
import json
import re

import importlib.util
from pathlib import Path

import pytest

import tenancy
from config import Config
from stacks import build_app
from stacks.agents import AGENTS, ENTRY_POINT, RUNTIME, _asset_excludes, _pascal, runtime_name
from stacks.security import BOUNDARY_ACTIONS

NAMES = [spec.name for spec in AGENTS]
REPO = Path(__file__).resolve().parents[2]
SPECIALIST_ROLES = ("ExperienceAuditor", "Technical", "Behavioral", "CompanyResearcher")
MODEL_ENVS = {
    "experience_auditor": "EXPERIENCE_MODEL_ID",
    "technical": "TECHNICAL_MODEL_ID",
    "behavioral": "BEHAVIORAL_MODEL_ID",
    "company_researcher": "COMPANY_MODEL_ID",
}
MODEL = "us.anthropic.claude-sonnet-4-6"


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _runtime(templates, name):
    runtimes = templates["agents"].find_resources("AWS::BedrockAgentCore::Runtime")
    return next(r for r in runtimes.values() if r["Properties"]["AgentRuntimeName"] == f"interview_coach_dev_{name}")


def _role(templates, prefix):
    roles = templates["agents"].find_resources("AWS::IAM::Role")
    return next(r for lid, r in roles.items() if lid.startswith(prefix))


def _policies(templates):
    """(logical id, owning role id, statement) for every policy statement in the stack."""
    for lid, res in templates["agents"].find_resources("AWS::IAM::Policy").items():
        owner = res["Properties"]["Roles"][0]["Ref"]
        for stmt in _as_list(res["Properties"]["PolicyDocument"]["Statement"]):
            yield lid, owner, stmt


def test_one_runtime_per_spec(templates):
    templates["agents"].resource_count_is("AWS::BedrockAgentCore::Runtime", len(AGENTS))
    assert set(NAMES) == {"profiler", "router", "experience_auditor", "technical", "behavioral", "company_researcher", "grading"}


def _load(relative: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_card_owner_and_provisioning_specialist_is_deployed():
    from stacks.provisioning import SPECIALISTS

    owner = _load("services/voice/common.py", "voice_common").OWNER
    assert set(owner) == set(SPECIALISTS) == {"technical", "behavioral", "experience", "company"}
    assert set(owner.values()) <= set(NAMES)
    assert set(SPECIALISTS.values()) <= set(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_runtime_uses_code_zip(templates, name):
    props = _runtime(templates, name)["Properties"]
    artifact = props["AgentRuntimeArtifact"]
    code = artifact["CodeConfiguration"]
    assert code["Runtime"] == RUNTIME == "PYTHON_3_12"
    assert code["EntryPoint"] == [ENTRY_POINT] == ["main.py"]
    assert "ContainerConfiguration" not in artifact
    assert set(code["Code"]["S3"]) == {"Bucket", "Prefix"}
    assert props["NetworkConfiguration"] == {"NetworkMode": "PUBLIC"}
    assert props["ProtocolConfiguration"] == "HTTP"


@pytest.mark.parametrize("spec", AGENTS, ids=NAMES)
def test_runtime_name_is_valid(spec):
    name = runtime_name(Config("dev", "m", "e", 1024), spec)
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", name)


@pytest.mark.parametrize("name", NAMES)
def test_trust_is_limited_to_this_account(templates, name):
    role = _role(templates, f"{_pascal(name)}RuntimeRole")
    stmt = role["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert stmt["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert stmt["Condition"]["StringEquals"]["aws:SourceAccount"] == "111111111111"
    source_arn = json.dumps(stmt["Condition"]["ArnLike"]["aws:SourceArn"])
    assert source_arn.endswith(':bedrock-agentcore:us-east-1:111111111111:*"]]}')


def test_every_role_has_the_boundary(templates):
    for lid, res in templates["agents"].find_resources("AWS::IAM::Role").items():
        assert "PermissionsBoundary" in res["Properties"], lid


def test_no_wildcard_actions_and_all_inside_the_boundary(templates):
    for lid, _, stmt in _policies(templates):
        for action in _as_list(stmt["Action"]):
            assert action != "*" and not action.endswith(":*"), (lid, action)
            assert action in BOUNDARY_ACTIONS or f"{action.split(':')[0]}:*" in BOUNDARY_ACTIONS, action


def test_metrics_limited_to_agentcore_namespace(templates):
    found = 0
    for _, _, stmt in _policies(templates):
        if "cloudwatch:PutMetricData" in _as_list(stmt["Action"]):
            found += 1
            assert stmt["Condition"] == {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}}
    assert found == len(AGENTS)


def test_only_model_agents_can_call_the_model_and_kb(templates):
    actions = {}
    for _, owner, stmt in _policies(templates):
        actions.setdefault(owner, set()).update(_as_list(stmt["Action"]))
    for name in ("Profiler", *SPECIALIST_ROLES):
        granted = next(a for r, a in actions.items() if r.startswith(f"{name}RuntimeRole"))
        assert {"bedrock:InvokeModel", "bedrock:Retrieve"} <= granted
    router = next(a for r, a in actions.items() if r.startswith("RouterRuntimeRole"))
    assert not any(a.startswith("bedrock:") for a in router)
@pytest.mark.parametrize("role", SPECIALIST_ROLES)
def test_specialists_can_only_read_session_state(templates, role):
    seen = False
    for _, owner, stmt in _policies(templates):
        if owner.startswith(f"{role}TenantRole") and any(a.startswith("dynamodb:") for a in _as_list(stmt["Action"])):
            seen = True
            assert _as_list(stmt["Action"]) == ["dynamodb:GetItem"]
    assert seen


def test_grading_can_call_the_model_but_not_retrieve(templates):
    actions = {a for _, owner, stmt in _policies(templates) if owner.startswith("GradingRuntimeRole") for a in _as_list(stmt["Action"])}
    assert "bedrock:InvokeModel" in actions
    assert "bedrock:Retrieve" not in actions
    assert not any(a.startswith("dynamodb:") for a in actions)


def test_grading_reads_session_and_queries_grades_only(templates):
    tables = {}
    for _, owner, stmt in _policies(templates):
        if owner.startswith("GradingTenantRole") and any(a.startswith("dynamodb:") for a in _as_list(stmt["Action"])):
            tables[json.dumps(stmt["Resource"])] = _as_list(stmt["Action"])
            leading = stmt["Condition"]["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"]
            assert leading == ["${aws:PrincipalTag/user_id}"]
    by_table = {("grading" if "Grading" in k else "session"): v for k, v in tables.items()}
    assert by_table == {"session": ["dynamodb:GetItem"], "grading": ["dynamodb:Query"]}


def test_model_grant_names_the_model(templates):
    seen = False
    for _, _, stmt in _policies(templates):
        if "bedrock:InvokeModel" in _as_list(stmt["Action"]):
            seen = True
            text = json.dumps(stmt["Resource"])
            assert "inference-profile/" + MODEL in text
            assert "foundation-model/anthropic.claude-sonnet-4-6" in text
            assert "foundation-model/*" not in text
    assert seen


@pytest.mark.parametrize("name", NAMES)
def test_session_state_only_through_tenant_role(templates, name):
    seen = False
    for lid, owner, stmt in _policies(templates):
        if any(a.startswith("dynamodb:") for a in _as_list(stmt["Action"])):
            assert owner.startswith(f"{_pascal(name)}TenantRole") or not owner.startswith(_pascal(name)), lid
            if owner.startswith(f"{_pascal(name)}TenantRole"):
                seen = True
                leading = stmt["Condition"]["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"]
                assert leading == ["${aws:PrincipalTag/user_id}"]
    assert seen


def test_tenant_role_needs_user_id_tag(templates):
    roles = templates["agents"].find_resources("AWS::IAM::Role")
    tenant = [r for lid, r in roles.items() if "TenantRole" in lid]
    assert len(tenant) == len(AGENTS)
    for role in tenant:
        text = json.dumps(role["Properties"]["AssumeRolePolicyDocument"])
        assert "aws:RequestTag/user_id" in text and "sts:TagSession" in text


def test_tenancy_check_passes_with_no_exception(templates):
    assert tenancy.check_template(templates["agents"].to_json()) == []
    assert not any("Runtime" in k or "Agent" in k for k in tenancy.ROLE_EXCEPTIONS)


@pytest.mark.parametrize("name", NAMES)
def test_env_vars(templates, name):
    env = _runtime(templates, name)["Properties"]["EnvironmentVariables"]
    assert "SESSION_TABLE" in env and "TENANT_ROLE_ARN" in env
    if name == "profiler":
        assert env["PROFILER_MODEL_ID"] == MODEL
        assert "KNOWLEDGE_BASE_ID" in env
    elif name in MODEL_ENVS:
        assert env[MODEL_ENVS[name]] == MODEL
        assert "KNOWLEDGE_BASE_ID" in env and "PROFILER_MODEL_ID" not in env
        assert not {v for k, v in MODEL_ENVS.items() if k != name} & set(env)
    elif name == "grading":
        assert env["GRADING_MODEL_ID"] == MODEL and "GRADING_TABLE" in env
        assert "KNOWLEDGE_BASE_ID" not in env and "PROFILER_MODEL_ID" not in env
    else:
        assert "PROFILER_MODEL_ID" not in env and "KNOWLEDGE_BASE_ID" not in env


def test_runtime_arns_exposed(built):
    _, stacks, _ = built
    assert set(stacks["agents"].runtime_arns) == set(NAMES)


def test_asset_leaves_out_the_other_agents():
    router = next(s for s in AGENTS if s.name == "router")
    excludes = _asset_excludes(router)
    assert "profiler" in excludes and "experience_auditor" in excludes
    assert "router" not in excludes and "shared" not in excludes


def _gateway_actions(templates, name):
    return {
        a
        for _, owner, stmt in _policies(templates)
        if owner.startswith(f"{_pascal(name)}RuntimeRole")
        for a in _as_list(stmt["Action"])
        if a == "bedrock-agentcore:InvokeGateway"
    }


def test_only_technical_can_invoke_the_gateway(templates):
    for name in NAMES:
        env = _runtime(templates, name)["Properties"]["EnvironmentVariables"]
        has_env = any(k.startswith(("TOOL_GATEWAY", "VALIDATION_")) or k == "TECHNICAL_VALIDATION" for k in env)
        has_action = bool(_gateway_actions(templates, name))
        assert has_action == has_env == (name == "technical"), name
    env = _runtime(templates, "technical")["Properties"]["EnvironmentVariables"]
    assert "TOOL_GATEWAY_URL" in env
    assert env["TOOL_GATEWAY_TOOLS"] == "web_search"
    assert {k: env[k] for k in env if k.startswith("VALIDATION_")} == {
        "VALIDATION_MAX_RESULTS": "5",
        "VALIDATION_MAX_SEARCHES_PER_CARD": "3",
        "VALIDATION_CONCURRENCY": "4",
        "VALIDATION_MAX_ATTEMPTS": "2",
    }


def test_invoke_gateway_is_limited_to_the_gateway_arn(templates):
    stmts = [s for _, _, s in _policies(templates) if "bedrock-agentcore:InvokeGateway" in _as_list(s["Action"])]
    assert len(stmts) == 1
    assert _as_list(stmts[0]["Action"]) == ["bedrock-agentcore:InvokeGateway"]
    assert stmts[0]["Resource"] != "*"
    assert "Fn::ImportValue" in json.dumps(stmts[0]["Resource"])


def test_validation_flag_is_off_with_committed_context(templates):
    env = _runtime(templates, "technical")["Properties"]["EnvironmentVariables"]
    assert env["TECHNICAL_VALIDATION"] == "off"


@pytest.mark.parametrize("value,expected", [(True, "on"), ("true", "on"), (False, "off")])
def test_validation_flag_follows_the_context_key(value, expected):
    from aws_cdk.assertions import Template
    from conftest import ENV, make_app
    stacks = build_app(make_app(technical_validation=value), env=ENV, nag=False)
    runtimes = Template.from_stack(stacks["agents"]).find_resources("AWS::BedrockAgentCore::Runtime")
    props = next(r["Properties"] for r in runtimes.values() if r["Properties"]["AgentRuntimeName"].endswith("_technical"))
    assert props["EnvironmentVariables"]["TECHNICAL_VALIDATION"] == expected
