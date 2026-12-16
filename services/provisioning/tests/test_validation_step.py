"""Technical validation: backup storage, the ApplyValidation handler, the progress step and the state machine with validation on."""
import json
from pathlib import Path

import pytest

import asl_runner
from agents.shared import state
from asl_runner import Runner, TaskError
from provisioning import handlers, progress
from voice import views

from .conftest import card, open_socket
from .test_state_machine import START, Specialists, choose_defaults, focus_handlers, row, sent_to, seeded  # noqa: F401

SNAPSHOT = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots" / "provisioning_validation.json"


def tech(n, **extra):
    return {**card(f"tech-{n:04d}"), "prompt_content": f"Question {n}?", **extra}


def seed_cards(cloud, cards, backups=None):
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET flashcards = :c, backup_cards = :b, tab_status.technical = :r",
        ExpressionAttributeValues={":c": [{**c, "tab": "technical"} for c in cards], ":b": backups or [], ":r": "ready"},
    )


def result_for(cards, action="rewritten"):
    """What the validate action returns: each card reworded, and one log entry per card."""
    new = [{**c, "prompt_content": c["prompt_content"].rstrip("?.") + " today?", "validation": "revised"} for c in cards]
    log = [
        {"at": "2026-01-01T00:00:00+00:00", "tab": "technical", "slot": i, "card_id_before": c["card_id"],
         "card_id_after": c["card_id"], "action": action, "verdict": "improvable", "attempt": 0, "reason": "reworded",
         "issues": [], "searches": 1, "duration_ms": 5}
        for i, c in enumerate(cards)
    ]
    return {"cards": new, "metadata": {"validation": {"searches": len(cards)}}, "validation_log": log}


def event(**kw):
    return {"user_id": "user-a", "session_id": "s1", **kw}


# write_tab keeps the reserve cards


def test_write_tab_stores_backups_apart_from_the_cards(cloud):
    backups = [tech(90, card_id="tech-b01")]
    handlers.write_tab(event(tab="technical", result={"cards": [tech(1)], "backup_cards": backups}), None)
    stored = state.read_session("user-a", "s1")
    assert [c["card_id"] for c in stored["flashcards"]] == ["tech-0001"]
    assert [c["card_id"] for c in state.read_backup_cards("user-a", "s1", "technical")] == ["tech-b01"]
    assert state.read_backup_cards("user-b", "s1", "technical") == []


def test_only_the_technical_tab_may_carry_backups(cloud):
    with pytest.raises(ValueError):
        handlers.write_tab(event(tab="company", result={"cards": [card("co-0001", "company")], "backup_cards": [tech(1)]}), None)


def test_client_views_never_carry_backups_sources_or_validation(cloud):
    seed_cards(cloud, [tech(1, validation="valid", sources=[{"url": "https://docs.example.com/a", "published": None}])], backups=[tech(9)])
    session = state.read_session("user-a", "s1")
    for mode in ("learning", "grill"):
        session["mode"] = mode
        shown = views.cards_view(session, "technical")
        assert [c["card_id"] for c in shown] == ["tech-0001"]
        assert not {"sources", "validation", "evaluation_criteria", "backup_cards"} & set(shown[0])


# ApplyValidation handler


def test_apply_replaces_untouched_cards_keeps_ids_and_order_and_stores_the_log(cloud):
    cards = [tech(1), tech(2), tech(3)]
    seed_cards(cloud, cards)
    out = handlers.apply_validation(event(result=result_for(cards)), None)
    assert out["applied"] == ["tech-0001", "tech-0002", "tech-0003"]
    stored = state.read_session("user-a", "s1")
    assert [c["card_id"] for c in stored["flashcards"]] == ["tech-0001", "tech-0002", "tech-0003"]
    assert stored["flashcards"][1]["prompt_content"] == "Question 2 today?"
    assert stored["flashcards"][0]["tab"] == "technical"
    assert len(stored["validation_log"]["technical"]) == 3
    assert stored["tab_status"]["technical"] == "ready"


def test_apply_leaves_an_answered_card_alone(cloud):
    cards = [tech(1), tech(2, status="cleared"), tech(3, hint_used=True)]
    seed_cards(cloud, cards)
    out = handlers.apply_validation(event(result=result_for(cards)), None)
    assert out["applied"] == ["tech-0001"] and sorted(out["skipped"]) == ["tech-0002", "tech-0003"]
    stored = state.read_session("user-a", "s1")["flashcards"]
    assert stored[0]["prompt_content"] == "Question 1 today?"
    assert stored[1]["prompt_content"] == "Question 2?" and stored[1]["status"] == "cleared"
    assert stored[2]["prompt_content"] == "Question 3?"


def test_a_card_answered_between_read_and_write_wins(cloud, monkeypatch):
    cards = [tech(1), tech(2)]
    seed_cards(cloud, cards)
    real = state.replace_open_cards
    calls = []

    def answered_first(user_id, session_id, replacements, log=None):
        if not calls:  # the user answers card 2 after the handler has read the row
            cloud["sessions"].update_item(
                Key={"user_id": "user-a", "session_id": "s1"},
                UpdateExpression="SET flashcards[1].#s = :c",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":c": "cleared"},
            )
        calls.append(1)
        return real(user_id, session_id, replacements, log)

    monkeypatch.setattr(state, "replace_open_cards", answered_first)
    out = handlers.apply_validation(event(result=result_for(cards)), None)
    assert len(calls) == 2 and out["applied"] == ["tech-0001"]
    stored = state.read_session("user-a", "s1")["flashcards"]
    assert stored[1]["prompt_content"] == "Question 2?" and stored[1]["status"] == "cleared"


def test_log_is_capped_at_200_newest_last(cloud):
    seed_cards(cloud, [tech(1)])
    old = [{"card_id_before": "old", "n": n} for n in range(199)]
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET validation_log = :l",
        ExpressionAttributeValues={":l": {"technical": old}},
    )
    handlers.apply_validation(event(result=result_for([tech(1), tech(1)])), None)
    log = state.read_session("user-a", "s1")["validation_log"]["technical"]
    assert len(log) == 200 and log[-1]["card_id_before"] == "tech-0001"


def test_unverified_marks_untouched_cards_only_and_nothing_is_announced(cloud):
    open_socket(cloud, "user-a", "a1")
    seed_cards(cloud, [tech(1), tech(2, status="failed"), tech(3, validation="valid")])
    out = handlers.apply_validation(event(unverified=True), None)
    assert out["changed"] == ["tech-0001"]
    stored = state.read_session("user-a", "s1")["flashcards"]
    assert [c.get("validation") for c in stored] == ["unverified", None, "valid"]
    assert cloud["ws"].sent == []


def test_nothing_to_apply_is_a_no_op(cloud):
    seed_cards(cloud, [tech(1)])
    for result in (None, {"skipped": True}, {"error": "x"}):
        assert handlers.apply_validation(event(result=result), None)["applied"] == []
    assert state.read_session("user-a", "s1")["flashcards"][0]["prompt_content"] == "Question 1?"


def test_apply_is_scoped_to_the_callers_row(cloud):
    seed_cards(cloud, [tech(1)])
    handlers.apply_validation({"user_id": "user-b", "session_id": "s1", "result": result_for([tech(1)])}, None)
    assert state.read_session("user-a", "s1")["flashcards"][0]["prompt_content"] == "Question 1?"
    with pytest.raises(ValueError):
        handlers.apply_validation({"session_id": "s1", "result": result_for([tech(1)])}, None)


def test_apply_tells_the_client_when_cards_changed_and_logs_no_transcript(cloud, caplog):
    open_socket(cloud, "user-a", "a1")
    seed_cards(cloud, [tech(1)])
    with caplog.at_level("INFO"):
        handlers.apply_validation(event(result=result_for([tech(1)])), None)
    assert [m["type"] for _, m in cloud["ws"].sent] == ["tab_progress", "tab_ready"]
    line = next(r.getMessage() for r in caplog.records if "technical_validation" in r.getMessage())
    assert json.loads(line)["entries"][0]["card_id_before"] == "tech-0001"
    assert "transcript" not in line


# big tabs (spec 10): a tab built in batches has up to 24 cards, and validation sees all of them


@pytest.mark.parametrize("n", [20, 24])
def test_apply_replaces_every_untouched_card_of_a_big_tab_in_place(cloud, n):
    cards = [tech(i) for i in range(1, n + 1)]
    cards[2]["status"] = "cleared"
    seed_cards(cloud, cards)
    out = handlers.apply_validation(event(result=result_for(cards)), None)
    assert out["skipped"] == ["tech-0003"] and len(out["applied"]) == n - 1
    stored = state.read_session("user-a", "s1")["flashcards"]
    assert [c["card_id"] for c in stored] == [f"tech-{i:04d}" for i in range(1, n + 1)]
    assert stored[2]["prompt_content"] == "Question 3?" and stored[3]["prompt_content"] == "Question 4 today?"
    assert len(state.read_session("user-a", "s1")["validation_log"]["technical"]) == n - 1


def test_the_validate_step_reads_the_stored_cards_not_a_fixed_count(on_definition, seeded):
    """With a 20 card Technical tab the validate action is asked about the stored tab, and every card comes back checked."""
    from .test_batching import BatchSpecialists, pick

    class Batched(BatchSpecialists, ValidatingSpecialists):
        def invoke_agent(self, event):
            if event["payload"].get("action") == "validate":
                return ValidatingSpecialists.invoke_agent(self, event)
            return BatchSpecialists.invoke_agent(self, event)

    specialists = Batched()
    runner = on_machine(on_definition, specialists)
    runner.on_wait = pick(20)
    runner.run(START)
    item = row(seeded)
    technical = [c for c in item["flashcards"] if c["tab"] == "technical"]
    assert len(technical) == 20 and all(c["prompt_content"].endswith("today?") for c in technical)
    assert len(item["validation_log"]["technical"]) == 20
    validate_calls = [e for fn, e in runner.calls if fn == "InvokeValidationFn"]
    assert len(validate_calls) == 1 and set(validate_calls[0]["payload"]) == {"user_id", "session_id", "tab", "action"}
    assert specialists.validated == 1


# progress step


def test_validating_step_keeps_the_percent_at_100_and_is_not_stored(cloud):
    open_socket(cloud, "user-a", "a1")
    seed_cards(cloud, [tech(1)])
    assert progress.stage_value("validating", "technical") == (100, "Checking questions against current docs")
    handlers.report_progress(event(stage="validating", tab="technical"), None)
    assert [(m["percent"], m["step"]) for _, m in cloud["ws"].sent] == [(100, "Checking questions against current docs")]
    assert "tab_progress" not in state.read_session("user-a", "s1")


def test_validating_step_is_skipped_for_a_tab_that_is_not_ready(cloud):
    open_socket(cloud, "user-a", "a1")
    handlers.report_progress(event(stage="validating", tab="technical"), None)
    assert cloud["ws"].sent == []


# state machine with validation on


@pytest.fixture(scope="module")
def on_definition():
    return asl_runner.definition_from_template(json.loads(SNAPSHOT.read_text()))


class ValidatingSpecialists(Specialists):
    def __init__(self, fail_validate=False, **kw):
        super().__init__(**kw)
        self.fail_validate = fail_validate
        self.validated = 0

    def invoke_agent(self, event):
        payload = event["payload"]
        if event["agent"] == "technical" and payload.get("action") == "validate":
            self.validated += 1
            if self.fail_validate:
                raise TaskError("validator down")
            cards = [c for c in state.read_session(payload["user_id"], payload["session_id"])["flashcards"] if c["tab"] == "technical"]
            return result_for(cards)
        out = super().invoke_agent(event)
        if event["agent"] == "technical" and "action" not in payload:
            out = {**out, "backup_cards": [{**c, "card_id": f"tech-b{i:02d}"} for i, c in enumerate(out["cards"][:2], 1)]}
        return out


def on_machine(definition, specialists):
    return Runner(
        definition,
        {
            "InvokeAgentFn": specialists.invoke_agent,
            "InvokeValidationFn": specialists.invoke_agent,
            "ApplyValidationFn": handlers.apply_validation,
            "MarkTabFn": handlers.mark_tab,
            "PlanTabsFn": handlers.plan_tabs,
            "ReportProgressFn": handlers.report_progress,
            "WriteTabFn": handlers.write_tab,
            **focus_handlers(),
        },
        on_wait=choose_defaults,
    )


def test_validation_on_happy_path(on_definition, seeded):
    specialists = ValidatingSpecialists()
    on_machine(on_definition, specialists).run(START)
    item = row(seeded)
    assert item["tab_status"] == {tab: "ready" for tab in ("technical", "behavioral", "experience", "company")}
    technical = [c for c in item["flashcards"] if c["tab"] == "technical"]
    assert technical and all(c["prompt_content"].endswith("today?") for c in technical)
    assert len(item["validation_log"]["technical"]) == len(technical)
    assert len(state.read_backup_cards("user-a", "s1", "technical")) == 2
    assert specialists.validated == 1


def test_a_failed_validate_step_leaves_the_tab_ready_with_unverified_cards(on_definition, seeded):
    on_machine(on_definition, ValidatingSpecialists(fail_validate=True)).run(START)
    item = row(seeded)
    assert item["tab_status"]["technical"] == "ready"
    technical = [c for c in item["flashcards"] if c["tab"] == "technical"]
    assert technical and {c.get("validation") for c in technical} == {"unverified"}
    assert not any(c["prompt_content"].endswith("today?") for c in technical)
    assert "validation_log" not in item


def test_validation_off_never_calls_the_validator(definition, seeded):
    specialists = ValidatingSpecialists()
    Runner(
        definition,
        {
            "InvokeAgentFn": specialists.invoke_agent,
            "MarkTabFn": handlers.mark_tab,
            "PlanTabsFn": handlers.plan_tabs,
            "ReportProgressFn": handlers.report_progress,
            "WriteTabFn": handlers.write_tab,
            **focus_handlers(),
        },
        on_wait=choose_defaults,
    ).run(START)
    assert specialists.validated == 0
    item = row(seeded)
    assert item["tab_status"]["technical"] == "ready"
    assert not any("validation" in c for c in item["flashcards"])


@pytest.fixture(scope="module")
def definition():
    from .test_state_machine import SNAPSHOT as OFF

    return asl_runner.definition_from_template(json.loads(OFF.read_text()))
