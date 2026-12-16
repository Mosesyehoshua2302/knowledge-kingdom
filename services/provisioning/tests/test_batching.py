"""Spec 10: a tab with more than 12 cards is built in batches inside ProvisionSession.

Runs the real state machine definition against a batch-aware stub specialist and moto DynamoDB.
"""
import copy

import pytest

from agents.shared import state
from agents.stubs.specialists import PREFIX, _card
from provisioning import handlers, progress

from .test_state_machine import START, Specialists, definition, focus_handlers, machine, row, seeded  # noqa: F401

FOCUS_TABS = ("technical", "behavioral", "experience")


class BatchSpecialists(Specialists):
    """Writes exactly the batch it is asked for, with ids from the offset and a new question every time."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.batches = []  # (tab, batch) for every specialist call

    def invoke_agent(self, event):
        agent, payload = event["agent"], event["payload"]
        if agent in ("router", "profiler") or payload["tab"] == "company":
            return super().invoke_agent(event)
        tab, batch = payload["tab"], payload["batch"]
        self.called.append((agent, tab))
        self.batches.append((tab, copy.deepcopy(batch)))
        for earlier in batch["avoid_questions"]:
            assert earlier  # the earlier questions arrive as plain text
        cards = []
        for n in range(batch["offset"] + 1, batch["offset"] + batch["size"] + 1):
            card = _card(tab, n)
            card["prompt_content"] = f"Unique {tab} question number {n}?"
            cards.append(card)
        out = {"cards": cards}
        if tab == "technical" and batch["last"]:
            out["backup_cards"] = [{**_card("technical", 90 + n), "card_id": f"tech-b{n:02d}"} for n in (1, 2)]
        return out


def pick(count):
    def choose(token, payload):
        focus = {tab: {"topic_ids": [], "count": count} for tab in FOCUS_TABS}
        state.set_focus(payload["user_id"], payload["session_id"], focus)
        return {}

    return choose


def sockets(cloud, tab):
    """Progress events for one tab as user-a's first socket saw them."""
    return [m for conn, m in cloud["ws"].sent if conn == "user-a-c1" and m.get("tab") == tab and m["type"] == "tab_progress"]


@pytest.mark.parametrize(
    "count,sizes", [(4, [4]), (12, [12]), (13, [7, 6]), (20, [10, 10]), (24, [12, 12])]
)
def test_tabs_are_built_in_balanced_batches(definition, seeded, count, sizes):  # noqa: F811
    specialists = BatchSpecialists()
    runner = machine(definition, specialists, on_wait=pick(count))
    runner.run(START)
    item = row(seeded)
    assert item["tab_status"] == {tab: "ready" for tab in (*FOCUS_TABS, "company")}
    for tab in FOCUS_TABS:
        cards = [c for c in item["flashcards"] if c["tab"] == tab]
        prefix = PREFIX[tab]
        # Continuous ids from 0001 and no question twice.
        assert [c["card_id"] for c in cards] == [f"{prefix}-{n:04d}" for n in range(1, count + 1)]
        assert len({c["prompt_content"] for c in cards}) == count
        mine = [b for t, b in specialists.batches if t == tab]
        assert [b["size"] for b in mine] == sizes
        assert [b["offset"] for b in mine] == [sum(sizes[:i]) for i in range(len(sizes))]
        assert [b["last"] for b in mine] == [False] * (len(sizes) - 1) + [True]
        # Each batch is told every question written so far.
        for b in mine:
            assert len(b["avoid_questions"]) == b["offset"]
        writes = [e for fn, e in runner.calls if fn == "WriteTabFn" and e["tab"] == tab]
        assert len(writes) == 1 and len(writes[0]["result"]["cards"]) == count
    # Reserve cards are written once, from the last Technical batch only.
    assert [c["card_id"] for c in state.read_backup_cards("user-a", "s1", "technical")] == ["tech-b01", "tech-b02"]


@pytest.mark.parametrize("count", [4, 13, 20, 24])
def test_progress_only_goes_up_and_is_not_100_until_the_tab_is_ready(definition, seeded, count):  # noqa: F811
    machine(definition, BatchSpecialists(), on_wait=pick(count)).run(START)
    for tab in FOCUS_TABS:
        # Both of user-a's sockets get every event, so read one.
        events = sockets(seeded, tab)
        percents = [m["percent"] for m in events]
        assert percents == sorted(set(percents)), (tab, percents)
        assert percents[-1] == 100 and all(p < 100 for p in percents[:-1])
        assert events[-1]["step"] == progress.READY_STEP
        if count > 12:
            assert any(m["step"].startswith("Writing your questions (1 of 2)") for m in events)


def test_a_rerun_after_the_tabs_are_ready_adds_nothing(definition, seeded):  # noqa: F811
    specialists = BatchSpecialists()
    machine(definition, specialists, on_wait=pick(20)).run(START)
    before = copy.deepcopy(row(seeded)["flashcards"])
    calls = len(specialists.batches)
    machine(definition, specialists, on_wait=pick(20)).run(START)
    assert row(seeded)["flashcards"] == before
    assert len(specialists.batches) == calls


def test_a_failing_batch_fails_only_its_tab_and_writes_none_of_its_cards(definition, seeded):  # noqa: F811
    class SecondBatchFails(BatchSpecialists):
        def invoke_agent(self, event):
            payload = event["payload"]
            if event["agent"] == "technical" and payload.get("batch", {}).get("index") == 1:
                raise handlers.AgentError("model call failed")
            return super().invoke_agent(event)

    machine(definition, SecondBatchFails(), on_wait=pick(20)).run(START)
    item = row(seeded)
    assert item["tab_status"]["technical"] == "failed"
    assert item["tab_status"]["behavioral"] == "ready" and item["tab_status"]["experience"] == "ready"
    assert not [c for c in item["flashcards"] if c["tab"] == "technical"]


def test_a_card_count_of_nothing_keeps_the_old_single_call(definition, seeded):  # noqa: F811
    """A session from before spec 10 has no card_count in its brief: one call, no batch."""
    seen = []

    class Legacy(Specialists):
        def invoke_agent(self, event):
            if event["agent"] not in ("router", "profiler"):
                seen.append(event["payload"].get("batch", "missing"))
            return super().invoke_agent(event)

    seeded["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET focus_chosen_at = :t",
        ExpressionAttributeValues={":t": "2026-01-01T00:00:00+00:00"},
    )
    machine(definition, Legacy()).run(START)
    assert row(seeded)["tab_status"]["technical"] == "ready"
    assert [b for b in seen if b is not None and b != "missing"] == []


# The handlers on their own


@pytest.mark.parametrize(
    "count,sizes",
    [(1, [1]), (4, [4]), (12, [12]), (13, [7, 6]), (14, [7, 7]), (20, [10, 10]), (24, [12, 12])],
)
def test_batch_sizes(count, sizes):
    assert handlers.batch_sizes(count) == sizes and sum(sizes) == count and max(sizes) <= 12


def test_plan_batches_without_a_card_count_is_one_unbatched_pass():
    out = handlers.plan_batches({"brief": {"difficulty": "intermediate"}})
    assert out["batch"] is None and out["total"] == 1 and out["more"] is True and out["sizes"] == []


def test_plan_batches_rejects_a_bad_count():
    for bad in (0, 25, True, "10"):
        with pytest.raises(ValueError):
            handlers.plan_batches({"brief": {"card_count": bad}})
    with pytest.raises(ValueError):
        handlers.plan_batches({})


def cards(start, n, tab="technical"):
    return [{**_card(tab, i), "prompt_content": f"Question {i} about Kafka?"} for i in range(start, start + n)]


def test_accumulate_builds_the_next_batch_from_the_cards_so_far():
    brief = {"card_count": 13, "focus_topics": [{"label": "Kafka", "sources": []}, {"label": "Redis", "sources": []}]}
    st = handlers.plan_batches({"brief": brief})
    assert st["batch"]["size"] == 7 and st["batch"]["last"] is False
    st = handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": cards(1, 7)}})
    assert st["more"] is True and st["index"] == 1 and st["offset"] == 7
    assert st["batch"]["size"] == 6 and st["batch"]["last"] is True and st["batch"]["offset"] == 7
    assert len(st["batch"]["avoid_questions"]) == 7
    assert st["batch"]["covered_angles"] == ["Kafka"]  # Redis is not mentioned yet
    st = handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": cards(8, 6), "backup_cards": [{"card_id": "tech-b01"}]}})
    assert st["more"] is False and st["batch"] is None and len(st["cards"]) == 13
    assert st["backups"] == [{"card_id": "tech-b01"}]


def test_accumulate_rejects_empty_or_repeated_ids():
    brief = {"card_count": 13}
    st = handlers.plan_batches({"brief": brief})
    with pytest.raises(ValueError):
        handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": []}})
    st = handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": cards(1, 7)}})
    with pytest.raises(ValueError):
        handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": cards(7, 6)}})


def test_the_questions_sent_along_are_capped():
    brief = {"card_count": 24}
    st = handlers.plan_batches({"brief": brief})
    long = [{**c, "prompt_content": "x" * 1000} for c in cards(1, 12)]
    st = handlers.accumulate_batch({"brief": brief, "batch_state": st, "result": {"cards": long}})
    assert all(len(q) == handlers.MAX_TEXT for q in st["batch"]["avoid_questions"])


@pytest.mark.parametrize("done,total,expected", [(1, 2, 65), (1, 3, 58), (2, 3, 71)])
def test_batch_progress_values(done, total, expected):
    percent, step = progress.batch_value(done, total)
    assert percent == expected and step == f"Writing your questions ({done} of {total})"
    assert 45 < percent < 85


def test_batch_progress_is_only_for_the_gaps_between_batches():
    for done, total in ((0, 2), (2, 2), (3, 2), (True, 2)):
        with pytest.raises(ValueError):
            progress.batch_value(done, total)


def test_report_progress_batch_stage_writes_a_rising_value(cloud):
    for done, total in ((1, 3), (2, 3), (1, 3)):
        handlers.report_progress(
            {"user_id": "user-a", "session_id": "s1", "stage": "batch", "tab": "technical", "done": done, "total": total}, None
        )
        seen = state.read_session("user-a", "s1")["tab_progress"]["technical"]["percent"]
    assert seen == 71  # the repeat of batch 1 did not lower it
