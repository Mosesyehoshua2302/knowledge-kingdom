"""Spec 09 task 6: the guardrail check and how the specialist base class uses it. Stub client only."""
import json
import logging

import pytest

from agents.profiler.local import StubModel
from agents.shared import guardrail
from agents.shared.specialist import Specialist, SpecialistError
from fixtures.guardrail import GUARDRAIL_ID, StubGuardrail, install


def test_no_guardrail_id_means_no_call(monkeypatch):
    monkeypatch.delenv("GUARDRAIL_ID", raising=False)
    stub = StubGuardrail(block=[1])
    assert guardrail.apply("text", ["source"], client=stub).allowed
    assert stub.calls == []


def test_request_checks_output_with_grounding_source(monkeypatch):
    stub = install(monkeypatch)
    verdict = guardrail.apply("Card text", ["chunk one", "chunk two"])
    assert verdict == guardrail.Verdict(True, GUARDRAIL_ID)
    call = stub.calls[0]
    assert call["guardrailIdentifier"] == GUARDRAIL_ID
    assert call["guardrailVersion"] == "1"
    assert call["source"] == "OUTPUT"
    assert stub.grounding() == ["chunk one\n\nchunk two"]
    assert stub.guarded_texts() == ["Card text"]
    assert any(c["text"].get("qualifiers") == ["query"] for c in call["content"])


def test_intervention_is_a_block(monkeypatch):
    install(monkeypatch, block=[1])
    assert not guardrail.apply("Card text", ["chunk"]).allowed


@pytest.mark.parametrize("sources", [[], None])
def test_no_grounding_text_sends_only_the_text(monkeypatch, sources):
    # Without a source the grounding check is off, so no query is sent either.
    # Denied topics and content filters still run on the text.
    stub = install(monkeypatch)
    guardrail.apply("Card text", sources)
    assert stub.grounding() == []
    assert stub.calls[0]["content"] == [{"text": {"text": "Card text", "qualifiers": ["guard_content"]}}]


def test_specialists_and_grading_do_not_send_a_grounding_source(monkeypatch):
    # Interview questions and criteria hold subject knowledge that is not in the JD, so the
    # grounding check blocked every card on a real session. Only topics and filters apply.
    stub = install(monkeypatch)
    cards = [
        {"prompt_content": f"Question {i}?", "evaluation_criteria": ["a", "b", "c"], "hint": "h"} for i in range(3)
    ]

    class Plain(Specialist):
        card_type, id_prefix, own_prompt = "technical", "tech", "P"

    assert Plain(None)._blocked(cards, {"jd:s1:requirements:0": "Kafka in production"}) is False
    assert len(stub.calls) == 3
    assert stub.grounding() == []
    assert not any(c["text"].get("qualifiers") == ["query"] for call in stub.calls for c in call["content"])


def test_long_grounding_is_cut(monkeypatch):
    stub = install(monkeypatch)
    guardrail.apply("Card text", ["x" * (guardrail.MAX_GROUNDING_CHARS + 500)])
    assert len(stub.grounding()[0]) == guardrail.MAX_GROUNDING_CHARS


def test_a_failed_call_raises(monkeypatch):
    class Broken:
        def apply_guardrail(self, **kwargs):
            raise RuntimeError("throttled")

    monkeypatch.setenv("GUARDRAIL_ID", GUARDRAIL_ID)
    with pytest.raises(RuntimeError):
        guardrail.apply("Card text", ["chunk"], client=Broken())


# Base class

CHUNKS = {"jd:s1:requirements:1": "Build APIs with Python.", "jd:s1:requirements:2": "Run services on AWS."}


class Tiny(Specialist):
    card_type = "technical"
    id_prefix = "tech"
    own_prompt = "You are a test interviewer."


def _cards(question="How do you design a Python API?"):
    card = {
        "card_type": "technical",
        "difficulty": "intermediate",
        "prompt_content": question,
        "evaluation_criteria": ["Resources", "Status codes", "Versioning"],
        "hint": "Think about how clients find things.",
        "context_pointer": "jd:s1:requirements:1",
        "hint_used": False,
        "status": "not_started",
        "parent_card_id": None,
    }
    return json.dumps(
        {"cards": [dict(card, card_id=f"x-{n}", prompt_content=f"{question} Case {n}?") for n in range(8)]}
    )


def test_cards_pass_through_when_allowed(monkeypatch):
    stub = install(monkeypatch)
    model = StubModel(_cards())
    cards = Tiny(model).generate_cards({"difficulty": "intermediate"}, CHUNKS)
    assert len(cards) == 8 and len(model.calls) == 1
    assert len(stub.calls) == 8
    assert "Resources" in stub.guarded_texts()[0]
    assert stub.grounding() == []


def test_blocked_cards_are_regenerated_once(monkeypatch):
    stub = install(monkeypatch, block=[1])
    model = StubModel(_cards(), _cards("How would you version an API?"))
    cards = Tiny(model).generate_cards({"difficulty": "intermediate"}, CHUNKS)
    assert len(model.calls) == 2
    assert "content check blocked" in model.calls[1][1]
    # The blocked draft is not sent back to the model.
    assert "How do you design a Python API?" not in model.calls[1][1]
    assert cards[0]["prompt_content"].startswith("How would you version")
    assert len(stub.calls) == 1 + 8


def test_blocked_twice_raises(monkeypatch):
    install(monkeypatch, block=[1, 2])
    with pytest.raises(SpecialistError, match="blocked"):
        Tiny(StubModel(_cards(), _cards())).generate_cards({"difficulty": "intermediate"}, CHUNKS)


def test_block_log_holds_ids_but_no_text(monkeypatch, caplog):
    install(monkeypatch, block=[1, 2])
    caplog.set_level(logging.DEBUG, logger="agents")
    with pytest.raises(SpecialistError):
        Tiny(StubModel(_cards(), _cards())).generate_cards({"difficulty": "intermediate"}, CHUNKS)
    assert GUARDRAIL_ID in caplog.text and "tech-0001" in caplog.text
    for secret in ("Python API", "Resources", "Build APIs", "clients find"):
        assert secret not in caplog.text
