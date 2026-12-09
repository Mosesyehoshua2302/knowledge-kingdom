"""Notifications go to the sockets of the user named in the event and nobody else."""
import json

import pytest

from grading import handlers as grading
from grading.tests.helpers import grade
from ingestion import notify as ingestion_notify
from provisioning import notify as prov_notify
from voice import handlers as voice
from voice.tests.helpers import card as voice_card

from .conftest import A, B, SA, SB, Gone


@pytest.fixture
def sockets(world):
    """Two sockets each, so a leak to the wrong user cannot hide behind a single connection."""
    table = world["ddb"].Table("Connections")
    for user in (A, B):
        table.put_item(Item={"connection_id": f"{user}-c2", "user_id": user})
    return world


def _to(world, user):
    return [msg for conn, msg in world["ws"].sent if conn.startswith(user)]


def _reached(world):
    return sorted({conn for conn, _ in world["ws"].sent})


@pytest.mark.parametrize("push", [ingestion_notify.push, prov_notify.push, prov_notify.push_quietly], ids=["ingestion", "provisioning", "quiet"])
def test_push_reaches_only_the_named_user(sockets, push):
    assert push(A, "tab_ready", {"session_id": SA}) == 2
    assert _reached(sockets) == [f"{A}-c1", f"{A}-c2"]
    assert _to(sockets, B) == []


@pytest.mark.parametrize("push", [ingestion_notify.push, prov_notify.push], ids=["ingestion", "provisioning"])
def test_a_session_id_does_not_pick_the_audience(sockets, push):
    """B's push that names A's session still goes to B's sockets only."""
    push(B, "tab_ready", {"session_id": SA})
    assert _reached(sockets) == [f"{B}-c1", f"{B}-c2"]
    assert _to(sockets, A) == []


@pytest.mark.parametrize("push", [ingestion_notify.push, prov_notify.push], ids=["ingestion", "provisioning"])
@pytest.mark.parametrize("user", [None, "", "  "])
def test_push_needs_a_user(sockets, push, user):
    with pytest.raises((ValueError, TypeError)):
        push(user, "tab_ready", {})
    assert sockets["ws"].sent == []


def test_a_user_with_no_sockets_gets_nothing_and_others_hear_nothing(world):
    assert prov_notify.push("user-c", "tab_ready", {"session_id": SA}) == 0
    assert world["ws"].sent == []


def test_a_gone_socket_is_removed_without_touching_the_other_users(sockets, monkeypatch):
    class Client:
        exceptions = type("E", (), {"GoneException": Gone})

        def __init__(self):
            self.sent = []

        def post_to_connection(self, ConnectionId, Data):
            if ConnectionId == f"{A}-c1":
                raise Gone()
            self.sent.append(ConnectionId)

    client = Client()
    monkeypatch.setattr("provisioning.aws.ws_client", lambda endpoint: client)
    assert prov_notify.push(A, "tab_ready", {}) == 1
    table = sockets["ddb"].Table("Connections")
    assert "Item" not in table.get_item(Key={"connection_id": f"{A}-c1"})
    for kept in (f"{A}-c2", f"{B}-c1", f"{B}-c2"):
        assert "Item" in table.get_item(Key={"connection_id": kept})
    assert client.sent == [f"{A}-c2"]


def _attempt(world, user, session):
    table = world["ddb"].Table("SessionState")
    table.update_item(
        Key={"user_id": user, "session_id": session},
        UpdateExpression="SET attempts = :a, flashcards = :f",
        ExpressionAttributeValues={
            ":a": {"att1": {"card_id": "exp-0001", "status": "applied", "evaluation": {
                "card_id": "exp-0001", "criteria_met": ["a"], "criteria_missed": [], "outcome": "cleared", "score": 90,
                "feedback": f"Private feedback for {user}.", "feedback_deferred": False, "follow_up_card": None, "topics_covered": [],
            }}},
            ":f": [voice_card("exp-0001")],
        },
    )


def test_evaluation_ready_goes_to_the_owner_only(sockets, monkeypatch):
    monkeypatch.setattr("voice.tts.feedback_audio_url", lambda *a, **k: "https://example.com/f.mp3")
    _attempt(sockets, A, SA)
    voice.notify_result({"user_id": A, "session_id": SA, "attempt_id": "att1"})
    sent = _to(sockets, A)
    assert len(sent) == 2 and {m["type"] for m in sent} == {"evaluation_ready"}
    assert _to(sockets, B) == []


def test_evaluation_ready_for_another_users_session_reaches_nobody_else(sockets, monkeypatch):
    """B names A's session. B has no such session, so there is no stored feedback to send, and A hears nothing."""
    monkeypatch.setattr("voice.tts.feedback_audio_url", lambda *a, **k: "https://example.com/f.mp3")
    _attempt(sockets, A, SA)
    try:
        voice.notify_result({"user_id": B, "session_id": SA, "attempt_id": "att1"})
    except Exception:
        pass
    assert _to(sockets, A) == []
    assert "Private feedback for user-a" not in json.dumps(sockets["ws"].sent)


def _graded_event(user, session):
    return {"user_id": user, "session_id": session, "graded_at": "2026-03-01T00:00:00Z", "result": {"grade": grade(session)}}


def test_grading_complete_goes_to_the_owner_with_only_their_trend(sockets):
    grading.write_grade(_graded_event(A, SA))
    sent = _to(sockets, A)
    assert len(sent) == 2 and sent[0]["type"] == "grading_complete" and sent[0]["status"] == "complete"
    assert all(p["session_id"] == SA for p in sent[0]["trend"])
    assert _to(sockets, B) == []
    assert "user_id" not in sent[0]["grade"]


def test_grading_for_b_never_reaches_a_even_with_a_forged_session(sockets):
    grading.write_grade(_graded_event(B, SA))
    assert _to(sockets, A) == []
    assert len(_to(sockets, B)) == 2
    rows = sockets["ddb"].Table("GradingHistory").scan()["Items"]
    assert {r["user_id"] for r in rows if r["graded_at"] == "2026-03-01T00:00:00Z"} == {B}


def test_failed_grade_message_goes_to_the_owner_only(sockets):
    grading.fail_grade({"user_id": A, "session_id": SA, "graded_at": "2026-03-01T00:00:00Z"})
    assert len(_to(sockets, A)) == 2 and _to(sockets, B) == []
