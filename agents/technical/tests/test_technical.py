"""Spec 08 task 1: prompt text, scoped tool, entrypoint and fixture runs for the Technical Specialist."""
import inspect
import json
import logging
import re
from pathlib import Path
import boto3
import pytest
from moto import mock_aws
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval, state
from agents.shared.jd_tools import Context, JDTools
from agents.shared.validate import validate
from agents.technical import agent
from fixtures import guardrail as guardrail_stub
from fixtures.builders import read
from ingestion.split import split_jd
ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
USER, SESSION = "user-a", "s1"
def golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())
@pytest.fixture
def kb(monkeypatch):
    """user-a's JD for s1, plus another user's JD under the same session id and user-a's other session."""
    chunks = (
        split_jd(USER, SESSION, 1, read("jd_backend.txt"))
        + split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))
        + split_jd(USER, "s2", 1, read("jd_labeled.txt"))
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
    return agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": brief or golden("cards")["brief"]}, model=model)
def output():
    return golden("cards")["model_output"]
# Prompt and tool
def test_prompt_matches_steering_file():
    text = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    expected = re.search(r"```text\n(.*?)\n```", text.split("### 3.4 Technical Specialist", 1)[1], re.S).group(1)
    assert (ROOT / "agents/technical/prompt.txt").read_text().rstrip("\n") == expected
    assert agent.TechnicalSpecialist(None).system_prompt.startswith(expected + "\n\n")
def test_tool_takes_only_a_query():
    assert list(inspect.signature(JDTools.retrieve_jd).parameters) == ["self", "query"]
def test_tool_reads_only_this_users_jd_for_this_session(kb):
    tools = JDTools(Context(USER, SESSION))
    chunks = tools.retrieve_jd("anything")
    assert chunks
    assert all(c["metadata"]["user_id"] == USER and c["metadata"]["session_id"] == SESSION for c in chunks)
    assert all(c["metadata"]["source_type"] == "jd" for c in chunks)
    assert set(tools.retrieved) == {c["chunk_id"] for c in chunks}
# Entrypoint
def test_handler_needs_both_ids_and_known_action(session):
    assert "error" in agent.handler({"session_id": SESSION}, model=StubModel())
    assert "error" in agent.handler({"user_id": USER, "session_id": " "}, model=StubModel())
    assert "unknown action" in agent.handler({"user_id": USER, "session_id": SESSION, "action": "grade"}, model=StubModel())["error"]
def test_other_tabs_are_rejected(session):
    out = agent.handler({"user_id": USER, "session_id": SESSION, "tab": "behavioral", "brief": {}}, model=StubModel())
    assert "only builds the technical tab" in out["error"]
def test_brief_and_card_are_required(session):
    assert agent.handler({"user_id": USER, "session_id": SESSION}, model=StubModel()) == {"error": "brief is required"}
    assert agent.handler({"user_id": USER, "session_id": SESSION, "action": "evaluate"}, model=StubModel()) == {"error": "card is required"}
def test_another_users_session_is_not_found(session):
    assert agent.handler({"user_id": "user-b", "session_id": SESSION, "brief": {}}, model=StubModel()) == {"error": "session not found"}
def test_other_users_and_sessions_never_reach_the_model(session):
    model = StubModel(json.dumps(output()))
    generate(model)
    sent = model.calls[0][1]
    assert "jd:s1:requirements:1" in sent
    assert "jd:s2" not in sent
    # user-b's JD uses the same session id, so check its text is absent instead.
    other = [c.text for c in split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))]
    mine = {c.text for c in split_jd(USER, SESSION, 1, read("jd_backend.txt"))}
    assert all(t in mine or t not in sent for t in other)
def test_retriever_is_asked_for_each_gap_and_the_general_queries(session):
    seen = []
    def retriever(user_id, version, query, **kw):
        seen.append((user_id, version, query, kw["session_id"], kw["source_type"]))
        return retrieval.retrieve(user_id, version, query, **kw)
    agent.handler({"user_id": USER, "session_id": SESSION, "brief": golden("cards")["brief"]}, model=StubModel(json.dumps(output())), retriever=retriever)
    assert [q[2] for q in seen] == ["DynamoDB", "event-driven design", "requirements", "responsibilities"]
    assert {(q[0], q[1], q[3], q[4]) for q in seen} == {(USER, 1, SESSION, "jd")}
# Generation
def test_generation_fixture_gives_valid_technical_cards(session):
    model = StubModel(json.dumps(output()))
    out = generate(model)
    validate("cards", out)
    cards = out["cards"]
    assert 8 <= len(cards) <= 12
    assert {c["card_type"] for c in cards} == {"technical"}
    assert {c["difficulty"] for c in cards} == {"intermediate"}
    assert [c["card_id"] for c in cards] == [f"tech-{n:04d}" for n in range(1, len(cards) + 1)]
    for c in cards:
        assert len(c["prompt_content"].split()) < 40
        assert 3 <= len(c["evaluation_criteria"]) <= 5
        assert re.fullmatch(r"jd:s1:(requirements|responsibilities):\d+", c["context_pointer"])
    assert len(model.calls) == 1
def test_generation_writes_nothing(session):
    generate(StubModel(json.dumps(output())))
    assert "flashcards" not in state.read_session(USER, SESSION)
def _bad(change):
    data = output()
    change(data["cards"][0])
    return json.dumps(data)
@pytest.mark.parametrize(
    "change,message",
    [
        (lambda c: c.update(prompt_content="word " * 45), "words"),
        (lambda c: c.update(context_pointer="jd:s1:requirements:99"), "context_pointer"),
        (lambda c: c.update(prompt_content="How would you design DynamoDB key schema for a clinic appointment table?"), "covered topic"),
        (lambda c: c.update(card_type="behavioral"), "card_type"),
        (lambda c: c.update(difficulty="advanced"), "difficulty"),
    ],
)
def test_bad_cards_are_retried_once_then_rejected(session, change, message):
    brief = {**golden("cards")["brief"], "covered_topics": ["DynamoDB key schema"]}
    bad = _bad(change)
    model = StubModel(bad, bad)
    out = generate(model, brief)
    assert message in out["error"]
    assert len(model.calls) == 2
    assert "rejected for these reasons" in model.calls[1][1]
def test_one_bad_answer_is_fixed_by_the_retry(session):
    model = StubModel(_bad(lambda c: c.update(difficulty="advanced")), json.dumps(output()))
    assert len(generate(model)["cards"]) == 8
def test_empty_jd_is_an_error(session, monkeypatch):
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase([]))
    assert "job description not found" in generate(StubModel())["error"]
# Evaluation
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
        assert result["follow_up_card"]["parent_card_id"] == fixture["card"]["card_id"]
        assert result["follow_up_card"]["card_id"] == "tech-0003-f1"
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


# Guardrail (spec 09 task 6)


def test_guardrail_checks_every_card_against_this_users_chunks(session, monkeypatch):
    stub = guardrail_stub.install(monkeypatch)
    out = generate(StubModel(json.dumps(output())))
    assert len(stub.calls) == len(out["cards"])
    grounding = stub.grounding()[0]
    assert grounding.strip()
    mine = {c.text for c in split_jd(USER, SESSION, 1, read("jd_backend.txt"))}
    assert all(t in mine or t not in grounding for t in (c.text for c in split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))))


def test_guardrail_block_regenerates_once(session, monkeypatch):
    guardrail_stub.install(monkeypatch, block=[1])
    model = StubModel(json.dumps(output()), json.dumps(output()))
    assert len(generate(model)["cards"]) == 8
    assert len(model.calls) == 2


def test_guardrail_block_twice_fails_the_tab_without_logging_text(session, monkeypatch, caplog):
    guardrail_stub.install(monkeypatch, block=[1, 2])
    caplog.set_level(logging.DEBUG, logger="agents")
    out = generate(StubModel(json.dumps(output()), json.dumps(output())))
    assert "blocked" in out["error"]
    assert guardrail_stub.GUARDRAIL_ID in caplog.text and "tech-0001" in caplog.text
    assert output()["cards"][0]["prompt_content"] not in caplog.text


def _evaluate(model):
    fixture = golden("answers")
    case = fixture["cases"]["partial"]
    event = {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": fixture["card"], "transcript": case["transcript"]}
    return agent.handler(event, model=model), case


def test_guardrail_checks_feedback_and_follow_up(session, monkeypatch):
    stub = guardrail_stub.install(monkeypatch)
    case = golden("answers")["cases"]["partial"]
    result, _ = _evaluate(StubModel(json.dumps(case["model_output"])))
    assert result["outcome"] == "follow_up" and len(stub.calls) == 1
    assert case["model_output"]["feedback"] in stub.guarded_texts()[0]
    assert case["model_output"]["follow_up_card"]["prompt_content"] in stub.guarded_texts()[0]
    assert case["transcript"] in stub.grounding()[0]


def test_guardrail_block_on_evaluation_is_retried_then_fails_the_card(session, monkeypatch, caplog):
    case = golden("answers")["cases"]["partial"]
    answer = json.dumps(case["model_output"])
    guardrail_stub.install(monkeypatch, block=[1])
    result, _ = _evaluate(StubModel(answer, answer))
    assert result["outcome"] == "follow_up"
    guardrail_stub.install(monkeypatch, block=[1, 2])
    caplog.set_level(logging.DEBUG, logger="agents")
    result, _ = _evaluate(StubModel(answer, answer))
    assert "blocked" in result["error"]
    assert "tech-0003" in caplog.text and guardrail_stub.GUARDRAIL_ID in caplog.text
    assert case["model_output"]["feedback"] not in caplog.text and case["transcript"] not in caplog.text
