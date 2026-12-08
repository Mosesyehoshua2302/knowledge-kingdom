"""GradeSession definition and the grading wiring (spec 08)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import asl_runner  # noqa: E402
import tenancy  # noqa: E402
from stacks.provisioning import RETRY_ERRORS  # noqa: E402
from stacks.security import BOUNDARY_ACTIONS  # noqa: E402


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _statements(template, role_prefix):
    out = []
    for res in template.find_resources("AWS::IAM::Policy").values():
        roles = [r.get("Ref", "") for r in res["Properties"].get("Roles", [])]
        if any(r.startswith(role_prefix) for r in roles):
            out += _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    return out


@pytest.fixture(scope="module")
def definition(templates):
    return asl_runner.definition_from_template(templates["grading"].to_json(), "GradeSession")


def test_flow_order(definition):
    s = definition["States"]
    assert definition["StartAt"] == "GradeAgent"
    assert s["GradeAgent"]["Next"] == "WriteGrade"
    assert s["WriteGrade"]["Next"] == "Done" and s["Done"]["Type"] == "Succeed"
    assert s["FailGrade"]["Next"] == "FailedAndNotified" and s["FailedAndNotified"]["Type"] == "Succeed"


def test_every_task_has_a_retry_catch_and_timeout(definition):
    for name, state in definition["States"].items():
        if state["Type"] != "Task":
            continue
        assert state["Retry"][0]["ErrorEquals"] == RETRY_ERRORS, name
        assert state["TimeoutSeconds"] > 0, name
        assert state.get("Catch"), name
    for name in ("GradeAgent", "WriteGrade"):
        assert definition["States"][name]["Catch"][0]["Next"] == "FailGrade"


def test_grade_agent_scope_comes_from_the_execution_input_only(definition):
    task = definition["States"]["GradeAgent"]
    assert "InvokeAgentFn" in task["Resource"]
    assert task["Parameters"]["agent"] == "grading"
    assert task["Parameters"]["payload"] == {"user_id.$": "$.user_id", "session_id.$": "$.session_id"}
    write = definition["States"]["WriteGrade"]["Parameters"]
    assert write["user_id.$"] == "$.user_id" and write["graded_at.$"] == "$.graded_at"


def test_state_machine_name_and_logs(templates):
    machine = next(iter(templates["grading"].find_resources("AWS::StepFunctions::StateMachine").values()))["Properties"]
    assert machine["StateMachineName"].endswith("-GradeSession")
    assert machine["LoggingConfiguration"]["IncludeExecutionData"] is False
    log_groups = templates["grading"].find_resources("AWS::Logs::LogGroup")
    assert any("KmsKeyId" in g["Properties"] for g in log_groups.values())


def test_grade_route_calls_start_grade(templates):
    methods = templates["api"].find_resources("AWS::ApiGateway::Method")
    posts = [m for m in methods.values() if m["Properties"]["HttpMethod"] == "POST" and m["Properties"]["Integration"]["Type"] == "AWS_PROXY"]
    assert any("StartGradeFn" in json.dumps(m["Properties"]["Integration"]["Uri"]) for m in posts)
    assert not any(
        m["Properties"]["Integration"]["Type"] == "MOCK" and "grade" in json.dumps(m["Properties"].get("ResourceId"))
        for m in methods.values()
    )


def test_start_role_can_only_start_grade_session_and_its_tenant_reads_one_row(templates):
    starts = [s for s in _statements(templates["api"], "GradeStartRole") if "states:StartExecution" in _as_list(s["Action"])]
    assert len(starts) == 1
    assert ":stateMachine:" in json.dumps(starts[0]["Resource"]) and "-GradeSession" in json.dumps(starts[0]["Resource"])
    tenant = _statements(templates["api"], "GradeStartTenantRole")
    dynamo = [s for s in tenant if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))]
    assert [_as_list(s["Action"]) for s in dynamo] == [["dynamodb:GetItem"]]
    assert "dynamodb:LeadingKeys" in json.dumps(dynamo[0]["Condition"])


def test_grades_route_calls_list_grades(templates):
    methods = templates["api"].find_resources("AWS::ApiGateway::Method")
    gets = [m for m in methods.values() if m["Properties"]["HttpMethod"] == "GET" and m["Properties"]["Integration"]["Type"] == "AWS_PROXY"]
    assert any("ListGradesFn" in json.dumps(m["Properties"]["Integration"]["Uri"]) for m in gets)
    fn = next(
        r for lid, r in templates["api"].find_resources("AWS::Lambda::Function").items() if lid.startswith("ListGradesFn")
    )
    assert fn["Properties"]["Handler"] == "grading.handlers.list_grades"
    assert set(fn["Properties"]["Environment"]["Variables"]) == {"SESSION_TABLE", "GRADING_TABLE", "TENANT_ROLE_ARN"}


def test_list_grades_role_reads_only_through_its_tenant_role(templates):
    actions = {a for s in _statements(templates["api"], "ListGradesRole") for a in _as_list(s["Action"])}
    assert not any(a.startswith(("dynamodb:", "states:")) for a in actions)
    tenant = _statements(templates["api"], "ListGradesTenantRole")
    dynamo = [s for s in tenant if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))]
    assert sorted(_as_list(s["Action"])[0] for s in dynamo) == ["dynamodb:GetItem", "dynamodb:Query"]
    assert all(len(_as_list(s["Action"])) == 1 and "dynamodb:LeadingKeys" in json.dumps(s["Condition"]) for s in dynamo)
    query = next(s for s in dynamo if _as_list(s["Action"]) == ["dynamodb:Query"])
    assert "GradingHistory" in json.dumps(query["Resource"])


def test_grade_role_is_a_listed_exception_and_fits_the_boundary(templates):
    assert tenancy.ROLE_EXCEPTIONS["GradeRole"].strip()
    actions = {a for s in _statements(templates["grading"], "GradeRole") for a in _as_list(s["Action"])}
    assert {"dynamodb:PutItem", "dynamodb:Query", "execute-api:ManageConnections"} <= actions
    assert not any(a.startswith("s3:") for a in actions)
    for action in actions:
        assert action in BOUNDARY_ACTIONS or f"{action.split(':')[0]}:*" in BOUNDARY_ACTIONS, action


def test_every_grading_role_has_the_boundary(templates):
    for name, prefixes in (("grading", ("GradeRole", "GradeMachineRole")), ("api", ("GradeStartRole", "GradeStartTenantRole", "ListGradesRole", "ListGradesTenantRole"))):
        found = 0
        for lid, res in templates[name].find_resources("AWS::IAM::Role").items():
            if lid.startswith(prefixes):
                assert "PermissionsBoundary" in res["Properties"], lid
                found += 1
        assert found == len(prefixes), name
