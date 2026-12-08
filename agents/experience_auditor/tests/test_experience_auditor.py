"""Spec 05 tasks 6-8: prompt text, scoped tools, entrypoint and fixture runs."""
import inspect
import json
import logging
import re
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from agents.experience_auditor import agent
from agents.experience_auditor.tools import Context, ExperienceTools
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval, state
from agents.shared.validate import validate
from fixtures import guardrail as guardrail_stub
from fixtures.builders import read
from ingestion.split import split_resume

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
USER, SESSION = "user-a", "s1"


def golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


@pytest.fixture
def kb(monkeypatch):
    """user-a's resume at v1 plus another user's resume and a stale user-a version."""
    chunks = (
        split_resume(USER, 1, read("resume_basic.txt"))
        + split_resume("user-b", 1, read("resume_no_headings.txt"))
        + split_resume(USER, 2, read("resume_no_headings.txt"))
    )
    stub = StubKnowledgeBase(chunks)
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    return stub


@pytest.fixture
def session(monkeypatch, kb):
    for k, v in {
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "SESSION_TABLE": "SessionState",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    state._resource.cache_clear()
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(
            TableName="SessionState",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": "S"}, {"AttributeName": "session_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.put_item(Item={"user_id": USER, "session_id": SESSION, "index_version": 1, "mode": "learning", "tab_status": {}})
        yield table
    state._resource.cache_clear()


def generate(model, brief=None):
    return agent.handler({"user_id": USER, "session_id": SESSION, "tab": "experience", "brief": brief or golden("cards")["brief"]}, model=model)


# Task 6: prompt, tools, entrypoint


def test_prompt_matches_steering_file():
    text = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    expected = re.search(r"```text\n(.*?)\n```", text.split("### 3.6 Experience Auditor", 1)[1], re.S).group(1)
    assert (ROOT / "agents/experience_auditor/prompt.txt").read_text().rstrip("\n") == expected
    assert agent.ExperienceAuditor(None).system_prompt.startswith(expected + "\n\n")


def test_tool_takes_only_a_query():
    assert list(inspect.signature(ExperienceTools.retrieve_resume).parameters) == ["self", "query"]


def test_tool_reads_only_this_users_resume_at_this_version(kb):
    tools = ExperienceTools(Context(USER, SESSION, 1))
    chunks = tools.retrieve_resume("anything")
    assert chunks and all(c["metadata"]["user_id"] == USER and c["metadata"]["version"] == 1 for c in chunks)
    assert all(c["metadata"]["source_type"] == "resume" for c in chunks)
    assert set(tools.retrieved) == {c["chunk_id"] for c in chunks}


def test_handler_needs_both_ids_and_known_action(session):
    assert "error" in agent.handler({"session_id": SESSION}, model=StubModel())
    assert "error" in agent.handler({"user_id": USER, "session_id": " "}, model=StubModel())
    assert "unknown action" in agent.handler({"user_id": USER, "session_id": SESSION, "action": "grade"}, model=StubModel())["error"]
    assert "error" in agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": {}}, model=StubModel())


def test_another_users_session_is_not_found(session):
    out = agent.handler({"user_id": "user-b", "session_id": SESSION, "brief": {}}, model=StubModel())
    assert out == {"error": "session not found"}


def test_index_version_comes_from_the_session_not_the_caller(session):
    model = StubModel(json.dumps(golden("cards")["model_output"]))
    agent.handler(
        {"user_id": USER, "session_id": SESSION, "index_version": 2, "brief": golden("cards")["brief"]}, model=model
    )
    assert "resume:v1:experience:0:bullet:0" in model.calls[0][1]
    assert "resume:v2" not in model.calls[0][1]


# Task 8: generation fixture


def test_generation_fixture_gives_valid_experience_cards(session):
    model = StubModel(json.dumps(golden("cards")["model_output"]))
    out = generate(model)
    cards = out["cards"]
    validate("cards", out)
    assert 8 <= len(cards) <= 12
    assert {c["card_type"] for c in cards} == {"experience"}
    assert {c["difficulty"] for c in cards} == {"intermediate"}
    assert [c["card_id"] for c in cards] == [f"exp-{n:04d}" for n in range(1, len(cards) + 1)]
    for c in cards:
        assert len(c["prompt_content"].split()) < 40
        assert 3 <= len(c["evaluation_criteria"]) <= 5
        assert re.fullmatch(r"resume:v1:(experience|projects):\d+:bullet:\d+", c["context_pointer"])
    # Each verification point is probed by at least one card.
    pointers = {c["context_pointer"] for c in cards}
    assert {p["source"] for p in golden("cards")["brief"]["verification_points"]} <= pointers
    assert len(model.calls) == 1


def test_generation_writes_nothing(session):
    generate(StubModel(json.dumps(golden("cards")["model_output"])))
    assert "flashcards" not in state.read_session(USER, SESSION)


def test_covered_topic_card_is_retried_then_rejected(session):
    brief = {**golden("cards")["brief"], "covered_topics": ["idempotent ledger API"]}
    output = json.dumps(golden("cards")["model_output"])
    out = generate(StubModel(output, output), brief)
    assert "covered topic" in out["error"]


def test_invented_pointer_twice_is_an_error_result(session):
    bad = golden("cards")["model_output"]
    bad["cards"][0]["context_pointer"] = "resume:v1:experience:7:bullet:0"
    out = generate(StubModel(json.dumps(bad), json.dumps(bad)))
    assert "context_pointer" in out["error"]


def test_empty_resume_is_an_error(session, monkeypatch):
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase([]))
    assert "resume not found" in generate(StubModel())["error"]


# Task 8: strong, partial and weak answers


@pytest.mark.parametrize("quality", ["strong", "partial", "weak"])
def test_answer_quality_gives_the_expected_outcome(session, quality):
    fixture = golden("answers")
    case = fixture["cases"][quality]
    model = StubModel(json.dumps(case["model_output"]))
    result = agent.handler(
        {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": fixture["card"], "transcript": case["transcript"]},
        model=model,
    )
    validate("evaluation_result", result)
    assert result["outcome"] == case["expected"]
    assert result["feedback_deferred"] is False
    assert case["transcript"] in model.calls[0][1]
    if quality == "partial":
        follow = result["follow_up_card"]
        assert follow["parent_card_id"] == fixture["card"]["card_id"]
        assert follow["card_id"] == "exp-0003-f1"
    else:
        assert result["follow_up_card"] is None


def test_grill_session_defers_feedback(session):
    session.update_item(
        Key={"user_id": USER, "session_id": SESSION}, UpdateExpression="SET #m = :g",
        ExpressionAttributeNames={"#m": "mode"}, ExpressionAttributeValues={":g": "grill"},
    )
    fixture = golden("answers")
    case = fixture["cases"]["weak"]
    result = agent.handler(
        {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": fixture["card"], "transcript": case["transcript"], "mode": "learning"},
        model=StubModel(json.dumps(case["model_output"])),
    )
    assert result["feedback_deferred"] is True
    assert result["feedback"]


def test_stored_card_with_tab_tag_can_be_evaluated(session):
    fixture = golden("answers")
    case = fixture["cases"]["strong"]
    result = agent.handler(
        {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": {**fixture["card"], "tab": "experience"}, "transcript": case["transcript"]},
        model=StubModel(json.dumps(case["model_output"])),
    )
    assert result["outcome"] == "cleared"


# Guardrail (spec 09 task 6)


def _output():
    return json.dumps(golden("cards")["model_output"])


def test_guardrail_grounds_cards_on_this_users_resume_version(session, monkeypatch):
    stub = guardrail_stub.install(monkeypatch)
    out = generate(StubModel(_output()))
    assert len(stub.calls) == len(out["cards"])
    grounding = stub.grounding()[0]
    mine = {c.text for c in split_resume(USER, 1, read("resume_basic.txt"))}
    others = split_resume("user-b", 1, read("resume_no_headings.txt")) + split_resume(USER, 2, read("resume_no_headings.txt"))
    assert all(c.text in mine or c.text not in grounding for c in others)


def test_guardrail_block_regenerates_once(session, monkeypatch):
    guardrail_stub.install(monkeypatch, block=[1])
    model = StubModel(_output(), _output())
    assert 8 <= len(generate(model)["cards"]) <= 12
    assert len(model.calls) == 2


def test_guardrail_block_twice_fails_the_tab_without_logging_text(session, monkeypatch, caplog):
    guardrail_stub.install(monkeypatch, block=[1, 2])
    caplog.set_level(logging.DEBUG, logger="agents")
    out = generate(StubModel(_output(), _output()))
    assert "blocked" in out["error"]
    assert guardrail_stub.GUARDRAIL_ID in caplog.text and "exp-0001" in caplog.text
    assert golden("cards")["model_output"]["cards"][0]["prompt_content"] not in caplog.text
