"""write_tab, mark_tab, invoke_agent and cross-user notification isolation (Req 5, 6, 9)."""
import json

import pytest

from agents.shared import state
from agents.stubs.specialists import COMPANY_BRIEF
from agents.shared.validate import SchemaError
from provisioning import handlers, notify

from .conftest import card, open_socket

ARNS = {"router": "arn:aws:bedrock-agentcore:us-east-1:111111111111:runtime/router-x"}


def ev(tab="technical", result=None, user="user-a"):
    return {"user_id": user, "session_id": "s1", "tab": tab, "result": result or {"cards": [card()]}}


def test_write_tab_persists_marks_ready_and_notifies(cloud):
    open_socket(cloud, "user-a", "a1")
    assert handlers.write_tab(ev(), None) == {"tab": "technical", "written": True}
    row = state.read_session("user-a", "s1")
    assert row["tab_status"]["technical"] == "ready"
    assert row["flashcards"][0]["tab"] == "technical"
    assert cloud["ws"].sent == [
        ("a1", {"type": "tab_progress", "session_id": "s1", "tab": "technical", "percent": 100, "step": "Ready"}),
        ("a1", {"type": "tab_ready", "session_id": "s1", "tab": "technical"}),
    ]


def test_retried_write_does_not_duplicate_cards_or_notify(cloud):
    open_socket(cloud, "user-a", "a1")
    handlers.write_tab(ev(), None)
    again = handlers.write_tab(ev(result={"cards": [card("tech-0002")]}), None)
    assert again["written"] is False
    assert [c["card_id"] for c in state.read_session("user-a", "s1")["flashcards"]] == ["tech-0001"]
    assert [m["type"] for _, m in cloud["ws"].sent] == ["tab_progress", "tab_ready"]


def test_invalid_cards_are_rejected_before_any_write(cloud):
    open_socket(cloud, "user-a", "a1")
    bad = card()
    del bad["hint"]
    with pytest.raises(SchemaError):
        handlers.write_tab(ev(result={"cards": [bad]}), None)
    with pytest.raises(SchemaError):
        handlers.write_tab({**ev(), "result": {}}, None)
    row = state.read_session("user-a", "s1")
    assert "flashcards" not in row and row["tab_status"] == {}
    assert cloud["ws"].sent == []


def test_company_tab_stores_the_brief_and_other_tabs_may_not(cloud):
    handlers.write_tab(ev("company", {"cards": [card("co-1", "company")], "company_brief": COMPANY_BRIEF}), None)
    assert state.read_session("user-a", "s1")["company_brief"] == COMPANY_BRIEF
    with pytest.raises(ValueError):
        handlers.write_tab(ev("technical", {"cards": [card()], "company_brief": COMPANY_BRIEF}), None)


@pytest.mark.parametrize(
    "brief",
    [
        {"mission": "x"},
        {**COMPANY_BRIEF, "recent_news": []},
        {**COMPANY_BRIEF, "mission": {"text": "x", "status": "sourced", "source": None, "date": None}},
    ],
)
def test_write_tab_rejects_a_malformed_company_brief(cloud, brief):
    with pytest.raises(ValueError, match="company_brief"):
        handlers.write_tab(ev("company", {"cards": [card("co-1", "company")], "company_brief": brief}), None)
    row = state.read_session("user-a", "s1")
    assert "company_brief" not in row and "flashcards" not in row


def test_write_needs_both_ids(cloud):
    for event in ({**ev(), "user_id": None}, {**ev(), "session_id": ""}):
        with pytest.raises(ValueError):
            handlers.write_tab(event, None)


def test_write_tab_only_reaches_the_callers_row(cloud):
    with pytest.raises(Exception):
        handlers.write_tab({**ev(user="user-a"), "session_id": "missing"}, None)
    handlers.write_tab(ev(user="user-a"), None)
    assert state.read_session("user-b", "s1")["tab_status"] == {}


def test_notification_failure_does_not_undo_the_write(cloud, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no endpoint")

    monkeypatch.setattr(notify, "push", broken)
    assert handlers.write_tab(ev(), None)["written"] is True
    assert state.read_session("user-a", "s1")["tab_status"]["technical"] == "ready"


def test_mark_tab_failed_sets_status_and_notifies(cloud):
    open_socket(cloud, "user-a", "a1")
    handlers.mark_tab({"user_id": "user-a", "session_id": "s1", "tab": "technical", "status": "failed"}, None)
    assert state.read_session("user-a", "s1")["tab_status"]["technical"] == "failed"
    assert cloud["ws"].sent == [("a1", {"type": "tab_failed", "session_id": "s1", "tab": "technical"})]


def test_mark_tab_provisioning_is_quiet_and_a_tabs_list_marks_all(cloud):
    open_socket(cloud, "user-a", "a1")
    base = {"user_id": "user-a", "session_id": "s1"}
    handlers.mark_tab({**base, "tab": "company", "status": "provisioning"}, None)
    assert cloud["ws"].sent == []
    handlers.mark_tab({**base, "tabs": ["technical", "behavioral", "experience", "company"], "status": "failed"}, None)
    assert set(state.read_session("user-a", "s1")["tab_status"].values()) == {"failed"}
    assert len(cloud["ws"].sent) == 4


def test_mark_tab_rejects_bad_status_and_tab(cloud):
    base = {"user_id": "user-a", "session_id": "s1"}
    with pytest.raises(ValueError):
        handlers.mark_tab({**base, "tab": "technical", "status": "ready"}, None)
    with pytest.raises(ValueError):
        handlers.mark_tab({**base, "tab": "other", "status": "failed"}, None)


def test_failed_tab_can_be_written_later(cloud):
    handlers.mark_tab({"user_id": "user-a", "session_id": "s1", "tab": "technical", "status": "failed"}, None)
    assert handlers.write_tab(ev(), None)["written"] is True
    assert state.read_session("user-a", "s1")["tab_status"]["technical"] == "ready"


# Cross-user notification isolation (Req 9)

def test_notification_for_a_never_reaches_b(cloud):
    open_socket(cloud, "user-a", "a1")
    open_socket(cloud, "user-b", "b1")
    handlers.write_tab(ev(user="user-a"), None)
    assert [c for c, _ in cloud["ws"].sent] == ["a1", "a1"]
    handlers.mark_tab({"user_id": "user-b", "session_id": "s1", "tab": "company", "status": "failed"}, None)
    assert [c for c, _ in cloud["ws"].sent] == ["a1", "a1", "b1"]


def test_user_with_no_socket_gets_nothing(cloud):
    open_socket(cloud, "user-b", "b1")
    assert notify.push("user-a", "tab_ready", {}) == 0
    assert cloud["ws"].sent == []


def test_push_without_user_id_raises(cloud):
    for bad in ("", None, "  "):
        with pytest.raises(ValueError):
            notify.push(bad, "tab_ready")


def test_gone_socket_is_deleted_and_the_rest_still_get_the_event(cloud):
    for conn in ("a1", "a2", "a3"):
        open_socket(cloud, "user-a", conn)
    cloud["ws"].gone.add("a1")
    cloud["ws"].broken.add("a2")
    assert notify.push("user-a", "tab_ready", {"tab": "technical"}) == 1
    left = {i["connection_id"] for i in cloud["connections"].scan()["Items"]}
    assert left == {"a2", "a3"}
    assert [c for c, _ in cloud["ws"].sent] == ["a3"]


# invoke_agent

@pytest.fixture
def arns(monkeypatch):
    monkeypatch.setenv("AGENT_RUNTIME_ARNS", json.dumps(ARNS))


def call(agent="router", payload=None):
    return {"agent": agent, "payload": payload or {"user_id": "user-a", "session_id": "s1", "action": "assign"}}


def test_invoke_agent_calls_the_runtime_with_a_user_scoped_session(cloud, arns):
    cloud["agentcore"].reply = {"brief": {"tab": "technical"}}
    assert handlers.invoke_agent(call(), None) == {"brief": {"tab": "technical"}}
    sent = cloud["agentcore"].calls[0]
    assert sent["agentRuntimeArn"] == ARNS["router"]
    assert json.loads(sent["payload"])["user_id"] == "user-a"
    assert len(sent["runtimeSessionId"]) >= 33
    handlers.invoke_agent(call(payload={"user_id": "user-b", "session_id": "s1"}), None)
    assert cloud["agentcore"].calls[1]["runtimeSessionId"] != sent["runtimeSessionId"]


def test_parallel_router_calls_for_different_tabs_use_different_sessions(cloud, arns):
    # ProvisionSession assigns all four tabs through the Router at the same moment.
    # One shared AgentCore session made the second call fail with a conflict.
    base = {"user_id": "user-a", "session_id": "s1", "action": "assign"}
    for tab in ("technical", "behavioral", "experience", "company"):
        handlers.invoke_agent(call(payload={**base, "tab": tab}), None)
    sessions = {c["runtimeSessionId"] for c in cloud["agentcore"].calls}
    assert len(sessions) == 4


def test_evaluations_of_different_cards_use_different_sessions(cloud, arns):
    base = {"user_id": "user-a", "session_id": "s1", "action": "evaluate", "transcript": "x"}
    handlers.invoke_agent(call("router", {**base, "card": {"card_id": "tech-0001"}}), None)
    handlers.invoke_agent(call("router", {**base, "card": {"card_id": "tech-0002"}}), None)
    first, second = (c["runtimeSessionId"] for c in cloud["agentcore"].calls)
    assert first != second


def test_same_work_reuses_its_session(cloud, arns):
    payload = {"user_id": "user-a", "session_id": "s1", "action": "assign", "tab": "technical"}
    handlers.invoke_agent(call(payload=payload), None)
    handlers.invoke_agent(call(payload=dict(payload)), None)
    first, second = (c["runtimeSessionId"] for c in cloud["agentcore"].calls)
    assert first == second


def test_busy_session_is_retried(cloud, arns, monkeypatch):
    monkeypatch.setattr(handlers.time, "sleep", lambda s: None)
    cloud["agentcore"].conflicts = 2
    cloud["agentcore"].reply = {"brief": {"tab": "company"}}
    assert handlers.invoke_agent(call(), None) == {"brief": {"tab": "company"}}
    assert len(cloud["agentcore"].calls) == 3


def test_busy_session_gives_up_after_the_last_retry(cloud, arns, monkeypatch):
    monkeypatch.setattr(handlers.time, "sleep", lambda s: None)
    cloud["agentcore"].conflicts = len(handlers.CONFLICT_RETRY_DELAYS) + 1
    with pytest.raises(cloud["agentcore"].exceptions.RetryableConflictException):
        handlers.invoke_agent(call(), None)
    assert len(cloud["agentcore"].calls) == len(handlers.CONFLICT_RETRY_DELAYS) + 1


def test_invoke_agent_reads_a_json_string_reply(cloud, arns):
    cloud["agentcore"].reply = json.dumps({"ok": True})
    assert handlers.invoke_agent(call(), None) == {"ok": True}


def test_agent_missing_from_the_map_is_not_deployed(cloud, arns):
    with pytest.raises(handlers.AgentNotDeployed):
        handlers.invoke_agent(call("technical"), None)
    assert cloud["agentcore"].calls == []


def test_error_payload_raises_agent_error(cloud, arns):
    cloud["agentcore"].reply = {"error": "brief not ready", "not_ready": True}
    with pytest.raises(handlers.AgentError):
        handlers.invoke_agent(call(), None)


def test_invoke_agent_needs_scope_in_the_payload(cloud, arns):
    with pytest.raises(ValueError):
        handlers.invoke_agent(call(payload={"session_id": "s1"}), None)
