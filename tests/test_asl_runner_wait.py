"""The test interpreter's support for `.waitForTaskToken`."""
import pytest
from asl_runner import Runner, TaskError

WAIT = "arn:aws:states:::lambda:invoke.waitForTaskToken"


def machine(catch=True):
    wait = {
        "Type": "Task",
        "Resource": WAIT,
        "Parameters": {"FunctionName": "StoreFn123", "Payload": {"id.$": "$.id", "token.$": "$$.Task.Token"}},
        "ResultPath": "$.picked",
        "TimeoutSeconds": 604800,
        "End": True,
    }
    if catch:
        wait["Catch"] = [{"ErrorEquals": ["States.Timeout"], "Next": "Expire", "ResultPath": "$.error"}]
    return {
        "StartAt": "Wait",
        "States": {"Wait": wait, "Expire": {"Type": "Pass", "Result": "expired", "ResultPath": "$.status", "End": True}},
    }


def test_the_function_gets_the_token_and_the_hook_result_lands_at_result_path():
    seen = []
    runner = Runner(machine(), {"StoreFn": lambda e: seen.append(e)}, on_wait=lambda token, payload: {"got": token})
    out = runner.run({"id": "x"})
    assert seen == [{"id": "x", "token": "token-1"}]
    assert out["picked"] == {"got": "token-1"}
    assert runner.tokens == ["token-1"]
    assert runner.calls == [("StoreFn", {"id": "x", "token": "token-1"})]


def test_each_wait_gets_a_new_token():
    runner = Runner(machine(), {"StoreFn": lambda e: None}, on_wait=lambda token, payload: {})
    runner.run({"id": "1"})
    runner.run({"id": "2"})
    assert runner.tokens == ["token-1", "token-2"]


def test_a_timeout_from_the_hook_follows_the_catch():
    def expire(token, payload):
        raise TaskError("States.Timeout")

    out = Runner(machine(), {"StoreFn": lambda e: None}, on_wait=expire).run({"id": "x"})
    assert out["status"] == "expired" and out["error"]["Error"] == "States.Timeout"
    assert "picked" not in out


def test_a_timeout_without_a_catch_fails_the_run():
    def expire(token, payload):
        raise TaskError("States.Timeout")

    with pytest.raises(TaskError):
        Runner(machine(catch=False), {"StoreFn": lambda e: None}, on_wait=expire).run({"id": "x"})


def test_an_error_in_the_function_never_reaches_the_wait():
    def boom(event):
        raise ValueError("no row")

    waited = []
    runner = Runner(machine(), {"StoreFn": boom}, on_wait=lambda t, p: waited.append(t))
    with pytest.raises(ValueError):
        runner.run({"id": "x"})
    assert waited == []


def test_no_hook_fails_loudly():
    with pytest.raises(RuntimeError, match="on_wait"):
        Runner(machine(), {"StoreFn": lambda e: None}).run({"id": "x"})


def test_a_context_path_outside_a_wait_is_an_error():
    definition = {
        "StartAt": "A",
        "States": {"A": {"Type": "Task", "Resource": "Fn", "Parameters": {"t.$": "$$.Task.Token"}, "End": True}},
    }
    with pytest.raises(KeyError):
        Runner(definition, {"Fn": lambda e: e}).run({})
