"""DeleteProfile definition and the DELETE /profile wiring (spec 09)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import asl_runner  # noqa: E402
import tenancy  # noqa: E402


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
    return asl_runner.definition_from_template(templates["deletion"].to_json(), "DeleteProfile")


ORDER = ["StopExecutions", "DeleteRows", "DeleteFiles", "DeleteVectors", "DeleteConnections", "RecordCompletion", "Done"]


def test_steps_run_in_order_and_end_in_success(definition):
    s = definition["States"]
    assert definition["StartAt"] == "StopExecutions"
    for here, there in zip(ORDER, ORDER[1:]):
        assert s[here]["Next"] == there
    assert s["Done"]["Type"] == "Succeed"


def test_every_task_retries_has_a_timeout_and_catches_to_the_failure_record(definition):
    for name, state in definition["States"].items():
        if state["Type"] != "Task" or name == "RecordFailure":
            continue
        assert any(r["ErrorEquals"] == ["States.ALL"] and r["MaxAttempts"] >= 2 for r in state["Retry"]), name
        assert state["TimeoutSeconds"] > 0, name
        assert state["Catch"][0]["Next"] == "RecordFailure", name
    assert definition["States"]["RecordFailure"]["Next"] == "DeletionFailed"
    assert definition["States"]["DeletionFailed"]["Type"] == "Fail"


def test_a_busy_sync_gets_its_own_longer_retry_first(definition):
    retry = definition["States"]["DeleteVectors"]["Retry"]
    assert retry[0]["ErrorEquals"] == ["ResyncBusy"] and retry[0]["MaxAttempts"] >= 5
    assert retry[-1]["ErrorEquals"] == ["States.ALL"]


def test_steps_get_only_the_user_id_and_the_records_none(definition):
    s = definition["States"]
    for name in ORDER[:5]:
        assert s[name]["Parameters"] == {"user_id.$": "$.user_id"}
    assert "user_id" not in json.dumps(s["RecordCompletion"]["Parameters"])
    assert s["RecordFailure"]["Parameters"] == {}


def test_machine_name_and_logs_keep_the_input_out(templates):
    machine = next(iter(templates["deletion"].find_resources("AWS::StepFunctions::StateMachine").values()))["Properties"]
    assert machine["StateMachineName"].endswith("-DeleteProfile")
    assert machine["LoggingConfiguration"]["IncludeExecutionData"] is False
    groups = templates["deletion"].find_resources("AWS::Logs::LogGroup")
    assert any("KmsKeyId" in g["Properties"] for g in groups.values())


def test_delete_profile_route_calls_the_start_lambda_not_a_stub(templates):
    methods = templates["api"].find_resources("AWS::ApiGateway::Method")
    delete = [m for m in methods.values() if m["Properties"]["HttpMethod"] == "DELETE"]
    # DELETE /profile and DELETE /sessions/{id}
    assert len(delete) == 2
    for m in delete:
        assert m["Properties"]["Integration"]["Type"] == "AWS_PROXY"
        assert m["Properties"]["AuthorizationType"] == "COGNITO_USER_POOLS"


def test_start_role_can_only_start_and_describe_the_delete_machine(templates):
    statements = _statements(templates["api"], "DeleteStartRole")
    actions = {a for st in statements for a in _as_list(st["Action"]) if not a.startswith("logs:") and not a.startswith("xray:")}
    assert actions == {"states:StartExecution", "states:DescribeExecution"}
    text = json.dumps(statements)
    assert "DeleteProfile" in text and "dynamodb" not in text and "s3:" not in text


def test_start_function_gets_the_machine_arn_and_no_table_names(templates):
    fns = templates["api"].find_resources("AWS::Lambda::Function")
    fn = next(f for f in fns.values() if f["Properties"]["Handler"] == "deletion.handlers.start_deletion")
    assert set(fn["Properties"]["Environment"]["Variables"]) == {"DELETE_STATE_MACHINE_ARN"}


def test_worker_can_stop_only_the_three_named_machines_and_start_the_one_sync(templates):
    statements = _statements(templates["deletion"], "DeletionWorkerRole")
    by_action = {}
    for st in statements:
        for a in _as_list(st["Action"]):
            by_action.setdefault(a, []).append(json.dumps(st["Resource"]))
    for action in ("states:ListExecutions", "states:StopExecution", "states:DescribeExecution"):
        text = " ".join(by_action[action])
        assert all(n in text for n in ("ProvisionSession", "GradeSession", "EvaluateAnswer")), action
    assert "knowledge-base/" in " ".join(by_action["bedrock:StartIngestionJob"])
    # No reads of user content and no writes other than deletes.
    banned = {"s3:GetObject", "s3:PutObject", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:GetItem", "bedrock:InvokeModel"}
    assert not banned & set(by_action)


def test_worker_is_a_listed_tenancy_exception_with_a_reason():
    assert tenancy.ROLE_EXCEPTIONS["DeletionWorkerRole"].strip()


def test_tenancy_check_passes_for_the_deletion_stack(templates):
    assert tenancy.check_template(templates["deletion"].to_json()) == []
    assert tenancy.check_template(templates["api"].to_json()) == []
