"""Spec 09 task 1: GET /sessions lists the caller's sessions, newest first, summary fields only."""
import json

import pytest

from conftest import api_event
from ingestion import handlers, store


def list_for(user):
    out = handlers.list_sessions(api_event(user, {}), None)
    return out["statusCode"], json.loads(out["body"])


def seed(user, session_id, stamp, **extra):
    store.put_session(
        user,
        session_id,
        {"job_title": f"Role {session_id}", "company": "Acme", "mode": "learning", "last_active_at": stamp,
         "tab_status": {"technical": "ready"}, **extra},
    )


def test_sessions_come_back_newest_first(cloud):
    seed("user-a", "s1", "2026-01-01T10:00:00Z")
    seed("user-a", "s3", "2026-03-01T10:00:00Z")
    seed("user-a", "s2", "2026-02-01T10:00:00Z")
    status, body = list_for("user-a")
    assert status == 200
    assert [s["session_id"] for s in body["sessions"]] == ["s3", "s2", "s1"]


def test_only_summary_fields_are_returned(cloud):
    seed(
        "user-a", "s1", "2026-01-01T10:00:00Z",
        jd_s3_key="user-a/jd/s1/jd.txt", gap_analysis={"x": 1}, flashcards=[{"card_id": "c1"}], attempts={"a": {}},
        index_version=2, index_status="ready",
    )
    _, body = list_for("user-a")
    assert set(body["sessions"][0]) == {"session_id", "job_title", "company", "mode", "last_active_at", "tab_status"}
    assert body["sessions"][0]["tab_status"] == {"technical": "ready"}


def test_a_title_is_listed_when_set_and_absent_otherwise(cloud):
    seed("user-a", "s1", "2026-01-01T10:00:00Z", title="Acme loop")
    seed("user-a", "s2", "2026-01-02T10:00:00Z")
    _, body = list_for("user-a")
    by_id = {s["session_id"]: s for s in body["sessions"]}
    assert by_id["s1"]["title"] == "Acme loop" and "title" not in by_id["s2"]


def test_a_session_being_deleted_is_not_listed_and_cannot_be_indexed(cloud):
    from agents.shared import state

    seed("user-a", "s1", "2026-01-01T10:00:00Z")
    seed("user-a", "s2", "2026-01-02T10:00:00Z")
    state.use_tenant("user-a")
    assert state.mark_deleting("user-a", "s1")
    _, body = list_for("user-a")
    assert [s["session_id"] for s in body["sessions"]] == ["s2"]
    assert store.get_session("user-a", "s1") == {}
    with pytest.raises(Exception):
        store.set_session_status("user-a", "s1", "ready")
    assert "index_status" not in cloud["ddb"].Table("SessionState").get_item(Key={"user_id": "user-a", "session_id": "s1"})["Item"]


def test_other_users_sessions_are_absent(cloud):
    seed("user-a", "s1", "2026-01-01T10:00:00Z")
    seed("user-b", "b1", "2026-02-01T10:00:00Z")
    _, body = list_for("user-a")
    assert [s["session_id"] for s in body["sessions"]] == ["s1"]
    assert list_for("user-c")[1] == {"sessions": []}


def test_identity_comes_from_the_token_not_the_request(cloud):
    seed("user-a", "s1", "2026-01-01T10:00:00Z")
    seed("user-b", "b1", "2026-02-01T10:00:00Z")
    event = api_event("user-a", {"user_id": "user-b"})
    event["queryStringParameters"] = {"user_id": "user-b"}
    event["pathParameters"] = {"user_id": "user-b"}
    body = json.loads(handlers.list_sessions(event, None)["body"])
    assert [s["session_id"] for s in body["sessions"]] == ["s1"]


def test_store_requires_a_user_id(cloud):
    with pytest.raises(ValueError):
        store.list_sessions("")
