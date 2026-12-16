"""The focus wait: Company builds while Technical, Behavioral and Experience wait for the user's pick (spec 10)."""
import copy
import json

import pytest

from agents.shared import state
from asl_runner import TaskError
from provisioning import aws, handlers, retry
from provisioning.common import ProvisionError

from .test_rerun_and_retry import FakeSfn
from .test_state_machine import (  # noqa: F401
    START,
    TABS,
    Specialists,
    definition,
    machine,
    row,
    seeded,
    sent_to,
)

FOCUS_TABS = ("technical", "behavioral", "experience")
GAP = {
    "matched_skills": [],
    "critical_gaps": [
        {"skill": "Terraform", "importance": "required", "source": "jd:s1:requirements:1"},
        {"skill": "Kafka", "importance": "preferred", "source": "jd:s1:requirements:2"},
    ],
    "verification_points": [{"claim": "Cut latency", "probe_focus": "how", "source": "resume:v1:experience:0"}],
    "competencies": [{"name": "Ownership", "source": "jd:s1:requirements:2"}],
    "company": "Acme",
    "fit_score": 50,
    "fit_rationale": "ok",
}


class TokenError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class TaskSfn:
    """Stands in for Step Functions on the PATCH side. `fail` makes SendTaskSuccess raise that error code."""

    def __init__(self, fail=None):
        self.fail = fail
        self.sent = []
        self.started = []

    def send_task_success(self, taskToken, output):
        if self.fail:
            raise TokenError(self.fail)
        self.sent.append((taskToken, output))

    def start_execution(self, stateMachineArn, name, input):
        self.started.append({"name": name, "input": json.loads(input)})
        return {"executionArn": f"arn:aws:states:::execution:{name}"}


@pytest.fixture
def sfn(monkeypatch):
    fake = TaskSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    return fake


@pytest.fixture
def planned(seeded):
    """user-a's session with a real gap analysis and index version, so BuildTopics writes topics."""
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET gap_analysis = :g, index_version = :v",
        ExpressionAttributeValues={":g": GAP, ":v": 1},
    )
    return seeded


def ev(user="user-a", sid="s1", body=None):
    return {
        "pathParameters": {"id": sid},
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {"authorizer": {"claims": {"sub": user}}},
    }


def patch(body, user="user-a", sid="s1"):
    return handlers.patch_session(ev(user, sid, body), None)


def get(user="user-a", sid="s1"):
    return handlers.get_focus(ev(user, sid), None)


def ids_of(cloud, tab, user="user-a"):
    return [t["topic_id"] for t in row(cloud, user)["focus_topics"][tab]]


def waiting_row(cloud, token="tok-1", user="user-a"):
    """A session that is waiting for the pick: topics built, three tabs awaiting_focus, token stored."""
    handlers.build_topics({"user_id": user, "session_id": "s1"}, None)
    for tab in FOCUS_TABS:
        state.set_tab_status(user, "s1", tab, "awaiting_focus")
    if token:
        state.store_focus_token(user, "s1", token)


# The machine


def test_company_builds_while_the_three_tabs_wait_then_the_pick_builds_them(definition, planned, sfn):
    seen = {}
    specialists = Specialists()

    def user_picks(token, payload):
        item = row(planned)
        seen["status"] = dict(item["tab_status"])
        seen["token"] = item.get("focus_task_token")
        seen["asked"] = [t for a, t in specialists.called if a not in ("router", "profiler")]
        first = ids_of(planned, "technical")[0]
        got = patch({"focus": {"technical": {"topic_ids": [first], "count": 12}}})
        assert got["statusCode"] == 200, got["body"]
        seen["delivered"] = list(sfn.sent)
        return {}

    runner = machine(definition, specialists, on_wait=user_picks)
    runner.run(START)
    # Company was ready and the other three were held, with the token stored, when the user picked.
    assert seen["status"]["company"] == "ready"
    assert {seen["status"][t] for t in FOCUS_TABS} == {"awaiting_focus"}
    assert seen["asked"] == ["company"]
    assert seen["token"] == runner.tokens[0]
    assert seen["delivered"] == [(runner.tokens[0], "{}")]
    # The release built all three, in the order the plan gives, and the pick stayed on the row.
    item = row(planned)
    assert item["tab_status"] == {tab: "ready" for tab in TABS}
    assert item["focus"]["technical"]["count"] == 12
    assert item["focus"]["behavioral"] == {"topic_ids": [], "count": 10}
    assert item["focus_chosen_at"] and "focus_task_token" not in item
    order = [t for a, t in specialists.called if a not in ("router", "profiler")]
    assert order[0] == "company" and sorted(order[1:]) == sorted(FOCUS_TABS)
    # The user heard focus_ready once per socket, and no message carries the token.
    mine = sent_to(planned, "user-a")
    assert [m for m in mine if m["type"] == "focus_ready"] == 2 * [{"type": "focus_ready", "session_id": "s1"}]
    assert "tok" not in json.dumps(mine) and runner.tokens[0] not in json.dumps(mine)


def test_use_defaults_releases_the_build_too(definition, planned, sfn):
    def user_skips(token, payload):
        assert patch({"use_defaults": True})["statusCode"] == 200
        return {}

    machine(definition, Specialists(), on_wait=user_skips).run(START)
    item = row(planned)
    assert item["tab_status"] == {tab: "ready" for tab in TABS}
    assert item["focus"] == copy.deepcopy(state.DEFAULT_FOCUS)
    assert len(sfn.sent) == 1


def test_a_saved_pick_means_no_wait_on_a_later_run(definition, planned):
    machine(definition, Specialists(fail={"technical"})).run(START)
    assert row(planned)["tab_status"]["technical"] == "failed"
    saved = row(planned)["focus"]

    def never(token, payload):
        raise AssertionError("the build must not wait for a pick that was already made")

    runner = machine(definition, Specialists(), on_wait=never)
    runner.run(START)
    assert runner.tokens == []
    assert row(planned)["tab_status"]["technical"] == "ready"
    assert row(planned)["focus"] == saved


def test_a_retry_of_company_alone_does_not_wait(definition, planned):
    state.set_tab_status("user-a", "s1", "company", "failed")

    def never(token, payload):
        raise AssertionError("no focus tab is being built")

    runner = machine(definition, Specialists(), on_wait=never)
    runner.run({**START, "tabs": ["company"]})
    assert runner.tokens == []
    assert row(planned)["tab_status"]["company"] == "ready"


def test_the_wait_expiring_ends_cleanly_and_a_retry_waits_again(definition, planned, monkeypatch):
    def nobody_came(token, payload):
        raise TaskError("States.Timeout")

    runner = machine(definition, Specialists(), on_wait=nobody_came)
    runner.run(START)  # does not raise: the run ends
    item = row(planned)
    assert item["tab_status"] == {"company": "ready", **{t: "failed" for t in FOCUS_TABS}}
    assert "focus_task_token" not in item and "focus_chosen_at" not in item
    failed = [m["tab"] for m in sent_to(planned, "user-a") if m["type"] == "tab_failed"]
    assert sorted(failed) == sorted(2 * list(FOCUS_TABS))
    assert [c for c in item["flashcards"] if c["tab"] in FOCUS_TABS] == []
    # The existing retry route accepts a failed tab and starts a single-tab run that waits again.
    fake = FakeSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession")
    out = retry.retry_tab("user-a", "s1", "technical")
    assert out["tabs"] == ["technical"]
    second = machine(definition, Specialists())
    second.run({**START, "tabs": ["technical"]})
    assert len(second.tokens) == 1
    after = row(planned)["tab_status"]
    assert after["technical"] == "ready" and after["behavioral"] == "failed" and after["experience"] == "failed"


def test_a_failing_token_store_fails_the_waiting_tabs_instead_of_hanging(definition, planned, monkeypatch):
    def broken(event, context=None):
        raise RuntimeError("cannot write")

    def never(token, payload):
        raise AssertionError("never reached")

    monkeypatch.setattr(handlers, "store_focus_token", broken)
    machine(definition, Specialists(), on_wait=never).run(START)
    assert {row(planned)["tab_status"][t] for t in FOCUS_TABS} == {"failed"}
    assert row(planned)["tab_status"]["company"] == "ready"


def test_release_drops_a_tab_that_failed_while_waiting(planned):
    waiting_row(planned)
    state.set_tab_status("user-a", "s1", "experience", "failed")
    plan = {t: True for t in TABS}
    out = handlers.release_focus({"user_id": "user-a", "session_id": "s1", "plan": plan}, None)
    assert out == {**plan, "experience": False}
    status = row(planned)["tab_status"]
    assert status["technical"] == "provisioning" and status["experience"] == "failed"
    assert "focus_task_token" not in row(planned)


def test_release_keeps_the_percent_and_renews_updated_at(planned):
    waiting_row(planned)
    planned["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET tab_progress = :p",
        ExpressionAttributeValues={":p": {"technical": {"percent": 20, "step": "Planning your questions", "updated_at": "2020-01-01T00:00:00Z"}}},
    )
    handlers.release_focus({"user_id": "user-a", "session_id": "s1", "plan": {t: True for t in TABS}}, None)
    progress = row(planned)["tab_progress"]["technical"]
    assert progress["percent"] == 20 and progress["updated_at"] > "2020-01-01T00:00:00Z"
    assert row(planned)["tab_progress"]["behavioral"]["percent"] == 0


def test_a_session_that_is_being_deleted_releases_nothing(planned):
    waiting_row(planned)
    state.mark_deleting("user-a", "s1")
    plan = {t: True for t in TABS}
    out = handlers.release_focus({"user_id": "user-a", "session_id": "s1", "plan": plan}, None)
    assert [t for t in FOCUS_TABS if out[t]] == []


def test_awaiting_focus_is_not_stalled_and_not_retryable(planned, monkeypatch):
    waiting_row(planned)
    planned["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET index_status = :r, index_version = :v, last_active_at = :old",
        ExpressionAttributeValues={":r": "ready", ":v": 1, ":old": "2020-01-01T00:00:00Z"},
    )
    fake = FakeSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession")
    session = state.read_session("user-a", "s1")
    assert not retry.is_stalled(session, "technical", session["tab_status"])
    with pytest.raises(ProvisionError) as caught:
        retry.retry_tab("user-a", "s1", "technical")
    assert caught.value.status == 409 and fake.started == []


# PATCH with focus


def good(planned, count=10, tab="technical"):
    return {"focus": {tab: {"topic_ids": ids_of(planned, tab)[:1], "count": count}}}


def test_patch_saves_the_pick_before_it_releases_the_token(planned, sfn):
    waiting_row(planned)
    seen = {}
    real = sfn.send_task_success

    def check(taskToken, output):
        seen["focus_on_row"] = row(planned).get("focus")
        return real(taskToken, output)

    sfn.send_task_success = check
    got = patch(good(planned, 7))
    assert got["statusCode"] == 200 and json.loads(got["body"]) == {"session_id": "s1"}
    assert seen["focus_on_row"]["technical"]["count"] == 7
    # The token carries nothing about the pick: the output is empty.
    assert sfn.sent == [("tok-1", "{}")]


def test_a_second_patch_after_the_token_was_used_is_a_quiet_200(planned, sfn):
    waiting_row(planned)
    assert patch(good(planned, 6))["statusCode"] == 200
    for code in ("TaskDoesNotExist", "InvalidToken", "TaskTimedOut"):
        state.store_focus_token("user-a", "s1", "tok-1")
        sfn.fail = code
        got = patch(good(planned, 8))
        assert got["statusCode"] == 200, code
        assert "focus_task_token" not in row(planned), code  # the stale token is cleared
        assert row(planned)["focus"]["technical"]["count"] == 8


def test_another_error_from_step_functions_is_not_hidden(planned, sfn):
    waiting_row(planned)
    sfn.fail = "ThrottlingException"
    assert patch(good(planned))["statusCode"] == 500
    assert row(planned)["focus_task_token"] == "tok-1"  # a real failure keeps the token for the next try


def test_a_stale_clear_never_removes_a_newer_token(planned):
    waiting_row(planned, token="new")
    assert state.clear_focus_token("user-a", "s1", "old") is False
    assert row(planned)["focus_task_token"] == "new"
    assert state.clear_focus_token("user-a", "s1", "new") is True


def test_patch_is_409_while_the_token_is_not_stored_and_writes_nothing(planned, sfn):
    waiting_row(planned, token=None)
    before = row(planned)
    for body in (good(planned), {"use_defaults": True}, {"use_defaults": True, "title": "x"}):
        got = patch(body)
        assert got["statusCode"] == 409 and "loading" in json.loads(got["body"])["error"]
    assert row(planned) == before and sfn.sent == []


def test_patch_after_the_build_saves_and_rebuilds_that_tab(planned, sfn, monkeypatch):
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession")
    handlers.build_topics({"user_id": "user-a", "session_id": "s1"}, None)
    for tab in TABS:
        state.set_tab_status("user-a", "s1", tab, "ready")
    got = patch(good(planned, 15))
    assert got["statusCode"] == 200 and json.loads(got["body"])["rebuilding"] == ["technical"]
    assert row(planned)["focus"]["technical"]["count"] == 15 and sfn.sent == []
    assert [s["input"]["tabs"] for s in sfn.started] == [["technical"]]


def test_patch_keeps_mode_and_title_working_with_a_focus(planned, sfn):
    waiting_row(planned)
    got = patch({**good(planned), "mode": "grill", "title": "Acme loop"})
    assert got["statusCode"] == 200 and json.loads(got["body"]) == {"session_id": "s1", "mode": "grill", "title": "Acme loop"}
    item = row(planned)
    assert item["mode"] == "grill" and item["title"] == "Acme loop" and len(sfn.sent) == 1


def test_a_focus_for_one_tab_leaves_the_others_on_their_saved_pick_or_defaults(planned, sfn):
    waiting_row(planned)
    state.set_focus("user-a", "s1", {**copy.deepcopy(state.DEFAULT_FOCUS), "behavioral": {"topic_ids": ids_of(planned, "behavioral"), "count": 5}})
    patch(good(planned, 9))
    focus = row(planned)["focus"]
    assert focus["technical"]["count"] == 9
    assert focus["behavioral"]["count"] == 5 and focus["experience"] == {"topic_ids": [], "count": 10}


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda g, ids: {"focus": {"company": {"topic_ids": [], "count": 10}}}, id="company"),
        pytest.param(lambda g, ids: {"focus": {"salary": {"topic_ids": [], "count": 10}}}, id="unknown-tab"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": ["nope"], "count": 10}}}, id="unknown-topic"),
        pytest.param(lambda g, ids: {"focus": {"behavioral": {"topic_ids": ids["technical"], "count": 10}}}, id="topic-of-another-tab"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": ids["technical"] * 2, "count": 10}}}, id="duplicate-id"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [], "count": 3}}}, id="count-3"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [], "count": 25}}}, id="count-25"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [], "count": "10"}}}, id="count-string"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [], "count": True}}}, id="count-bool"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [], "count": 4.5}}}, id="count-float"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": []}}}, id="no-count"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"count": 10}}}, id="no-ids"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": "abc", "count": 10}}}, id="ids-not-a-list"),
        pytest.param(lambda g, ids: {"focus": {"technical": {"topic_ids": [1], "count": 10}}}, id="id-not-a-string"),
        pytest.param(lambda g, ids: {"focus": {}}, id="empty-focus"),
        pytest.param(lambda g, ids: {"focus": [1]}, id="focus-not-an-object"),
        pytest.param(lambda g, ids: {"focus": {"technical": "all"}}, id="pick-not-an-object"),
        pytest.param(lambda g, ids: {"use_defaults": False}, id="defaults-false"),
        pytest.param(lambda g, ids: {"use_defaults": "yes"}, id="defaults-string"),
        pytest.param(lambda g, ids: {"use_defaults": True, "focus": g}, id="defaults-and-focus"),
        pytest.param(lambda g, ids: {}, id="empty-body"),
    ],
)
def test_patch_rejects_a_bad_pick_and_changes_nothing(planned, sfn, mutate):
    waiting_row(planned)
    before = row(planned)
    ids = {t: ids_of(planned, t) for t in FOCUS_TABS}
    body = mutate(good(planned)["focus"], ids)
    got = patch(body)
    assert got["statusCode"] == 400, got["body"]
    assert row(planned) == before and sfn.sent == []


def test_a_topic_id_from_another_session_is_rejected(planned, sfn):
    waiting_row(planned)
    planned["sessions"].put_item(Item={"user_id": "user-a", "session_id": "s2", "tab_status": {}, "mode": "learning"})
    planned["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s2"},
        UpdateExpression="SET focus_topics = :t",
        ExpressionAttributeValues={":t": {"technical": [{"topic_id": "only-in-s2", "label": "x", "kind": "gap", "critical": True, "sources": ["jd:s2:r:1"]}], "behavioral": [], "experience": []}},
    )
    got = patch({"focus": {"technical": {"topic_ids": ["only-in-s2"], "count": 10}}})
    assert got["statusCode"] == 400 and sfn.sent == []


def test_patch_forged_ids_in_the_body_are_ignored(planned, sfn):
    waiting_row(planned)
    waiting_row(planned, user="user-b")
    before_b = row(planned, "user-b")
    got = patch({**good(planned), "user_id": "user-b", "session_id": "s1", "focus_task_token": "evil"})
    assert got["statusCode"] == 200
    assert row(planned, "user-b") == before_b
    assert sfn.sent == [("tok-1", "{}")] and row(planned)["tab_status"]["technical"] == "awaiting_focus"


def test_another_users_session_is_404_and_untouched(planned, sfn):
    waiting_row(planned)
    before = row(planned)
    got = patch(good(planned), user="user-c")
    assert got["statusCode"] == 404 and sfn.sent == []
    assert row(planned) == before
    assert get(user="user-c")["statusCode"] == 404


def test_a_missing_sign_in_is_401(planned, sfn):
    bad = {"pathParameters": {"id": "s1"}, "body": json.dumps({"use_defaults": True}), "requestContext": {}}
    assert handlers.patch_session(bad, None)["statusCode"] == 401
    assert handlers.get_focus(bad, None)["statusCode"] == 401
    assert sfn.sent == []


# GET /sessions/{id}/focus


def test_get_focus_before_the_topics_exist_is_not_ready(planned):
    body = json.loads(get()["body"])
    assert body["status"] == "not_ready"
    assert body["topics"] == {t: [] for t in FOCUS_TABS}
    assert body["defaults"] == {"count": 10, "min": 4, "max": 24}


def test_get_focus_while_waiting_lists_topics_without_sources_or_token(planned):
    waiting_row(planned)
    raw = get()["body"]
    body = json.loads(raw)
    assert body["status"] == "awaiting_focus"
    assert [t["label"] for t in body["topics"]["technical"]] == ["Terraform", "Kafka"]
    assert body["topics"]["technical"][0]["critical"] is True
    for items in body["topics"].values():
        for item in items:
            assert set(item) == {"topic_id", "label", "kind", "critical"}
    assert body["selected"] == {t: [] for t in FOCUS_TABS} and body["counts"] == {t: 10 for t in FOCUS_TABS}
    assert "tok-1" not in raw and "focus_task_token" not in raw and "sources" not in raw and "jd:s1" not in raw


def test_get_focus_is_not_ready_for_the_picker_until_the_token_is_stored(planned):
    waiting_row(planned, token=None)
    assert json.loads(get()["body"])["status"] == "not_ready"


def test_get_focus_after_a_pick_is_chosen_with_the_selection_and_counts(planned, sfn):
    waiting_row(planned)
    first = ids_of(planned, "technical")[0]
    patch({"focus": {"technical": {"topic_ids": [first], "count": 14}}})
    body = json.loads(get()["body"])
    assert body["status"] == "chosen"
    assert body["selected"]["technical"] == [first] and body["counts"]["technical"] == 14
    assert body["counts"]["behavioral"] == 10


def test_responses_never_carry_the_token(planned, sfn):
    waiting_row(planned, token="secret-token-value")
    for out in (patch(good(planned)), get()):
        assert "secret-token-value" not in out["body"]
