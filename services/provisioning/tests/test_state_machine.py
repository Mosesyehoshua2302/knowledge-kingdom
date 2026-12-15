"""Run the real ProvisionSession definition against stub specialists and moto DynamoDB.

The definition comes from the infra snapshot (infra/tests/snapshots/provisioning.json),
which the infra tests keep in step with the CDK code.
"""
import copy
import json
from pathlib import Path

import pytest

import asl_runner
from agents.behavioral import agent as behavioral
from agents.company_researcher import agent as company
from agents.experience_auditor import agent as experience
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.router import agent as router
from agents.shared import retrieval, state
from agents.shared.validate import validate
from agents.stubs.specialists import StubFailure, stub_specialist
from agents.technical import agent as technical
from asl_runner import Runner, TaskError
from fixtures.builders import read
from ingestion.split import split_jd, split_resume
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


AGENTS_DIR = Path(__file__).resolve().parents[3] / "agents"
REAL = {
    "technical": technical,
    "behavioral": behavioral,
    "experience_auditor": experience,
    "company_researcher": company,
}


def golden(agent: str) -> dict:
    return json.loads((AGENTS_DIR / agent / "tests" / "golden" / "cards.json").read_text())


# The gap analysis the goldens were written against: user-a's backend JD and basic resume.
REAL_GAP = {
    **GAP,
    "critical_gaps": golden("technical")["brief"]["critical_gaps"],
    "competencies": golden("behavioral")["brief"]["competencies"],
    "verification_points": golden("experience_auditor")["brief"]["verification_points"],
    "company": golden("company_researcher")["brief"]["company"],
}


def answers(agent: str) -> list[str]:
    """Canned model replies for one run of a real specialist."""
    data = golden(agent)
    if agent == "company_researcher":
        return [json.dumps(data["brief_output"]), json.dumps(data["model_output"])]
    return [json.dumps(data["model_output"])]


class RealSpecialists(Specialists):
    """The four deployed specialists, each run with a stub model on its golden output.
    A tab in `fail` gets a model that answers with nonsense, so the real agent returns an error."""

    def __init__(self, fail=()):
        super().__init__(fail)
        self.results = {}

    def invoke_agent(self, event):
        agent, payload = event["agent"], event["payload"]
        if agent not in REAL:
            return super().invoke_agent(event)
        self.called.append((agent, payload.get("tab")))
        replies = ["not json", "still not json"] if payload["tab"] in self.fail else answers(agent)
        result = REAL[agent].handler(payload, model=StubModel(*replies))
        self.results[payload["tab"]] = result
        if "error" in result:
            raise handlers.AgentError(result["error"])
        return result


@pytest.fixture
def deployed(seeded, monkeypatch):
    """Session row and knowledge base for the real specialists. user-b's chunks share the session id."""
    chunks = (
        split_jd("user-a", "s1", 1, read("jd_backend.txt"))
        + split_resume("user-a", 1, read("resume_basic.txt"))
        + split_jd("user-b", "s1", 1, read("jd_labeled.txt"))
    )
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase(chunks))
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET index_version = :v, gap_analysis = :g",
        ExpressionAttributeValues={":v": 1, ":g": REAL_GAP},
    )
    return seeded


def focus_handlers() -> dict:
    """The Lambdas of the focus wait (spec 10), next to the ones every test machine needs."""
    return {
        "BuildTopicsFn": handlers.build_topics,
        "MarkAwaitingFocusFn": handlers.mark_awaiting_focus,
        "StoreFocusTokenFn": handlers.store_focus_token,
        "ReleaseFocusFn": handlers.release_focus,
        "ExpireFocusFn": handlers.expire_focus,
        "PlanBatchesFn": handlers.plan_batches,
        "AccumulateBatchFn": handlers.accumulate_batch,
    }


def choose_defaults(token, payload):
    """on_wait for tests that are not about the pick: the user presses Use defaults at once."""
    state.set_focus(payload["user_id"], payload["session_id"], copy.deepcopy(state.DEFAULT_FOCUS))
    return {}


GOLDEN_COUNT = 8  # every golden model output holds 8 cards, and a brief with a card_count wants exactly that many


def choose_count(count):
    """on_wait: the user picks no topics and `count` cards on each of the three tabs."""
    def choose(token, payload):
        focus = {tab: {"topic_ids": [], "count": count} for tab in state.FOCUS_TABS}
        state.set_focus(payload["user_id"], payload["session_id"], focus)
        return {}

    return choose


def machine(definition, specialists, on_wait=None):
    if on_wait is None:
        # The real specialists answer with their golden 8 cards, so the pick must ask for 8.
        on_wait = choose_count(GOLDEN_COUNT) if isinstance(specialists, RealSpecialists) else choose_defaults
    return Runner(
        definition,
        {
            "InvokeAgentFn": specialists.invoke_agent,
            "MarkTabFn": handlers.mark_tab,
            "PlanTabsFn": handlers.plan_tabs,
            "ReportProgressFn": handlers.report_progress,
            "WriteTabFn": handlers.write_tab,
            **focus_handlers(),
        },
        on_wait=on_wait,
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
    assert len([m for m in mine if m["type"] not in ("tab_progress", "focus_ready")]) == 2 * 4
    assert sent_to(seeded, "user-b") == []
    assert row(seeded, "user-b")["tab_status"] == {}


def test_company_failure_leaves_behavioral_to_run_without_the_brief(definition, seeded):
    specialists = Specialists(fail={"company"})
    machine(definition, specialists).run(START)
    status = row(seeded)["tab_status"]
    assert status == {"company": "failed", "behavioral": "ready", "technical": "ready", "experience": "ready"}
    assert "company_brief" not in row(seeded)


# All four real specialists, each on a stub model with its golden output.
def test_all_four_real_specialists_build_their_tabs(definition, deployed):
    specialists = RealSpecialists()
    machine(definition, specialists).run(START)
    item = row(deployed)
    assert item["tab_status"] == {tab: "ready" for tab in TABS}
    prefixes = {"technical": "tech", "behavioral": "beh", "experience": "exp", "company": "co"}
    for tab, prefix in prefixes.items():
        cards = [c for c in item["flashcards"] if c["tab"] == tab]
        assert 8 <= len(cards) <= 12 and cards[0]["card_id"] == f"{prefix}-0001"
        assert {c["card_type"] for c in cards} == {tab}
    validate("company_brief", item["company_brief"])
    assert all(f["status"] == "unknown" for f in item["company_brief"]["recent_news"])
    assert specialists.results["behavioral"]["metadata"] == {"company_brief": "used"}
    assert sent_to(deployed, "user-b") == []


def test_one_real_specialist_fails_and_the_other_three_tabs_become_ready(definition, deployed):
    machine(definition, RealSpecialists(fail={"technical"})).run(START)
    item = row(deployed)
    assert item["tab_status"] == {"technical": "failed", "behavioral": "ready", "experience": "ready", "company": "ready"}
    assert "technical" not in {c["tab"] for c in item["flashcards"]}
    mine = sent_to(deployed, "user-a")
    # user-a has two sockets: tab_failed arrives once on each.
    assert sorted(conn for conn, m in deployed["ws"].sent if m["type"] == "tab_failed") == ["user-a-c1", "user-a-c2"]
    assert [m["tab"] for m in mine if m["type"] == "tab_failed"] == ["technical", "technical"]
    assert sorted(m["tab"] for m in mine if m["type"] == "tab_ready") == sorted(2 * ["behavioral", "company", "experience"])


def test_real_company_failure_leaves_behavioral_ready_with_the_brief_missing(definition, deployed):
    specialists = RealSpecialists(fail={"company"})
    machine(definition, specialists).run(START)
    item = row(deployed)
    assert item["tab_status"] == {"company": "failed", "behavioral": "ready", "technical": "ready", "experience": "ready"}
    assert "company_brief" not in item
    assert specialists.results["behavioral"]["metadata"] == {"company_brief": "missing"}
    assert [c for c in item["flashcards"] if c["tab"] == "behavioral"]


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
