"""Spec 09 tasks 3 and 4: POST /sessions/{id}/index-refresh and pending_index_version (Req 4, 5, 6)."""
import base64
import json
from conftest import Ctx, api_event, s3_event
from fixtures.builders import read
from ingestion import handlers, store

CARDS = [{"card_id": "tech-0001", "prompt_content": "Explain consistent hashing.", "status": "cleared"}]


def seed_session(user, session_id, version, **extra):
    store.put_session(
        user,
        session_id,
        {"job_title": "Engineer", "company": "Acme", "mode": "learning", "last_active_at": "2026-01-01T10:00:00Z",
         "tab_status": {"technical": "ready"}, "index_version": version, "flashcards": CARDS, **extra},
    )


def ready_version(user, version):
    store.set_resume_status(user, version, "indexing")
    store.mark_resume_ready(user, version)


def refresh(user, session_id):
    event = api_event(user, {})
    event["body"] = None
    event["pathParameters"] = {"id": session_id}
    out = handlers.index_refresh(event, None)
    return out["statusCode"], json.loads(out["body"])


def index_new_resume(cloud, user):
    body = {"filename": "cv.txt", "content_base64": base64.b64encode(read("resume_basic.txt").encode()).decode()}
    version = json.loads(handlers.resume_upload(api_event(user, body), None)["body"])["resume_version"]
    handlers.index_document(s3_event(f"{user}/resume/v{version}/cv.txt"), Ctx())
    return version


def test_accept_moves_to_the_newest_ready_version_and_keeps_cards(cloud):
    ready_version("user-a", 1)
    ready_version("user-a", 2)
    seed_session("user-a", "s1", 1, pending_index_version=2)
    status, body = refresh("user-a", "s1")
    assert (status, body) == (200, {"session_id": "s1", "index_version": 2})
    session = store.get_session("user-a", "s1")
    assert session["index_version"] == 2
    assert "pending_index_version" not in session
    assert session["flashcards"] == CARDS


def test_decline_changes_nothing(cloud):
    # Declining is client side only: no call is made, so the stored session is untouched.
    ready_version("user-a", 2)
    seed_session("user-a", "s1", 1, pending_index_version=2)
    session = store.get_session("user-a", "s1")
    assert (session["index_version"], session["pending_index_version"]) == (1, 2)
    listed = store.list_sessions("user-a")
    assert listed[0]["pending_index_version"] == 2


def test_offline_user_gets_pending_on_older_sessions(cloud):
    seed_session("user-a", "old", 0)
    version = index_new_resume(cloud, "user-a")
    assert cloud["ws"].sent == []
    assert store.get_session("user-a", "old")["pending_index_version"] == version
    listed = json.loads(handlers.list_sessions(api_event("user-a", {}), None)["body"])
    assert listed["sessions"][0]["pending_index_version"] == version


def test_online_user_gets_the_event_and_pending_stays_for_a_decline(cloud):
    # Req 5: a declined refresh is asked again at the next open, so pending is kept even when the event lands.
    seed_session("user-a", "old", 0)
    cloud["ddb"].Table("Connections").put_item(Item={"connection_id": "c1", "user_id": "user-a"})
    version = index_new_resume(cloud, "user-a")
    assert cloud["ws"].sent == [("c1", {"type": "reindex_ready", "version": version})]
    assert store.get_session("user-a", "old")["pending_index_version"] == version


def test_sessions_already_on_the_version_are_not_flagged(cloud):
    seed_session("user-a", "current", 1)
    assert store.set_pending_index_version("user-a", 1) == 0
    assert "pending_index_version" not in store.get_session("user-a", "current")
    assert store.set_pending_index_version("user-a", 2) == 1
    assert store.set_pending_index_version("user-a", 2) == 0  # already flagged
    assert store.get_session("user-a", "current")["pending_index_version"] == 2


def test_equal_version_is_rejected_by_the_condition(cloud):
    ready_version("user-a", 2)
    seed_session("user-a", "s1", 2)
    status, body = refresh("user-a", "s1")
    assert status == 409 and body["error"]
    assert store.get_session("user-a", "s1")["index_version"] == 2


def test_older_newest_version_is_rejected(cloud):
    ready_version("user-a", 1)
    seed_session("user-a", "s1", 3)
    status, _ = refresh("user-a", "s1")
    assert status == 409
    assert store.get_session("user-a", "s1")["index_version"] == 3


def test_not_ready_version_is_rejected(cloud):
    ready_version("user-a", 1)
    store.set_resume_status("user-a", 2, "indexing")
    # Force the active version to one that has not finished, to prove readiness is checked.
    cloud["ddb"].Table("UserProfile").update_item(
        Key={"user_id": "user-a"}, UpdateExpression="SET indexed_version = :v", ExpressionAttributeValues={":v": 2}
    )
    seed_session("user-a", "s1", 1)
    status, _ = refresh("user-a", "s1")
    assert status == 409
    assert store.get_session("user-a", "s1")["index_version"] == 1


def test_another_users_session_is_404(cloud):
    ready_version("user-a", 2)
    ready_version("user-b", 2)
    seed_session("user-b", "s1", 1)
    status, _ = refresh("user-a", "s1")
    assert status == 404
    assert store.get_session("user-b", "s1")["index_version"] == 1


def test_bad_session_id_is_404(cloud):
    status, _ = refresh("user-a", "../x")
    assert status == 404
