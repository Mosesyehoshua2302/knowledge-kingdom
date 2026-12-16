"""Spec 10: a focus or count change on a built tab rebuilds only that tab and keeps the answered cards."""
import copy
import json

import pytest

from agents.shared import state
from provisioning import aws, handlers, retry
from provisioning.common import ProvisionError

from .test_batching import BatchSpecialists, pick
from .test_state_machine import START, definition, machine, row, seeded  # noqa: F401

ARN = "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession"


class Duplicate(Exception):
    def __init__(self):
        super().__init__("ExecutionAlreadyExists")
        self.response = {"Error": {"Code": "ExecutionAlreadyExists"}}


class RebuildSfn:
    """Records started executions. A name used twice, or a name in `broken`, raises like Step Functions."""

    def __init__(self):
        self.started = []
        self.fail_with = None

    def start_execution(self, stateMachineArn, name, input):
        if self.fail_with:
            raise self.fail_with
        if any(s["name"] == name for s in self.started):
            raise Duplicate()
        self.started.append({"arn": stateMachineArn, "name": name, "input": json.loads(input)})
        return {"executionArn": f"arn:aws:states:::execution:{name}"}


@pytest.fixture
def sfn(monkeypatch):
    fake = RebuildSfn()
    monkeypatch.setattr(aws, "stepfunctions", lambda: fake)
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", ARN)
    monkeypatch.setattr(handlers.time, "time", lambda: 1700000000)
    return fake


@pytest.fixture
def built(definition, seeded, sfn):  # noqa: F811
    """A session with every tab built at 10 cards, picked as 10 each. Technical also has reserve cards."""
    machine(definition, BatchSpecialists(), on_wait=pick(10)).run(START)
    assert row(seeded)["focus"]["technical"]["count"] == 10
    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET index_version = :v",
        ExpressionAttributeValues={":v": 1},
    )
    return seeded


def ev(body, user="user-a", sid="s1"):
    return {
        "pathParameters": {"id": sid},
        "body": json.dumps(body),
        "requestContext": {"authorizer": {"claims": {"sub": user}}},
    }


def patch(body, user="user-a"):
    return handlers.patch_session(ev(body, user), None)


def count(n, tab="technical"):
    return {"focus": {tab: {"topic_ids": [], "count": n}}}


def answer(cloud, card_id, status="cleared", hint=False, applied=True):
    """Mark one card as answered: its status, and an applied attempt for it."""
    item = row(cloud)
    cards = item["flashcards"]
    for i, c in enumerate(cards):
        if c["card_id"] == card_id:
            cloud["sessions"].update_item(
                Key={"user_id": "user-a", "session_id": "s1"},
                UpdateExpression=f"SET flashcards[{i}].#s = :s, flashcards[{i}].hint_used = :h",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":s": status, ":h": hint},
            )
    if applied:
        cloud["sessions"].update_item(
            Key={"user_id": "user-a", "session_id": "s1"},
            UpdateExpression="SET attempts = if_not_exists(attempts, :e)",
            ExpressionAttributeValues={":e": {}},
        )
        cloud["sessions"].update_item(
            Key={"user_id": "user-a", "session_id": "s1"},
            UpdateExpression="SET attempts.#a = :v",
            ExpressionAttributeNames={"#a": f"att-{card_id}"},
            ExpressionAttributeValues={":v": {"card_id": card_id, "status": "applied", "applied_at": "2026-01-01T00:00:00Z"}},
        )


def ids(cloud, tab):
    return [c["card_id"] for c in row(cloud)["flashcards"] if c["tab"] == tab]


class Watching(BatchSpecialists):
    """Remembers the brief every specialist call got."""

    def __init__(self):
        super().__init__()
        self.briefs = []

    def invoke_agent(self, event):
        if event["agent"] not in ("router", "profiler"):
            self.briefs.append((event["payload"]["tab"], event["payload"]["brief"]))
        return super().invoke_agent(event)


def run_started(definition, cloud, sfn, specialists, index=-1):  # noqa: F811
    """Run the execution the PATCH started, as Step Functions would."""
    return machine(definition, specialists, on_wait=pick(10)).run(sfn.started[index]["input"])


def test_a_changed_count_rebuilds_only_that_tab_and_keeps_answered_cards(definition, built, sfn):  # noqa: F811
    answer(built, "tech-0001")
    answer(built, "tech-0005", status="failed")
    answer(built, "tech-0007", status="not_started", hint=True, applied=False)
    row_before = row(built)
    others = {t: ids(built, t) for t in ("behavioral", "experience", "company")}
    got = patch(count(14))
    assert got["statusCode"] == 200, got["body"]
    assert json.loads(got["body"])["rebuilding"] == ["technical"]
    assert [s["name"] for s in sfn.started] == ["s1-focus-technical-1700000000"]
    started = sfn.started[0]
    assert started["arn"] == ARN
    assert started["input"] == {"user_id": "user-a", "session_id": "s1", "index_version": 1, "tabs": ["technical"], "rebuild": True}
    # Nothing is touched until the execution runs its first step.
    assert row(built)["flashcards"] == row_before["flashcards"]
    specialists = Watching()
    run_started(definition, built, sfn, specialists)
    item = row(built)
    assert item["tab_status"] == {t: "ready" for t in ("technical", "behavioral", "experience", "company")}
    mine = ids(built, "technical")
    # Three answered cards stay, 11 new ones continue after the highest id (7), and nothing repeats.
    assert mine[:3] == ["tech-0001", "tech-0005", "tech-0007"]
    assert mine[3:] == [f"tech-{n:04d}" for n in range(8, 19)]
    assert len(set(mine)) == len(mine) == 14
    assert {t: ids(built, t) for t in others} == others
    kept = {c["card_id"]: c for c in item["flashcards"]}
    assert kept["tech-0001"]["status"] == "cleared" and kept["tech-0005"]["status"] == "failed"
    assert kept["tech-0007"]["hint_used"] is True
    assert "att-tech-0001" in item["attempts"] and "att-tech-0005" in item["attempts"]
    assert [t for t, _ in specialists.briefs] == ["technical"]
    assert specialists.briefs[0][1]["card_count"] == 11
    assert specialists.briefs[0][1]["card_id_start"] == 7


def test_the_brief_carries_the_topics_covered_by_answered_cards(definition, built, sfn):  # noqa: F811
    answer(built, "tech-0001")
    built["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET topic_coverage = :c",
        ExpressionAttributeValues={":c": {"idempotency": {"status": "covered", "agent": "technical"}}},
    )
    patch(count(12))
    specialists = Watching()
    run_started(definition, built, sfn, specialists)
    assert specialists.briefs[0][1]["covered_topics"] == ["idempotency"]
    assert specialists.briefs[0][1]["card_count"] == 11


def test_technical_reserve_cards_are_cleared_and_made_again(definition, built, sfn):  # noqa: F811
    assert [c["card_id"] for c in state.read_backup_cards("user-a", "s1", "technical")] == ["tech-b01", "tech-b02"]
    patch(count(12))
    state.begin_rebuild("user-a", "s1", "technical")
    assert state.read_backup_cards("user-a", "s1", "technical") == []
    assert row(built)["tab_status"]["technical"] == "provisioning"
    assert row(built)["tab_progress"]["technical"]["percent"] == 0


def test_a_tab_built_twice_with_the_same_execution_input_is_the_same_build(built):
    assert state.begin_rebuild("user-a", "s1", "experience") is True
    assert state.begin_rebuild("user-a", "s1", "experience") is True  # a retried plan step
    assert ids(built, "experience") == []


def test_validation_after_a_rebuild_only_marks_untouched_cards(definition, built, sfn):  # noqa: F811
    answer(built, "tech-0002")
    patch(count(12))
    run_started(definition, built, sfn, BatchSpecialists())
    handlers.apply_validation({"user_id": "user-a", "session_id": "s1", "unverified": True}, None)
    by_id = {c["card_id"]: c for c in row(built)["flashcards"] if c["tab"] == "technical"}
    assert "validation" not in by_id["tech-0002"]
    assert all(c["validation"] == "unverified" for cid, c in by_id.items() if cid != "tech-0002")


def test_answered_cards_at_or_above_the_count_start_nothing(built, sfn):
    for n in range(1, 7):
        answer(built, f"tech-{n:04d}")
    got = patch(count(6))
    assert got["statusCode"] == 200
    assert json.loads(got["body"])["rebuilding"] == []
    assert sfn.started == []
    assert row(built)["focus"]["technical"]["count"] == 6
    assert row(built)["tab_status"]["technical"] == "ready"
    assert len(ids(built, "technical")) == 10


def test_an_unchanged_pick_starts_nothing(built, sfn):
    got = patch(count(10))
    assert got["statusCode"] == 200 and json.loads(got["body"])["rebuilding"] == []
    assert sfn.started == []


def test_a_missing_saved_pick_counts_as_the_defaults(built, sfn):
    built["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="REMOVE focus, focus_chosen_at"
    )
    assert json.loads(patch(count(10))["body"])["rebuilding"] == []
    assert json.loads(patch(count(11, "behavioral"))["body"])["rebuilding"] == ["behavioral"]


def test_a_submitted_tab_is_409_and_nothing_changes(built, sfn):
    state.set_tab_status("user-a", "s1", "technical", "submitted")
    before = row(built)
    built["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="REMOVE focus, focus_chosen_at"
    )
    before = row(built)
    got = patch({**count(14), "mode": "grill"})
    assert got["statusCode"] == 409
    assert row(built) == before and "focus" not in row(built)
    assert sfn.started == []


def test_a_tab_that_is_still_building_is_409(built, sfn):
    state.set_tab_status("user-a", "s1", "experience", "provisioning")
    before = row(built)
    got = patch(count(14, "experience"))
    assert got["statusCode"] == 409
    assert row(built) == before and sfn.started == []


def test_a_failed_tab_saves_the_pick_and_the_retry_keeps_it(definition, built, sfn):  # noqa: F811
    state.set_tab_status("user-a", "s1", "technical", "failed")
    got = patch(count(16))
    assert got["statusCode"] == 200 and json.loads(got["body"])["rebuilding"] == []
    assert sfn.started == []
    assert row(built)["focus"]["technical"]["count"] == 16
    # The retry route starts a plain run (no rebuild flag). It does not wait: the pick is on the row.
    retry.retry_tab("user-a", "s1", "technical")
    started = sfn.started[0]["input"]
    assert started["tabs"] == ["technical"] and "rebuild" not in started
    specialists = Watching()
    machine(definition, specialists, on_wait=lambda token, payload: pytest.fail("the retry must not wait")).run(started)
    assert specialists.briefs[0][1]["card_count"] == 6 + 10 or specialists.briefs[0][1]["card_count"] == 16
    assert row(built)["tab_status"]["technical"] == "ready"


def test_two_changes_in_the_same_second_are_409_not_500(built, sfn):
    assert patch(count(14))["statusCode"] == 200
    got = patch(count(16))
    assert got["statusCode"] == 409, got["body"]
    assert len(sfn.started) == 1


def test_a_start_that_fails_puts_the_old_pick_back(built, sfn):
    sfn.fail_with = RuntimeError("states unavailable")
    got = patch(count(14))
    assert got["statusCode"] == 500
    assert row(built)["focus"]["technical"]["count"] == 10
    sfn.fail_with = None
    assert json.loads(patch(count(14))["body"])["rebuilding"] == ["technical"]


def test_another_users_session_is_404(built, sfn):
    before = row(built)
    got = handlers.patch_session(ev(count(14), "user-b", "only-user-a-has-this"), None)
    assert got["statusCode"] == 404
    assert row(built) == before and sfn.started == []


def test_several_tabs_changed_at_once_start_one_run_each(built, sfn):
    body = {"focus": {"technical": {"topic_ids": [], "count": 12}, "experience": {"topic_ids": [], "count": 6}}}
    got = patch(body)
    assert sorted(json.loads(got["body"])["rebuilding"]) == ["experience", "technical"]
    assert sorted(s["name"] for s in sfn.started) == ["s1-focus-experience-1700000000", "s1-focus-technical-1700000000"]
    assert all(s["input"]["tabs"] in (["technical"], ["experience"]) for s in sfn.started)


def test_rebuild_input_without_the_flag_leaves_a_ready_tab_alone(built):
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {"tabs": ["technical"]}})
    assert not any(plan.values())
    assert len(ids(built, "technical")) == 10


def test_plan_tabs_with_rebuild_rebuilds_only_the_requested_tab(built):
    cards_before = copy.deepcopy(row(built)["flashcards"])
    plan = handlers.plan_tabs({"user_id": "user-a", "session_id": "s1", "input": {"tabs": ["experience"], "rebuild": True}})
    assert [t for t in state.TABS if plan[t]] == ["experience"]
    assert plan["profile"] is False
    assert [c for c in row(built)["flashcards"] if c["tab"] != "experience"] == [c for c in cards_before if c["tab"] != "experience"]
