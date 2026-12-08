"""Spec 04 task 3: Router prompt, scoping and tools."""
import inspect
import json
import re
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from agents.router import agent
from agents.router.tools import Context, RouterTools, SessionNotFound
from agents.shared import state

ROOT = Path(__file__).resolve().parents[3]


def test_prompt_matches_steering_file():
    steering = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    section = steering.split("### 3.2 Router")[1].split("### 3.3")[0]
    steering_prompt = re.search(r"```text\n(.*?)\n```", section, re.S).group(1)
    assert (ROOT / "agents/router/prompt.txt").read_text().rstrip("\n") == steering_prompt
    assert agent.PROMPT.rstrip("\n") == steering_prompt


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("SESSION_TABLE", "SessionState")
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    state._resource.cache_clear()
    with mock_aws():
        t = boto3.resource("dynamodb").create_table(
            TableName="SessionState",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": "S"}, {"AttributeName": "session_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        t.put_item(Item={
            "user_id": "user-a", "session_id": "s1", "mode": "learning", "tab_status": {},
            "gap_analysis": {"critical_gaps": [{"skill": "Kafka", "importance": "required", "source": "j1"}],
                             "verification_points": [], "competencies": [], "company": "Acme"},
            "topic_coverage": {"kafka": {"status": "covered", "agent": "technical"}},
            "flashcards": [{"card_id": "t1", "prompt_content": "SECRET-CARD-TEXT"}],
            "streak": {"technical": 1},
        })
        t.put_item(Item={"user_id": "user-b", "session_id": "s1", "mode": "grill", "gap_analysis": {"company": "OtherCo"}})
        yield t
    state._resource.cache_clear()


@pytest.mark.parametrize("user_id,session_id", [("", "s1"), ("user-a", ""), (None, "s1"), ("user-a", None), (" ", "s1")])
def test_context_rejects_missing_ids(user_id, session_id):
    with pytest.raises(ValueError):
        Context(user_id, session_id)


def test_tool_methods_take_no_ids():
    for name in ("read_session", "build_brief", "set_mode", "next_difficulty"):
        params = inspect.signature(getattr(RouterTools, name)).parameters
        assert "user_id" not in params and "session_id" not in params


def test_tools_stay_inside_their_session(table):
    a = RouterTools(Context("user-a", "s1"))
    assert a.build_brief("company")["company"] == "Acme"
    b = RouterTools(Context("user-b", "s1"))
    assert b.build_brief("company")["company"] == "OtherCo"
    assert b.build_brief("company")["mode"] == "grill"


def test_missing_session(table):
    with pytest.raises(SessionNotFound):
        RouterTools(Context("user-a", "nope")).read_session()
    assert "not found" in agent.handler({"user_id": "user-a", "session_id": "nope", "action": "read_session"})["error"]


def test_outputs_never_contain_card_text(table):
    t = RouterTools(Context("user-a", "s1"))
    outputs = [t.read_session(), t.build_brief("technical"), t.build_brief("company"), t.next_difficulty("technical", "cleared")]
    for out in outputs:
        assert "prompt_content" not in json.dumps(out)
        assert "SECRET-CARD-TEXT" not in json.dumps(out)


def test_every_read_passes_both_ids(table, monkeypatch):
    calls = []
    real = state.read_session

    def spy(user_id, session_id):
        calls.append((user_id, session_id))
        return real(user_id, session_id)

    monkeypatch.setattr(state, "read_session", spy)
    t = RouterTools(Context("user-a", "s1"))
    t.read_session()
    t.build_brief("technical")
    t.next_difficulty("technical", "cleared")
    assert calls and set(calls) == {("user-a", "s1")}


def test_topic_coverage_is_read_before_each_assignment(table, monkeypatch):
    calls = []
    real = state.read_topic_coverage
    monkeypatch.setattr(state, "read_topic_coverage", lambda u, s: calls.append((u, s)) or real(u, s))
    t = RouterTools(Context("user-a", "s1"))
    t.build_brief("technical")
    t.build_brief("experience")
    assert calls == [("user-a", "s1")] * 2
    assert t.build_brief("technical")["covered_topics"] == ["kafka"]


def test_next_difficulty_uses_the_stored_streak(table):
    t = RouterTools(Context("user-a", "s1"))
    assert t.next_difficulty("technical", "cleared") == {"difficulty": "advanced", "streak": 0}
    assert t.next_difficulty("technical", "failed") == {"difficulty": "intermediate", "streak": -1}
    with pytest.raises(ValueError):
        t.next_difficulty("grading", "cleared")


def test_set_mode_only_touches_own_row(table):
    RouterTools(Context("user-a", "s1")).set_mode("grill")
    assert state.read_session("user-a", "s1")["mode"] == "grill"
    assert state.read_session("user-b", "s1")["mode"] == "grill"
    RouterTools(Context("user-b", "s1")).set_mode("learning")
    assert state.read_session("user-a", "s1")["mode"] == "grill"


def test_handler_actions(table):
    base = {"user_id": "user-a", "session_id": "s1"}
    assert agent.handler({**base, "action": "assign", "tab": "technical"})["brief"]["critical_gaps"][0]["skill"] == "Kafka"
    assert agent.handler({**base, "action": "set_mode", "mode": "grill"}) == {"mode": "grill"}
    assert agent.handler({**base, "action": "next_difficulty", "tab": "technical", "outcome": "failed"})["streak"] == -1
    assert "flashcards" not in agent.handler({**base, "action": "read_session"})["session"]


def test_handler_errors(table):
    base = {"user_id": "user-a", "session_id": "s1"}
    assert "required" in agent.handler({"session_id": "s1", "action": "assign"})["error"]
    assert "required" in agent.handler({"user_id": "user-a", "action": "assign"})["error"]
    assert "unknown action" in agent.handler({**base, "action": "boom"})["error"]
    assert "missing field" in agent.handler({**base, "action": "assign"})["error"]
    assert "unknown tab" in agent.handler({**base, "action": "assign", "tab": "grading"})["error"]
    assert "unknown mode" in agent.handler({**base, "action": "set_mode", "mode": "easy"})["error"]


def test_behavioral_not_ready_is_reported(table):
    out = agent.handler({"user_id": "user-a", "session_id": "s1", "action": "assign", "tab": "behavioral"})
    assert out["not_ready"] is True


def test_behavioral_brief_is_missing_not_blocked_when_company_tab_failed(table):
    table.update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET tab_status = :t",
        ExpressionAttributeValues={":t": {"company": "failed"}},
    )
    out = agent.handler({"user_id": "user-a", "session_id": "s1", "action": "assign", "tab": "behavioral"})
    assert out["brief"]["company_brief_missing"] is True
    assert out["brief"]["company_brief"] is None
