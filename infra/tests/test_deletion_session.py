"""DeleteSession definition and the DELETE /sessions/{id} wiring."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import asl_runner  # noqa: E402

ORDER = ["SessionDeleteVectors", "SessionDeleteRows", "SessionRecordCompletion", "SessionDone"]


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
    return asl_runner.definition_from_template(templates["deletion"].to_json(), "DeleteSession")


def test_steps_run_in_order_with_the_rows_last(definition):
    s = definition["States"]
    assert definition["StartAt"] == "SessionStopExecutions"
    assert s["SessionStopExecutions"]["Next"] == "SessionDeleteFiles"
    assert s["SessionDeleteFiles"]["Next"] == "SessionAnswerStopped"
    for here, there in zip(ORDER, ORDER[1:]):
        assert s[here]["Next"] == there
    assert s["SessionDone"]["Type"] == "Succeed"


def test_a_stopped_answer_run_waits_out_transcribe_then_clears_the_files_again(definition):
    s = definition["States"]
    choice = s["SessionAnswerStopped"]
    assert choice["Choices"] == [{"Variable": "$.stop.answers", "BooleanEquals": True, "Next": "SessionWaitForTranscribe"}]
    assert choice["Default"] == "SessionNoLateFiles"
    # Longer than EvaluateAnswer's ten minutes of Transcribe polling.
    assert s["SessionWaitForTranscribe"]["Seconds"] > 600
    assert s["SessionWaitForTranscribe"]["Next"] == "SessionSweepFiles"
    assert s["SessionSweepFiles"]["Resource"] == s["SessionDeleteFiles"]["Resource"]
    assert s["SessionSweepFiles"]["Parameters"] == s["SessionDeleteFiles"]["Parameters"]
    assert s["SessionSweepFiles"]["Next"] == s["SessionNoLateFiles"]["Next"] == "SessionDeleteVectors"
    assert s["SessionNoLateFiles"]["ResultPath"] == "$.sweep"
    # Room for the wait and the sync retries.
    assert definition["TimeoutSeconds"] == 2700


def test_the_machine_reuses_the_profile_step_functions(templates, definition):
    def functions(d):
        return {st["Resource"] for st in d["States"].values() if st["Type"] == "Task"}

    profile = asl_runner.definition_from_template(templates["deletion"].to_json(), "DeleteProfile")
    assert functions(definition) <= functions(profile)


def test_every_task_retries_has_a_timeout_and_catches_to_the_failure_record(definition):
    for name, state in definition["States"].items():
        if state["Type"] != "Task" or name == "SessionRecordFailure":
            continue
        assert any(r["ErrorEquals"] == ["States.ALL"] and r["MaxAttempts"] >= 2 for r in state["Retry"]), name
        assert state["TimeoutSeconds"] > 0, name
        assert state["Catch"][0]["Next"] == "SessionRecordFailure", name
    retry = definition["States"]["SessionDeleteVectors"]["Retry"]
    assert retry[0]["ErrorEquals"] == ["ResyncBusy"] and retry[-1]["ErrorEquals"] == ["States.ALL"]
    assert definition["States"]["SessionRecordFailure"]["Next"] == "SessionDeletionFailed"


def test_machine_name_and_logs_keep_the_input_out(templates):
    machines = templates["deletion"].find_resources("AWS::StepFunctions::StateMachine")
    props = [m["Properties"] for m in machines.values() if m["Properties"]["StateMachineName"].endswith("-DeleteSession")]
    assert len(props) == 1

    assert props[0]["LoggingConfiguration"]["IncludeExecutionData"] is False


def test_start_role_starts_only_the_session_machine_and_the_tenant_role_only_flags_a_row(templates):
    statements = _statements(templates["api"], "DeleteSessionStartRole")
    actions = {a for st in statements for a in _as_list(st["Action"]) if not a.startswith("logs:") and not a.startswith("xray:")}
    assert actions == {"states:StartExecution", "states:DescribeExecution", "sts:AssumeRole", "sts:TagSession"}
    text = json.dumps(statements)
    assert "DeleteSession" in text and "DeleteProfile" not in text and "s3:" not in text and "dynamodb" not in text
    tenant = _statements(templates["api"], "DeleteSessionStartTenantRole")
    tenant_actions = {a for st in tenant for a in _as_list(st["Action"])}
    assert "dynamodb:UpdateItem" in tenant_actions
    assert not {"dynamodb:DeleteItem", "dynamodb:PutItem", "dynamodb:Query", "dynamodb:GetItem"} & tenant_actions
    assert "dynamodb:LeadingKeys" in json.dumps(tenant)


def test_start_function_environment(templates):
    fns = templates["api"].find_resources("AWS::Lambda::Function")
    fn = next(f for f in fns.values() if f["Properties"]["Handler"] == "deletion.handlers.start_session_deletion")
    assert set(fn["Properties"]["Environment"]["Variables"]) == {
        "DELETE_SESSION_STATE_MACHINE_ARN",
        "SESSION_TABLE",
        "TENANT_ROLE_ARN",
    }


def test_the_worker_gains_no_new_actions_for_session_deletion(templates):
    statements = _statements(templates["deletion"], "DeletionWorkerRole")
    actions = {a for st in statements for a in _as_list(st["Action"]) if not a.startswith("logs:") and not a.startswith("xray:")}
    banned = {"s3:GetObject", "s3:PutObject", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:GetItem"}
    assert not banned & actions
