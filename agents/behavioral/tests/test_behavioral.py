"""Spec 08 tasks 4 and 4.1: prompt text, scoped tools, STAR check, entrypoint and fixture runs for the Behavioral Specialist."""
import inspect
import json
import logging
import re
from pathlib import Path
import boto3
import pytest
from moto import mock_aws
from agents.behavioral import agent
from agents.behavioral.tools import BehavioralTools, Context
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval, state
from agents.shared.validate import validate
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
def output():
    return golden("cards")["model_output"]
def brief_with(**changes):
    return {**golden("cards")["brief"], **changes}
def no_brief():
    b = brief_with(company_brief=None, company_brief_missing=True)
    return b
def generate(model, brief=None):
    return agent.handler({"user_id": USER, "session_id": SESSION, "tab": "behavioral", "brief": brief or golden("cards")["brief"]}, model=model)
# Prompt and tools
def test_prompt_matches_steering_file():
    text = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    expected = re.search(r"```text\n(.*?)\n```", text.split("### 3.5 Behavioral Specialist", 1)[1], re.S).group(1)
    assert (ROOT / "agents/behavioral/prompt.txt").read_text().rstrip("\n") == expected
    assert agent.BehavioralSpecialist(None).system_prompt.startswith(expected + "\n\n")
def test_tools_take_no_scope_arguments():
    assert list(inspect.signature(BehavioralTools.retrieve_jd).parameters) == ["self", "query"]
    assert list(inspect.signature(BehavioralTools.read_company_brief).parameters) == ["self"]
def test_read_company_brief_returns_the_routers_brief_or_none():
    ctx = Context(USER, SESSION)
    assert BehavioralTools(ctx, {"company_brief": {"mission": "x"}}).read_company_brief() == {"mission": "x"}
    assert BehavioralTools(ctx, {"company_brief": None, "company_brief_missing": True}).read_company_brief() is None
    assert BehavioralTools(ctx, {}).read_company_brief() is None
def test_tool_reads_only_this_users_jd_for_this_session(kb):
    tools = BehavioralTools(Context(USER, SESSION), {})
    chunks = tools.retrieve_jd("anything")
    assert chunks and all(c["metadata"]["user_id"] == USER and c["metadata"]["session_id"] == SESSION for c in chunks)
# Entrypoint
def test_handler_input_errors(session):
    assert "error" in agent.handler({"session_id": SESSION}, model=StubModel())
    assert "unknown action" in agent.handler({"user_id": USER, "session_id": SESSION, "action": "grade"}, model=StubModel())["error"]
    assert "only builds the behavioral tab" in agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": {}}, model=StubModel())["error"]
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
    mine = {c.text for c in split_jd(USER, SESSION, 1, read("jd_backend.txt"))}
    assert all(c.text in mine or c.text not in sent for c in split_jd("user-b", SESSION, 1, read("jd_labeled.txt")))
# Generation with and without the company brief
def test_generation_with_the_company_brief(session):
    model = StubModel(json.dumps(output()))
    out = generate(model)
    validate("cards", {"cards": out["cards"]})
    assert out["metadata"] == {"company_brief": "used"}
    assert 8 <= len(out["cards"]) <= 12
    assert {c["card_type"] for c in out["cards"]} == {"behavioral"}
    assert [c["card_id"] for c in out["cards"]][:2] == ["beh-0001", "beh-0002"]
    sent = model.calls[0][1]
    assert "Help clinics schedule patients" in sent
    assert "Ownership" in sent and "Collaboration" in sent
    assert "COMPANY_BRIEF: missing" not in sent
    assert len(model.calls) == 1
def test_generation_without_the_company_brief(session):
    model = StubModel(json.dumps(output()))
    out = generate(model, no_brief())
    assert out["metadata"] == {"company_brief": "missing"}
    assert 8 <= len(out["cards"]) <= 12
    assert "COMPANY_BRIEF: missing, use the competencies alone" in model.calls[0][1]
    assert "Help clinics" not in model.calls[0][1]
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
        (lambda c: c.update(prompt_content="Tell me about a time you took ownership of a failing project."), "covered topic"),
        (lambda c: c.update(card_type="technical"), "card_type"),
        (lambda c: c.update(difficulty="advanced"), "difficulty"),
    ],
)
def test_bad_cards_are_retried_once_then_rejected(session, change, message):
    brief = brief_with(covered_topics=["ownership failing project"])
    bad = _bad(change)
    model = StubModel(bad, bad)
    out = generate(model, brief)
    assert message in out["error"]
    assert len(model.calls) == 2
# STAR check (spec task 4.1)
def test_star_check_accepts_the_golden_cards():
    specialist = agent.BehavioralSpecialist(None, ["Ownership", "Collaboration"])
    assert all(specialist.extra_card_errors(c, "c") == [] for c in output()["cards"])
@pytest.mark.parametrize(
    "criteria",
    [
        ["Situation is clear", "Task is clear", "Action is clear", "Result is clear"],  # no competency criterion, and only 4
        ["Situation is clear", "Task is clear", "Action is clear", "Result is clear", "Shows teamwork"],  # competency not named
        ["Situation is clear", "Task is clear", "Action is clear", "Shows Ownership", "Explains the outcome"],  # no Result
        ["Situation and Task are clear", "Action is clear", "Result is clear", "Shows Ownership", "Mentions metrics"],  # S and T share one
        ["Situation", "Task", "Action", "Result", "Ownership", "Extra"],  # six
    ],
)
def test_star_check_rejects_cards_without_the_full_set(criteria):
    card = {**output()["cards"][0], "evaluation_criteria": criteria}
    assert agent.BehavioralSpecialist(None, ["Ownership"]).extra_card_errors(card, "cards/0")
def test_star_check_matches_whole_words_only():
    card = {**output()["cards"][0],
            "evaluation_criteria": ["Situational awareness", "Taskforce", "Reaction time", "Resulting fuss", "Shows Ownership"]}
    assert agent.BehavioralSpecialist(None, ["Ownership"]).extra_card_errors(card, "c")
def test_star_check_without_known_competencies_needs_the_word_competency():
    star = ["Situation is clear", "Task is clear", "Action is clear", "Result is clear"]
    ok = {**output()["cards"][0], "evaluation_criteria": star + ["Shows the competency"]}
    bad = {**output()["cards"][0], "evaluation_criteria": star + ["Shows teamwork"]}
    specialist = agent.BehavioralSpecialist(None)
    assert specialist.extra_card_errors(ok, "c") == []
    assert specialist.extra_card_errors(bad, "c")
def test_card_missing_star_is_retried_then_an_error(session):
    bad = _bad(lambda c: c.update(evaluation_criteria=["Situation", "Task", "Action"]))
    model = StubModel(bad, bad)
    out = generate(model)
    assert "evaluation_criteria" in out["error"]
    assert len(model.calls) == 2
def test_card_missing_star_is_fixed_by_the_retry(session):
    bad = _bad(lambda c: c.update(evaluation_criteria=["Situation", "Task", "Action"]))
    model = StubModel(bad, json.dumps(output()))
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
    assert case["transcript"] in model.calls[0][1]
    if quality == "partial":
        assert result["follow_up_card"]["parent_card_id"] == fixture["card"]["card_id"]
        assert result["follow_up_card"]["card_id"] == "beh-0001-f1"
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
        {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": fixture["card"], "transcript": case["transcript"]},
        model=StubModel(json.dumps(case["model_output"])),
    )
    assert result["feedback_deferred"] is True


# Guardrail (spec 09 task 6)


def test_guardrail_checks_every_card_against_this_users_chunks(session, monkeypatch):
    stub = guardrail_stub.install(monkeypatch)
    out = generate(StubModel(json.dumps(output())))
    assert len(stub.calls) == len(out["cards"])
    # No grounding source is sent (see Specialist._blocked), so no chunk text, this user's or
    # anyone else's, leaves in the guardrail request.
    assert stub.grounding() == []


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
    assert guardrail_stub.GUARDRAIL_ID in caplog.text and "beh-0001" in caplog.text
    assert output()["cards"][0]["prompt_content"] not in caplog.text


def test_format_note_spells_out_star_and_the_competency_names():
    from agents.behavioral.agent import BehavioralSpecialist

    note = BehavioralSpecialist(None, ["Ownership", "Bias for action"]).format_notes()
    assert '"Situation: ..."' in note and '"Result: ..."' in note
    assert '"Ownership"' in note and '"Bias for action"' in note
    assert "exactly 5" in note
