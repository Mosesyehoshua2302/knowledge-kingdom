"""DeleteProfile run end to end against moto, with the real state machine definition (spec 09 tasks 5, 5.1).

The definition comes from the infra snapshot (infra/tests/snapshots/deletion.json),
which the infra tests keep in step with the CDK code.
"""
import json
import logging
from pathlib import Path

import pytest

import asl_runner
from asl_runner import Failed, Runner, TaskError
from deletion import handlers
from deletion.common import ResyncBusy

from .conftest import KEYS, MACHINES, seed, snapshot

SNAPSHOT = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots" / "deletion.json"
A, B = "user-a", "user-a2"  # B's id starts with A's id, to catch a prefix that forgets the slash
STEPS = {
    "StopExecutionsFn": handlers.stop_executions,
    "DeleteRowsFn": handlers.delete_rows,
    "DeleteFilesFn": handlers.delete_files,
    "DeleteVectorsFn": handlers.delete_vectors,
    "DeleteConnectionsFn": handlers.delete_connections,
    "RecordCompletionFn": handlers.record_completion,
    "RecordFailureFn": handlers.record_failure,
}


@pytest.fixture(scope="module")
def definition():
    return asl_runner.definition_from_template(json.loads(SNAPSHOT.read_text()), "DeleteProfile")


def as_lambda(fn, outputs=None, fail=None):
    """Run a handler the way Lambda would: an exception becomes a Step Functions error named for its class."""

    def run(event):
        if fail and fail():
            raise RuntimeError("injected failure")
        try:
            out = fn(event)
        except Exception as exc:
            raise TaskError(type(exc).__name__, str(exc)) from exc
        if outputs is not None:
            outputs.append(out)
        return out

    return run


def machine(definition, outputs=None, fails=None):
    fails = fails or {}
    return Runner(definition, {name: as_lambda(fn, outputs if name == "RecordCompletionFn" else None, fails.get(name)) for name, fn in STEPS.items()})


def test_removes_everything_for_the_user_and_nothing_for_anyone_else(cloud, definition):
    seed(cloud, A)
    seed(cloud, B)
    before_b = snapshot(cloud, B)
    assert len(snapshot(cloud, A)["keys"]) == len(KEYS)
    cloud["steps"].add_run(MACHINES[0], A, "run-a")
    cloud["steps"].add_run(MACHINES[1], B, "run-b")

    machine(definition).run({"user_id": A})

    left = snapshot(cloud, A)
    assert left == {"SessionState": [], "GradingHistory": [], "UserProfile": [], "Connections": [], "keys": []}
    assert snapshot(cloud, B) == before_b
    assert cloud["steps"].stopped == [MACHINES[0].replace(":stateMachine:", ":execution:") + ":run-a"]
    assert cloud["agent"].jobs == [("kb-1", "ds-1")]


def test_a_second_run_changes_nothing(cloud, definition):
    seed(cloud, A)
    seed(cloud, B)
    machine(definition).run({"user_id": A})
    before_b = snapshot(cloud, B)
    outputs = []

    machine(definition, outputs).run({"user_id": A})

    assert outputs[0]["counts"] == {"stopped": 0, "sessions": 0, "grades": 0, "profile": 0, "files": 0, "chunks": 0, "connections": 0}
    assert snapshot(cloud, A)["keys"] == []
    assert snapshot(cloud, B) == before_b


def test_an_injected_failure_is_retried_and_the_run_completes(cloud, definition):
    seed(cloud, A)
    seed(cloud, B)
    tries = {"n": 0}

    def flaky():
        tries["n"] += 1
        return tries["n"] == 1

    runner = machine(definition, fails={"DeleteFilesFn": flaky})
    runner.run({"user_id": A})

    assert sum(1 for name, _ in runner.calls if name == "DeleteFilesFn") == 2
    assert snapshot(cloud, A)["keys"] == []
    assert len(snapshot(cloud, B)["keys"]) == len(KEYS)


def test_a_busy_sync_is_retried(cloud, definition):
    seed(cloud, A)
    cloud["agent"].busy = 2
    runner = machine(definition)
    runner.run({"user_id": A})
    assert sum(1 for name, _ in runner.calls if name == "DeleteVectorsFn") == 3
    assert len(cloud["agent"].jobs) == 1


def test_a_step_that_keeps_failing_records_a_failure_with_no_user_data(cloud, definition, caplog):
    seed(cloud, A)
    runner = machine(definition, fails={"DeleteRowsFn": lambda: True})
    with caplog.at_level(logging.INFO), pytest.raises(Failed) as stopped:
        runner.run({"user_id": A})
    assert stopped.value.error == "DeletionFailed"
    failure = [e for name, e in runner.calls if name == "RecordFailureFn"]
    assert failure == [{}]
    assert A not in caplog.text
    # Nothing after the failed step ran, so the files are still there for the next try.
    assert len(snapshot(cloud, A)["keys"]) == len(KEYS)


def test_the_completion_record_has_no_user_id_or_email(cloud, definition, caplog):
    seed(cloud, A)
    outputs = []
    with caplog.at_level(logging.INFO):
        machine(definition, outputs).run({"user_id": A})
    record = json.dumps(outputs[0]) + caplog.text
    assert A not in record and "@" not in record and "example.com" not in record
    assert outputs[0]["status"] == "complete"
    assert outputs[0]["counts"]["sessions"] == 2 and outputs[0]["counts"]["files"] == 6 and outputs[0]["counts"]["chunks"] == 3


def test_every_step_takes_only_the_user_id_and_the_record_steps_never_see_it(definition):
    states = definition["States"]
    for name in ("StopExecutions", "DeleteRows", "DeleteFiles", "DeleteVectors", "DeleteConnections"):
        assert states[name]["Parameters"] == {"user_id.$": "$.user_id"}
    assert "user_id" not in json.dumps(states["RecordCompletion"]["Parameters"])
    assert states["RecordFailure"]["Parameters"] == {}


@pytest.mark.parametrize("bad", ["", None, "chunks", "a/b", "../x", "u*", 7])
def test_steps_refuse_an_unsafe_user_id(cloud, bad):
    seed(cloud, A)
    for fn in (handlers.stop_executions, handlers.delete_rows, handlers.delete_files, handlers.delete_vectors, handlers.delete_connections):
        with pytest.raises(ValueError):
            fn({"user_id": bad})
    assert len(snapshot(cloud, A)["keys"]) == len(KEYS)


def test_resync_busy_is_the_error_name_the_machine_retries():
    assert ResyncBusy.__name__ == "ResyncBusy"


def test_profile_deletion_removes_validation_logs_and_backup_pools(cloud, definition):
    seed(cloud, A)
    seed(cloud, B)
    for user in (A, B):
        for sid in ("s1", "s2"):
            cloud["ddb"].Table("SessionState").update_item(
                Key={"user_id": user, "session_id": sid},
                UpdateExpression="SET validation_log = :l, backup_cards = :b",
                ExpressionAttributeValues={":l": {"technical": [{"card_id_before": "tech-0001"}]}, ":b": [{"card_id": "tech-b01"}]},
            )
    before_b = snapshot(cloud, B)
    machine(definition).run({"user_id": A})
    assert snapshot(cloud, A)["SessionState"] == []
    assert snapshot(cloud, B) == before_b
    assert all("validation_log" in r for r in before_b["SessionState"])
