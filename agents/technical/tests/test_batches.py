"""Spec 10, batches: the Technical Specialist writes one slice of a tab at a time."""
import json

import pytest

from agents.profiler.local import StubModel
from agents.shared import specialist
from agents.technical import agent
from agents.technical.tests.test_technical import USER, SESSION, golden, kb, output, session  # noqa: F401  (fixtures)

BRIEF = {**golden("cards")["brief"], "card_count": 14}
POINTERS = ("jd:s1:requirements:1", "jd:s1:requirements:2", "jd:s1:responsibilities:1")


def batch_cards(start, n):
    """n schema-valid cards with prompts that cannot be mistaken for one another."""
    template = output()["cards"][0]
    return [
        {
            **template,
            "prompt_content": f"Walk me through design scenario number {i} for the service.",
            "context_pointer": POINTERS[i % len(POINTERS)],
        }
        for i in range(start, start + n)
    ]


def batch(**kw):
    return {"index": 0, "size": 4, "offset": 0, "avoid_questions": [], "covered_angles": [], "last": True, **kw}


def generate(model, **kw):
    event = {"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": BRIEF, "batch": batch(**kw)}
    return agent.handler(event, model=model)


def test_a_batch_writes_its_size_with_ids_that_continue_from_the_offset(session):
    model = StubModel(json.dumps({"cards": batch_cards(1, 4)}))
    out = generate(model, index=1, size=4, offset=10, last=True)
    assert [c["card_id"] for c in out["cards"]] == ["tech-0011", "tech-0012", "tech-0013", "tech-0014"]
    assert "exactly 4 cards" in model.calls[0][1]


def test_a_question_from_an_earlier_batch_is_rejected_and_retried(session):
    earlier = "Walk me through design scenario number 1 for the service."
    model = StubModel(json.dumps({"cards": batch_cards(1, 4)}), json.dumps({"cards": batch_cards(5, 4)}))
    out = generate(model, offset=4, avoid_questions=[earlier])
    assert len(model.calls) == 2
    assert "repeats an earlier question" in model.calls[1][1]
    assert earlier not in [c["prompt_content"] for c in out["cards"]]
    assert out["cards"][0]["card_id"] == "tech-0005"


def test_a_repeat_on_the_retry_too_is_an_error(session):
    earlier = "Walk me through design scenario number 1 for the service."
    bad = json.dumps({"cards": batch_cards(1, 4)})
    out = generate(StubModel(bad, bad), avoid_questions=[earlier])
    assert "repeats an earlier question" in out["error"]


def test_the_earlier_questions_and_angles_are_shown_to_the_model(session):
    model = StubModel(json.dumps({"cards": batch_cards(1, 4)}))
    generate(model, offset=4, avoid_questions=["Earlier question one?"], covered_angles=["DynamoDB"])
    user = model.calls[0][1]
    assert "DO NOT REPEAT" in user and "Earlier question one?" in user
    assert "ALREADY COVERED ANGLES" in user and "DynamoDB" in user


def test_reserve_cards_are_asked_for_on_the_last_batch_only(session, monkeypatch):
    monkeypatch.setenv("TECHNICAL_VALIDATION", "on")
    first = StubModel(json.dumps({"cards": batch_cards(1, 4)}))
    generate(first, last=False)
    assert "backup_cards" not in first.calls[0][1]
    last = StubModel(json.dumps({"cards": batch_cards(1, 4), "backup_cards": batch_cards(40, 4)}))
    out = generate(last, last=True)
    assert "backup_cards" in last.calls[0][1]
    assert [c["card_id"] for c in out["backup_cards"]] == ["tech-b01", "tech-b02", "tech-b03", "tech-b04"]


def test_reserve_cards_in_a_middle_batch_are_ignored(session, monkeypatch):
    monkeypatch.setenv("TECHNICAL_VALIDATION", "on")
    reply = json.dumps({"cards": batch_cards(1, 4), "backup_cards": batch_cards(40, 4)})
    out = generate(StubModel(reply), last=False)
    assert out["backup_cards"] == []


def test_reserve_cards_do_not_repeat_the_earlier_batches(session, monkeypatch):
    monkeypatch.setenv("TECHNICAL_VALIDATION", "on")
    earlier = "Walk me through design scenario number 40 for the service."
    reply = json.dumps({"cards": batch_cards(1, 4), "backup_cards": batch_cards(40, 4)})
    out = generate(StubModel(reply), last=True, avoid_questions=[earlier])
    assert earlier not in [c["prompt_content"] for c in out["backup_cards"]]
    assert len(out["backup_cards"]) == 3


@pytest.mark.parametrize(
    "bad",
    [
        {"size": 0},
        {"size": 13},
        {"size": True},
        {"offset": -1},
        {"offset": 9001},
        {"last": "yes"},
        {"avoid_questions": "text"},
        {"avoid_questions": [1]},
    ],
)
def test_a_bad_batch_is_an_error_before_any_model_call(session, bad):
    model = StubModel()
    out = generate(model, **bad)
    assert "error" in out and not model.calls


def test_batch_must_be_an_object(session):
    out = agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": BRIEF, "batch": [1]}, model=StubModel())
    assert out == {"error": "batch must be an object"}


def test_no_batch_keeps_the_brief_count(session):
    assert specialist.batch_spec(None) is None
    cards = batch_cards(1, 14)
    out = agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": BRIEF}, model=StubModel(json.dumps({"cards": cards})))
    assert [c["card_id"] for c in out["cards"]] == [f"tech-{n:04d}" for n in range(1, 15)]


def test_long_lists_are_capped():
    spec = specialist.batch_spec(batch(avoid_questions=["x" * 1000] * 100, covered_angles=["a"] * 100))
    assert len(spec["avoid_questions"]) == specialist.MAX_AVOID and len(spec["avoid_questions"][0]) == specialist.MAX_TEXT
    assert len(spec["covered_angles"]) == specialist.MAX_ANGLES
