"""Tab progress: conditional, monotonic writes, the state machine reporting them, and the stalled retry."""
import json
import time

import pytest

from agents.shared import state
from provisioning import handlers, progress, retry
from provisioning.common import ProvisionError

from .conftest import card
from .test_rerun_and_retry import FakeSfn, retry_event
from .test_state_machine import START, TABS, Specialists, definition, machine, row, seeded  # noqa: F401

ARN = "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession"
FIRST_RUN = "arn:aws:states:us-east-1:111111111111:execution:ProvisionSession:s1"
OLD = "2020-01-01T00:00:00Z"


def progress_of(cloud, tab, user="user-a"):
    return (row(cloud, user).get("tab_progress") or {}).get(tab)


def percent_of(cloud, tab):
    value = progress_of(cloud, tab)
    return int(value["percent"]) if value else None


# state.set_progress


def test_progress_goes_up_only(cloud):
    assert state.set_progress("user-a", "s1", "technical", 20, "Planning your questions")
    assert state.set_progress("user-a", "s1", "technical", 45, "Writing your questions")
    assert not state.set_progress("user-a", "s1", "technical", 45, "Writing your questions")
    assert not state.set_progress("user-a", "s1", "technical", 20, "Planning your questions")
    stored = progress_of(cloud, "technical")
    assert (int(stored["percent"]), stored["step"]) == (45, "Writing your questions")
    assert stored["updated_at"].endswith("Z")


def test_progress_works_on_a_session_made_before_progress_existed(cloud):
    assert "tab_progress" not in row(cloud)
    assert state.set_progress("user-a", "s1", "company", 20, "Planning your questions")
    assert percent_of(cloud, "company") == 20


def test_progress_never_touches_a_ready_or_failed_tab(cloud):
    state.write_tab("user-a", "s1", "technical", [card()])
    state.set_tab_status("user-a", "s1", "company", "failed")
    assert not state.set_progress("user-a", "s1", "technical", 85, "Checking your questions")
    assert not state.set_progress("user-a", "s1", "company", 85, "Checking your questions")
    assert progress_of(cloud, "technical") is None and progress_of(cloud, "company") is None
    assert row(cloud)["tab_status"] == {"technical": "ready", "company": "failed"}


def test_progress_stops_at_99_until_the_tab_is_ready(cloud):
    assert state.set_progress("user-a", "s1", "technical", 100, "Ready")
    assert percent_of(cloud, "technical") == 99


@pytest.mark.parametrize("percent, step", [(-1, "x"), (101, "x"), (True, "x"), (20.5, "x"), (20, ""), (20, None)])
def test_progress_rejects_bad_values(cloud, percent, step):
    with pytest.raises(ValueError):
        state.set_progress("user-a", "s1", "technical", percent, step)


def test_progress_is_scoped_to_the_users_own_row(cloud):
    state.set_progress("user-a", "s1", "technical", 20, "Planning your questions")
    assert progress_of(cloud, "technical", user="user-b") is None
    with pytest.raises(ValueError):
        state.set_progress("", "s1", "technical", 20, "Planning your questions")
    with pytest.raises(Exception):
        state.set_progress("user-c", "s1", "technical", 20, "Planning your questions")  # no row, no write
    assert not cloud["sessions"].get_item(Key={"user_id": "user-c", "session_id": "s1"}).get("Item")


def test_begin_tab_starts_progress_at_zero_and_a_retry_restarts_it(cloud):
    state.begin_tab("user-a", "s1", "technical")
    assert progress_of(cloud, "technical")["percent"] == 0
    state.set_progress("user-a", "s1", "technical", 45, "Writing your questions")
    state.fail_tab("user-a", "s1", "technical")
    state.begin_tab("user-a", "s1", "technical")
    assert (progress_of(cloud, "technical")["percent"], progress_of(cloud, "technical")["step"]) == (0, state.START_STEP)


# handlers.report_progress


def test_report_progress_writes_only_planned_tabs_and_sends_tab_progress(cloud):
    cloud["connections"].put_item(Item={"connection_id": "a1", "user_id": "user-a"})
    cloud["connections"].put_item(Item={"connection_id": "b1", "user_id": "user-b"})
    plan = {"technical": True, "behavioral": True, "experience": False, "company": True, "profile": False}
    out = handlers.report_progress(
        {"user_id": "user-a", "session_id": "s1", "stage": "profiled", "tabs": list(TABS), "plan": plan}
    )
    assert sorted(out["written"]) == ["behavioral", "company", "technical"]
    assert percent_of(cloud, "experience") is None
    assert progress_of(cloud, "behavioral")["step"] == "Waiting for the company brief"
    sent = [m for c, m in cloud["ws"].sent]
    assert all(c == "a1" for c, _ in cloud["ws"].sent)
    assert {m["tab"] for m in sent} == {"technical", "behavioral", "company"}
    for m in sent:
        # Only these keys: no card content, no feedback, in either mode.
        assert set(m) == {"type", "session_id", "tab", "percent", "step"}
        assert m["type"] == "tab_progress" and m["session_id"] == "s1" and m["percent"] == 20


def test_briefed_is_skipped_when_company_left_no_brief(definition, seeded):
    runner = machine(definition, Specialists(fail={"company"}))
    runner.run(START)
    assert row(seeded)["tab_status"]["behavioral"] == "ready"
    assert percents_written(runner, "behavioral") == [20, 30, 45, 85]  # the state ran
    events = [m for c, m in seeded["ws"].sent if c == "user-a-c1" and m["type"] == "tab_progress"]
    assert "Company brief ready" not in [m["step"] for m in events if m["tab"] == "behavioral"]


def test_report_progress_never_raises(cloud):
    out = handlers.report_progress({"user_id": "user-a", "session_id": "s1", "stage": "nope", "tab": "technical"})
    assert out["written"] == [] and out["error"]
    out = handlers.report_progress({"session_id": "s1", "stage": "assigned", "tab": "technical"})
    assert out["error"]


def test_stage_values_rise_and_stay_below_100():
    order = ["profiled", "briefed", "assigned", "generated"]
    values = [progress.stage_value(s, "behavioral")[0] for s in order]
    assert values == sorted(values) and values[0] > 0 and values[-1] < progress.READY_PERCENT


# The real state machine


def percents_written(runner, tab):
    """Percent of every progress write the run made for `tab`, in order."""
    out = []
    for prefix, event in runner.calls:
        if prefix == "ReportProgressFn" and (event.get("tab") == tab or tab in (event.get("tabs") or [])):
            if event.get("plan") is None or event["plan"].get(tab):
                out.append(progress.stage_value(event["stage"], tab, event.get("plan"))[0])
    return out


def test_machine_reports_progress_in_order_up_to_ready(definition, seeded):
    runner = machine(definition, Specialists())
    runner.run(START)
    item = row(seeded)
    assert item["tab_status"] == {t: "ready" for t in TABS}
    for tab in TABS:
        seen = percents_written(runner, tab)
        assert seen == sorted(seen) and len(set(seen)) == len(seen), (tab, seen)
        assert seen[0] == 20 and seen[-1] == 85
    assert percents_written(runner, "behavioral") == [20, 30, 45, 85]
    # Ready tabs keep their last progress value, and the client sees 100 through tab_progress.
    events = [m for c, m in seeded["ws"].sent if c == "user-a-c1" and m["type"] == "tab_progress"]
    for tab in TABS:
        mine = [m["percent"] for m in events if m["tab"] == tab]
        assert mine == sorted(mine) and mine[0] == 0 and mine[-1] == 100, (tab, mine)
    assert not [m for c, m in seeded["ws"].sent if c.startswith("user-b")]


def test_a_failed_branch_leaves_the_others_progressing(definition, seeded):
    runner = machine(definition, Specialists(fail={"technical"}))
    runner.run(START)
    status = row(seeded)["tab_status"]
    assert status["technical"] == "failed"
    assert percent_of(seeded, "technical") == 45  # stopped where it failed
    for tab in ("behavioral", "experience", "company"):
        assert status[tab] == "ready"
        assert percents_written(runner, tab)[-1] == 85
    events = [m for c, m in seeded["ws"].sent if c == "user-a-c1" and m["type"] == "tab_progress"]
    assert max(m["percent"] for m in events if m["tab"] == "technical") == 45
    assert [m["percent"] for m in events if m["tab"] == "experience"][-1] == 100


def test_a_broken_progress_step_does_not_stop_the_run(definition, seeded, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("dynamodb is down")

    monkeypatch.setattr(state, "set_progress", broken)
    machine(definition, Specialists()).run(START)
    assert row(seeded)["tab_status"] == {t: "ready" for t in TABS}


def test_rerun_on_a_ready_session_writes_no_progress(definition, seeded):
    machine(definition, Specialists()).run(START)
    before = row(seeded).get("tab_progress")
    machine(definition, Specialists()).run(START)
    assert row(seeded).get("tab_progress") == before


# Stalled retry


@pytest.fixture
def sfn(monkeypatch, seeded):
    from provisioning import aws

    fake = FakeSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", ARN)
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET index_version = :v, index_status = :r, last_active_at = :t",
        ExpressionAttributeValues={":v": 1, ":r": "ready", ":t": OLD},
    )
    return fake


def _set_progress_time(cloud, tab, stamp, percent=20):
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET tab_progress = :p",
        ExpressionAttributeValues={":p": {tab: {"percent": percent, "step": "Planning your questions", "updated_at": stamp}}},
    )


def test_a_tab_with_no_run_and_no_status_is_stalled_and_can_be_retried(sfn, seeded):
    out = handlers.retry_tab_route(retry_event(tab="technical"), None)
    assert out["statusCode"] == 202
    assert json.loads(out["body"]) == {"session_id": "s1", "tabs": ["technical"], "status": "provisioning"}
    assert sfn.described == [FIRST_RUN]  # only the session's own execution name
    assert json.loads(sfn.started[0]["input"])["tabs"] == ["technical"]


def test_a_provisioning_tab_whose_run_ended_is_stalled(sfn, seeded):
    state.set_tab_status("user-a", "s1", "experience", "provisioning")
    _set_progress_time(seeded, "experience", OLD)
    sfn.executions[FIRST_RUN] = "FAILED"
    assert handlers.retry_tab_route(retry_event(tab="experience"), None)["statusCode"] == 202


def test_a_running_execution_is_not_stalled(sfn, seeded):
    state.set_tab_status("user-a", "s1", "technical", "provisioning")
    sfn.executions[FIRST_RUN] = "RUNNING"
    out = handlers.retry_tab_route(retry_event(), None)
    assert out["statusCode"] == 409
    assert json.loads(out["body"]) == {"error": "only a failed or stalled tab can be retried"}
    assert sfn.started == []


def test_recent_progress_is_not_stalled(sfn, seeded):
    state.set_tab_status("user-a", "s1", "technical", "provisioning")
    _set_progress_time(seeded, "technical", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    assert handlers.retry_tab_route(retry_event(), None)["statusCode"] == 409
    assert sfn.described == [] and sfn.started == []


def test_a_jd_still_indexing_is_not_stalled(sfn, seeded):
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET index_status = :i", ExpressionAttributeValues={":i": "indexing"}
    )
    assert handlers.retry_tab_route(retry_event(), None)["statusCode"] == 409


@pytest.mark.parametrize("status", ["ready", "in_progress", "complete"])
def test_ready_or_used_tabs_are_never_stalled(sfn, seeded, status):
    state.set_tab_status("user-a", "s1", "technical", status)
    assert handlers.retry_tab_route(retry_event(), None)["statusCode"] == 409
    assert sfn.started == []


def test_unknown_tab_and_another_users_stalled_session_are_404(sfn, seeded):
    assert handlers.retry_tab_route(retry_event(tab="salary"), None)["statusCode"] == 404
    assert handlers.retry_tab_route(retry_event(user="user-c"), None)["statusCode"] == 404
    assert sfn.started == [] and sfn.described == []


def test_retrying_a_stalled_company_also_takes_a_stalled_behavioral(sfn, seeded):
    out = retry.retry_tab("user-a", "s1", "company")
    assert out["tabs"] == ["company", "behavioral"]


def test_a_stalled_retry_builds_the_tab_once(definition, sfn, seeded):
    handlers.retry_tab_route(retry_event(), None)
    machine(definition, Specialists()).run(json.loads(sfn.started[0]["input"]))
    first = [c["card_id"] for c in row(seeded)["flashcards"] if c["tab"] == "technical"]
    assert row(seeded)["tab_status"]["technical"] == "ready"
    with pytest.raises(ProvisionError) as caught:
        retry.retry_tab("user-a", "s1", "technical")
    assert caught.value.status == 409
    machine(definition, Specialists()).run(json.loads(sfn.started[0]["input"]))  # a duplicate run adds nothing
    assert [c["card_id"] for c in row(seeded)["flashcards"] if c["tab"] == "technical"] == first
