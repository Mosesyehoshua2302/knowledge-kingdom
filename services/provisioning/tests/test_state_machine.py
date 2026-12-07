"""Run the real ProvisionSession definition against stub specialists and moto DynamoDB.

The definition comes from the infra snapshot (infra/tests/snapshots/provisioning.json),
which the infra tests keep in step with the CDK code.
"""
import json
from pathlib import Path

import pytest

import asl_runner
from agents.router import agent as router
from agents.stubs.specialists import StubFailure, stub_specialist
from asl_runner import Runner, TaskError
from provisioning import handlers

SNAPSHOT = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots" / "provisioning.json"
TABS = ("technical", "behavioral", "experience", "company")
GAP = {
    "matched_skills": ["python"],
    "critical_gaps": [{"skill": "kubernetes", "jd_ref": "jd:s1:requirements:2", "severity": "high"}],
    "verification_points": [{"claim": "led a team of five", "resume_ref": "resume:experience:0"}],
    "competencies": ["ownership"],
    "company": "Acme",
    "fit_score": 70,
    "fit_rationale": "ok",
}


@pytest.fixture(scope="module")
def definition():
    return asl_runner.definition_from_template(json.loads(SNAPSHOT.read_text()))


class Specialists:
    """Stands in for the deployed agents. Records which agents were called, in order."""

    def __init__(self, fail=(), fail_error=None):
        self.fail = set(fail)
        self.fail_error = fail_error
        self.called = []

    def invoke_agent(self, event):
        agent, payload = event["agent"], event["payload"]
        self.called.append((agent, payload.get("tab")))
        if agent == "profiler":
            return {}
        if agent == "router":
            result = router.handler(payload)
        else:
            tab = payload["tab"]
            if tab in self.fail:
                raise (TaskError(self.fail_error) if self.fail_error else StubFailure(f"{tab} failed"))
            assert set(payload["brief"]) >= {"covered_topics", "difficulty", "mode"}
            result = stub_specialist(tab)
        if "error" in result:
            raise handlers.AgentError(result["error"])
        return result


def machine(definition, specialists):
    return Runner(
        definition,
        {
            "InvokeAgentFn": specialists.invoke_agent,
            "MarkTabFn": handlers.mark_tab,
            "PlanTabsFn": handlers.plan_tabs,
            "WriteTabFn": handlers.write_tab,
        },
    )


@pytest.fixture
def seeded(cloud):
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET gap_analysis = :g",
        ExpressionAttributeValues={":g": GAP},
    )
    for user in ("user-a", "user-b"):
        for n in (1, 2):
            cloud["connections"].put_item(Item={"connection_id": f"{user}-c{n}", "user_id": user})
    return cloud


def row(cloud, user="user-a"):
    return cloud["sessions"].get_item(Key={"user_id": user, "session_id": "s1"})["Item"]


def sent_to(cloud, user):
    return [msg for conn, msg in cloud["ws"].sent if conn.startswith(user)]


START = {"user_id": "user-a", "session_id": "s1", "index_version": 1}


def test_all_four_tabs_reach_ready(definition, seeded):
    specialists = Specialists()
    machine(definition, specialists).run(START)
    item = row(seeded)
    assert item["tab_status"] == {tab: "ready" for tab in TABS}
    assert {c["card_type"] for c in item["flashcards"]} == set(TABS)
    assert item["company_brief"]["mission"]
    # Behavioral is only briefed after the company brief is written.
    specialist_order = [tab for agent, tab in specialists.called if agent not in ("router", "profiler")]
    assert specialist_order.index("company") < specialist_order.index("behavioral")


def test_one_specialist_fails_and_the_other_tabs_still_become_ready(definition, seeded):
    machine(definition, Specialists(fail={"technical"})).run(START)
    status = row(seeded)["tab_status"]
    assert status == {"technical": "failed", "behavioral": "ready", "experience": "ready", "company": "ready"}
    cards = row(seeded)["flashcards"]
    assert "technical" not in {c["card_type"] for c in cards}
    mine = sent_to(seeded, "user-a")
    # Two sockets for user-a, so every event arrives twice, and user-b hears nothing.
    assert sorted(m["tab"] for m in mine if m["type"] == "tab_ready") == sorted(2 * ["behavioral", "company", "experience"])
    assert [m["tab"] for m in mine if m["type"] == "tab_failed"] == ["technical", "technical"]
    assert len(mine) == 2 * 4
    assert sent_to(seeded, "user-b") == []
    assert row(seeded, "user-b")["tab_status"] == {}


def test_company_failure_also_fails_behavioral_but_not_the_rest(definition, seeded):
    machine(definition, Specialists(fail={"company"})).run(START)
    status = row(seeded)["tab_status"]
    assert status == {"company": "failed", "behavioral": "failed", "technical": "ready", "experience": "ready"}


def test_behavioral_failure_leaves_company_ready(definition, seeded):
    machine(definition, Specialists(fail={"behavioral"})).run(START)
    status = row(seeded)["tab_status"]
    assert status["company"] == "ready" and status["behavioral"] == "failed"


def test_every_specialist_missing_means_failed_tabs_and_a_finished_run(definition, seeded):
    class NothingDeployed(Specialists):
        def invoke_agent(self, event):
            if event["agent"] in ("router", "profiler"):
                return super().invoke_agent(event)
            raise handlers.AgentNotDeployed(event["agent"])

    machine(definition, NothingDeployed()).run(START)
    assert row(seeded)["tab_status"] == {tab: "failed" for tab in TABS}


def test_profiler_failure_marks_all_tabs_failed_and_fails_the_run(definition, seeded):
    class BadProfiler(Specialists):
        def invoke_agent(self, event):
            if event["agent"] == "profiler":
                raise handlers.AgentError("could not read resume or JD")
            return super().invoke_agent(event)

    specialists = BadProfiler()
    # The Profiler only runs when the session has no gap analysis yet.
    seeded["sessions"].update_item(Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="REMOVE gap_analysis")
    with pytest.raises(asl_runner.Failed) as caught:
        machine(definition, specialists).run(START)
    assert caught.value.error == "ProfileFailed"
    assert row(seeded)["tab_status"] == {tab: "failed" for tab in TABS}
    assert not any(agent in ("technical", "behavioral") for agent, _ in specialists.called)


def test_throttled_specialist_is_retried_then_succeeds(definition, seeded):
    class Throttled(Specialists):
        def __init__(self):
            super().__init__()
            self.throttled_once = False

        def invoke_agent(self, event):
            if event["agent"] == "technical" and not self.throttled_once:
                self.throttled_once = True
                raise TaskError("Lambda.TooManyRequestsException")
            return super().invoke_agent(event)

    runner = machine(definition, Throttled())
    runner.run(START)
    assert row(seeded)["tab_status"]["technical"] == "ready"
    technical_runs = [e for fn, e in runner.calls if fn == "InvokeAgentFn" and e["agent"] == "technical"]
    assert len(technical_runs) == 2


def test_other_errors_are_not_retried(definition, seeded):
    runner = machine(definition, Specialists(fail={"technical"}))
    runner.run(START)
    technical_runs = [e for fn, e in runner.calls if fn == "InvokeAgentFn" and e["agent"] == "technical"]
    assert len(technical_runs) == 1


def test_retries_stop_after_two_attempts_and_the_tab_fails(definition, seeded):
    runner = machine(definition, Specialists(fail={"technical"}, fail_error="Lambda.ServiceException"))
    runner.run(START)
    technical_runs = [e for fn, e in runner.calls if fn == "InvokeAgentFn" and e["agent"] == "technical"]
    assert len(technical_runs) == 3  # first try plus two retries
    assert row(seeded)["tab_status"]["technical"] == "failed"


# The interpreter itself, on a tiny hand-written machine.

def test_runner_follows_catch_and_result_path():
    definition = {
        "StartAt": "A",
        "States": {
            "A": {
                "Type": "Task", "Resource": "Boom", "Parameters": {"x.$": "$.x"}, "ResultPath": "$.a",
                "Catch": [{"ErrorEquals": ["States.ALL"], "Next": "B", "ResultPath": "$.err"}],
                "Next": "Never",
            },
            "Never": {"Type": "Fail", "Error": "Unexpected"},
            "B": {"Type": "Pass", "End": True},
        },
    }

    def boom(event):
        raise ValueError(event["x"])

    out = Runner(definition, {"Boom": boom}).run({"x": "hi"})
    assert out["err"]["Error"] == "Lambda.Unknown" and out["x"] == "hi" and "a" not in out
