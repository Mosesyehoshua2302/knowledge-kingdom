"""Idempotent provisioning, single-tab retry and the real Experience Auditor in ProvisionSession."""
import json
from pathlib import Path

import pytest

from agents.experience_auditor import agent as experience
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval, state
from fixtures.builders import read
from ingestion.split import split_resume
from provisioning import aws, handlers, retry
from provisioning.common import ProvisionError

from .conftest import card
from .test_state_machine import GAP, START, TABS, Specialists, definition, machine, row, seeded  # noqa: F401

GOLDEN_CARDS = json.loads((Path(experience.__file__).parent / "tests" / "golden" / "cards.json").read_text())


def card_ids(cloud, tab):
    return [c["card_id"] for c in row(cloud)["flashcards"] if c["tab"] == tab]


# plan_tabs and mark_tab


def test_plan_builds_every_tab_and_profiles_on_a_new_session(cloud):
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {}})
    assert plan == {**{t: True for t in TABS}, "profile": True}
    assert row(cloud)["tab_status"] == {t: "provisioning" for t in TABS}


def test_plan_skips_ready_tabs_and_the_profiler_when_gap_analysis_exists(seeded):
    state.write_tab("user-a", "s1", "technical", [card()])
    state.set_tab_status("user-a", "s1", "company", "failed")
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {}})
    assert plan == {"technical": False, "behavioral": True, "experience": True, "company": True, "profile": False}
    assert row(seeded)["tab_status"]["technical"] == "ready"


def test_plan_limits_to_requested_tabs_and_rejects_unknown(seeded):
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {"tabs": ["experience"]}})
    assert [t for t in TABS if plan[t]] == ["experience"]
    assert row(seeded)["tab_status"] == {"experience": "provisioning"}
    with pytest.raises(ValueError):
        handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {"tabs": ["salary"]}})


def test_plan_on_a_fully_ready_session_does_nothing(seeded):
    for tab in TABS:
        state.set_tab_status("user-a", "s1", tab, "ready")
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {}})
    assert not any(plan.values())


def test_mark_failed_leaves_a_ready_tab_alone(cloud):
    state.set_tab_status("user-a", "s1", "technical", "ready")
    out = handlers.mark_tab({"user_id": "user-a", "session_id": "s1", "tabs": ["technical", "company"], "status": "failed"})
    assert out["changed"] == ["company"]
    assert row(cloud)["tab_status"] == {"technical": "ready", "company": "failed"}


# Re-running the machine


def test_rerunning_a_finished_session_adds_no_cards(definition, seeded):
    machine(definition, Specialists()).run(START)
    before = row(seeded)["flashcards"]
    again = Specialists()
    machine(definition, again).run(START)
    assert row(seeded)["flashcards"] == before
    assert row(seeded)["tab_status"] == {t: "ready" for t in TABS}
    assert again.called == []  # no Profiler, no Router, no specialist


def test_rerun_rebuilds_only_the_failed_tab(definition, seeded):
    machine(definition, Specialists(fail={"technical"})).run(START)
    others = {t: card_ids(seeded, t) for t in ("behavioral", "experience", "company")}
    again = Specialists()
    machine(definition, again).run(START)
    assert row(seeded)["tab_status"] == {t: "ready" for t in TABS}
    assert {t: card_ids(seeded, t) for t in others} == others
    assert len(card_ids(seeded, "technical")) == 8
    assert [a for a, _ in again.called if a not in ("router",)] == ["technical"]


def test_failed_profile_rerun_profiles_again(definition, seeded):
    seeded["sessions"].update_item(Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="REMOVE gap_analysis")
    calls = Specialists()
    machine(definition, calls).run(START)
    assert calls.called[0] == ("profiler", None)


# Single-tab retry


class FakeSfn:
    def __init__(self):
        self.started = []

    def start_execution(self, **kwargs):
        self.started.append(kwargs)
        return {"executionArn": f"arn:aws:states:us-east-1:111111111111:execution:x:{kwargs['name']}"}


@pytest.fixture
def sfn(monkeypatch, seeded):
    fake = FakeSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession")
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET index_version = :v", ExpressionAttributeValues={":v": 1}
    )
    return fake


def test_retry_starts_a_run_for_one_failed_tab_and_it_builds_only_that_tab(definition, sfn, seeded):
    machine(definition, Specialists(fail={"technical"})).run(START)
    out = retry.retry_tab("user-a", "s1", "technical")
    assert out["tabs"] == ["technical"]
    execution = sfn.started[0]
    payload = json.loads(execution["input"])
    assert payload == {"user_id": "user-a", "session_id": "s1", "index_version": 1, "tabs": ["technical"]}
    assert execution["name"].startswith("s1-retry-technical-")
    before = {t: card_ids(seeded, t) for t in ("behavioral", "experience", "company")}
    again = Specialists()
    machine(definition, again).run(payload)
    assert row(seeded)["tab_status"]["technical"] == "ready"
    assert {t: card_ids(seeded, t) for t in before} == before
    assert {tab for agent, tab in again.called} == {"technical"}


def test_retrying_company_also_retries_a_failed_behavioral(definition, sfn, seeded):
    machine(definition, Specialists(fail={"company"})).run(START)
    out = retry.retry_tab("user-a", "s1", "company")
    assert out["tabs"] == ["company", "behavioral"]
    machine(definition, Specialists()).run(json.loads(sfn.started[0]["input"]))
    assert row(seeded)["tab_status"] == {t: "ready" for t in TABS}


@pytest.mark.parametrize(
    "user, tab, status, code",
    [
        ("user-a", "technical", "ready", 409),
        ("user-a", "technical", None, 409),
        ("user-a", "salary", "failed", 400),
        ("user-c", "technical", "failed", 404),
        ("", "technical", "failed", 400),
    ],
)
def test_retry_refuses_what_it_should(sfn, seeded, user, tab, status, code):
    if status:
        state.set_tab_status("user-a", "s1", "technical", status)
    with pytest.raises(ProvisionError) as caught:
        retry.retry_tab(user, "s1", tab)
    assert caught.value.status == code
    assert sfn.started == []


def test_retry_cannot_touch_another_users_session(sfn, seeded):
    state.set_tab_status("user-a", "s1", "technical", "failed")
    with pytest.raises(ProvisionError):
        retry.retry_tab("user-b", "s1", "technical")  # user-b's s1 has no failed tab
    assert sfn.started == []


# The real Experience Auditor in the Experience branch


def test_experience_branch_runs_the_real_auditor_and_other_tabs_fail_alone(definition, seeded, monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase(split_resume("user-a", 1, read("resume_basic.txt"))))
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET index_version = :v, gap_analysis.verification_points = :vp",
        ExpressionAttributeValues={":v": 1, ":vp": GOLDEN_CARDS["brief"]["verification_points"]},
    )
    model = StubModel(json.dumps(GOLDEN_CARDS["model_output"]))

    class Deployed(Specialists):
        """Profiler, Router and Experience Auditor are deployed. The other three are not."""

        def invoke_agent(self, event):
            agent, payload = event["agent"], event["payload"]
            self.called.append((agent, payload.get("tab")))
            if agent == "experience_auditor":
                result = experience.handler(payload, model=model)
            elif agent in ("router", "profiler"):
                self.called.pop()
                return super().invoke_agent(event)
            else:
                raise handlers.AgentNotDeployed(agent)
            if "error" in result:
                raise handlers.AgentError(result["error"])
            return result

    machine(definition, Deployed()).run(START)
    item = row(seeded)
    assert item["tab_status"] == {"experience": "ready", "technical": "failed", "behavioral": "failed", "company": "failed"}
    cards = [c for c in item["flashcards"] if c["tab"] == "experience"]
    assert len(cards) == 8 and cards[0]["card_id"] == "exp-0001"
    assert "covered_topics" in json.loads(model.calls[0][1].split("BRIEF\n", 1)[1].split("\n\nCHUNKS", 1)[0])
