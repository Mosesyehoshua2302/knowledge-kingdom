"""Idempotent provisioning, single-tab retry and the four real specialists in ProvisionSession."""
import json

import pytest

from agents.shared import state
from provisioning import aws, handlers, retry
from provisioning.common import ProvisionError

from .conftest import card
from .test_state_machine import (  # noqa: F401
    REAL,
    START,
    TABS,
    RealSpecialists,
    Specialists,
    definition,
    deployed,
    machine,
    row,
    seeded,
)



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


class NoSuchExecution(Exception):
    pass


class FakeSfn:
    class exceptions:
        ExecutionDoesNotExist = NoSuchExecution

    def __init__(self):
        self.started = []
        self.described = []
        self.executions = {}  # execution ARN -> status

    def describe_execution(self, executionArn):
        self.described.append(executionArn)
        if executionArn not in self.executions:
            raise NoSuchExecution()
        return {"executionArn": executionArn, "status": self.executions[executionArn]}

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
    machine(definition, Specialists(fail={"company", "behavioral"})).run(START)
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


# The four real specialists in ProvisionSession
def test_rerun_after_a_real_failure_rebuilds_only_that_tab(definition, deployed):
    machine(definition, RealSpecialists(fail={"experience"})).run(START)
    assert row(deployed)["tab_status"]["experience"] == "failed"
    others = {t: card_ids(deployed, t) for t in ("technical", "behavioral", "company")}
    again = RealSpecialists()
    machine(definition, again).run(START)
    assert row(deployed)["tab_status"] == {t: "ready" for t in TABS}
    assert {t: card_ids(deployed, t) for t in others} == others
    assert card_ids(deployed, "experience")[0] == "exp-0001"
    assert [a for a, _ in again.called if a != "router"] == ["experience_auditor"]


def test_real_specialists_only_see_their_own_brief(definition, deployed, monkeypatch):
    seen = {}
    real = dict(REAL)

    class Recording:
        def __init__(self, agent):
            self.agent = agent

        def handler(self, payload, model):
            seen[self.agent] = payload["brief"]
            return real[self.agent].handler(payload, model=model)

    for agent in real:
        monkeypatch.setitem(REAL, agent, Recording(agent))
    machine(definition, RealSpecialists()).run(START)
    assert set(seen["technical"]) == {"critical_gaps", "covered_topics", "difficulty", "mode", "focus_topics", "card_count"}
    assert set(seen["experience_auditor"]) == {"verification_points", "covered_topics", "difficulty", "mode", "focus_topics", "card_count"}
    assert set(seen["company_researcher"]) == {"company", "covered_topics", "difficulty", "mode"}
    assert set(seen["behavioral"]) == {"competencies", "company_brief", "covered_topics", "difficulty", "mode", "focus_topics", "card_count"}


# POST /sessions/{id}/tabs/{tab}/retry
def retry_event(user="user-a", sid="s1", tab="technical", **extra):
    event = {"pathParameters": {"id": sid, "tab": tab}, **extra}
    if user is not None:
        event["requestContext"] = {"authorizer": {"claims": {"sub": user}}}
    return event


def test_route_starts_a_run_for_the_failed_tab(sfn, seeded):
    state.set_tab_status("user-a", "s1", "technical", "failed")
    out = handlers.retry_tab_route(retry_event(), None)
    assert out["statusCode"] == 202
    assert json.loads(out["body"]) == {"session_id": "s1", "tabs": ["technical"], "status": "provisioning"}
    payload = json.loads(sfn.started[0]["input"])
    assert payload == {"user_id": "user-a", "session_id": "s1", "index_version": 1, "tabs": ["technical"]}


def test_route_retries_behavioral_with_company(sfn, seeded):
    state.set_tab_status("user-a", "s1", "company", "failed")
    state.set_tab_status("user-a", "s1", "behavioral", "failed")
    out = handlers.retry_tab_route(retry_event(tab="company"), None)
    assert json.loads(out["body"])["tabs"] == ["company", "behavioral"]
    assert json.loads(sfn.started[0]["input"])["tabs"] == ["company", "behavioral"]


@pytest.mark.parametrize(
    "event, code",
    [
        (retry_event(user="user-c"), 404),  # another user's session reads as missing
        (retry_event(tab="salary"), 404),
        (retry_event(sid="nope"), 404),
        (retry_event(user=None), 401),
    ],
)
def test_route_refuses_and_starts_nothing(sfn, seeded, event, code):
    state.set_tab_status("user-a", "s1", "technical", "failed")
    assert handlers.retry_tab_route(event, None)["statusCode"] == code
    assert sfn.started == []


@pytest.mark.parametrize("status", ["ready", "provisioning"])
def test_route_conflicts_when_the_tab_is_not_failed(sfn, seeded, status):
    state.set_tab_status("user-a", "s1", "technical", status)
    assert handlers.retry_tab_route(retry_event(), None)["statusCode"] == 409
    assert sfn.started == []


def test_body_and_query_never_change_the_scope(sfn, seeded):
    state.set_tab_status("user-a", "s1", "technical", "failed")
    state.set_tab_status("user-a", "s1", "experience", "failed")
    hostile = {"user_id": "user-b", "session_id": "s2", "tabs": ["experience"]}
    event = retry_event(body=json.dumps(hostile), queryStringParameters=hostile)
    assert handlers.retry_tab_route(event, None)["statusCode"] == 202
    payload = json.loads(sfn.started[0]["input"])
    assert (payload["user_id"], payload["session_id"], payload["tabs"]) == ("user-a", "s1", ["technical"])


def test_route_conflicts_when_the_run_already_exists(sfn, seeded, monkeypatch):
    from botocore.exceptions import ClientError

    def taken(**kwargs):
        raise ClientError({"Error": {"Code": "ExecutionAlreadyExists", "Message": "taken"}}, "StartExecution")

    monkeypatch.setattr(sfn, "start_execution", taken)
    state.set_tab_status("user-a", "s1", "technical", "failed")
    out = handlers.retry_tab_route(retry_event(), None)
    assert out["statusCode"] == 409
    assert json.loads(out["body"]) == {"error": "only a failed or stalled tab can be retried"}


def test_route_other_start_errors_are_a_plain_500(sfn, seeded, monkeypatch):
    from botocore.exceptions import ClientError

    def broken(**kwargs):
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "secret internals"}}, "StartExecution")

    monkeypatch.setattr(sfn, "start_execution", broken)
    state.set_tab_status("user-a", "s1", "technical", "failed")
    out = handlers.retry_tab_route(retry_event(), None)
    assert out["statusCode"] == 500 and "secret" not in out["body"]
