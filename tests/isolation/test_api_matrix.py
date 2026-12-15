"""Every REST route, for the owner, for someone else, and with no sign-in.

The route list comes from infra/stacks/api.py, so a new route fails here until it is added to HANDLERS.
"""
import ast
import base64
import json
import re
from pathlib import Path

import pytest

from deletion import handlers as deletion
from grading import handlers as grading
from ingestion import handlers as ingestion
from provisioning import handlers as provisioning
from voice import handlers as voice

from .conftest import A, B, SA, SB, event, snapshot

ROOT = Path(__file__).resolve().parents[2]
RESUME = {"filename": "cv.txt", "content_base64": base64.b64encode(b"Experience\nBuilt things at Acme.").decode()}
JD = {"jd_text": "Backend Engineer\nAcme\n\nRequirements\n- Python\n- AWS"}
AUDIO = {"content_type": "audio/webm", "size_bytes": 1000, "duration_seconds": 5}

# (method, path) -> (handler, path parameters, body, status for the owner)
HANDLERS = {
    ("POST", "profile/resume"): (ingestion.resume_upload, {}, RESUME, 202),
    ("DELETE", "profile"): (deletion.start_deletion, {}, None, 202),
    ("POST", "sessions"): (ingestion.create_session, {}, JD, 202),
    ("GET", "sessions"): (ingestion.list_sessions, {}, None, 200),
    ("PATCH", "sessions/{id}"): (provisioning.patch_session, {"id": "{sid}"}, {"mode": "grill"}, 200),
    ("GET", "sessions/{id}/focus"): (provisioning.get_focus, {"id": "{sid}"}, None, 200),
    ("DELETE", "sessions/{id}"): (deletion.start_session_deletion, {"id": "{sid}"}, None, 202),
    ("GET", "sessions/{id}/tabs/{tab}/cards"): (voice.list_cards, {"id": "{sid}", "tab": "experience"}, None, 200),
    ("POST", "sessions/{id}/cards/{card_id}/answer"): (voice.submit_answer, {"id": "{sid}", "card_id": "tech-0001"}, AUDIO, 201),
    ("POST", "sessions/{id}/cards/{card_id}/hint"): (voice.request_hint, {"id": "{sid}", "card_id": "tech-0001"}, None, 200),
    ("POST", "sessions/{id}/tabs/{tab}/retry"): (provisioning.retry_tab_route, {"id": "{sid}", "tab": "technical"}, None, 202),
    ("POST", "sessions/{id}/tabs/{tab}/submit"): (voice.submit_tab, {"id": "{sid}", "tab": "experience"}, None, 200),
    ("POST", "sessions/{id}/index-refresh"): (ingestion.index_refresh, {"id": "{sid}"}, None, 200),
    ("POST", "sessions/{id}/grade"): (grading.start_grade, {"id": "{sid}"}, None, 202),
    ("GET", "sessions/{id}/grades"): (grading.list_grades, {"id": "{sid}"}, None, 200),
}
SESSION_ROUTES = [k for k, v in HANDLERS.items() if "id" in v[1]]


def _api_routes():
    tree = ast.parse((ROOT / "infra/stacks/api.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ROUTES" for t in node.targets):
            return [tuple(r) for r in ast.literal_eval(node.value)]
    raise AssertionError("ROUTES not found in infra/stacks/api.py")


def _steering_routes():
    text = (ROOT / ".kiro/steering/tech.md").read_text()
    return re.findall(r"^\| (GET|POST|PATCH|PUT|DELETE) \| /(\S+) \|", text, re.M)


def _call(route, user, sid, extra_path=None, extra_body=None):
    fn, path, body, _ = HANDLERS[route]
    path = {k: v.replace("{sid}", sid) for k, v in path.items()}
    path.update(extra_path or {})
    if extra_body is not None:
        body = {**(body or {}), **extra_body}
    return fn(event(user, path or None, body), None)


def _id(route):
    return f"{route[0]} {route[1]}"


def test_every_api_route_is_covered():
    assert sorted(_api_routes()) == sorted(HANDLERS)


def test_api_routes_match_the_steering_contract():
    assert sorted(_api_routes()) == sorted(_steering_routes())


@pytest.mark.parametrize("route", list(HANDLERS), ids=_id)
def test_owner_gets_success(world, route):
    got = _call(route, A, SA)
    assert got["statusCode"] == HANDLERS[route][3], got["body"]


@pytest.mark.parametrize("route", SESSION_ROUTES, ids=_id)
def test_other_users_session_is_404_and_untouched(world, route):
    before_a, before_b = snapshot(world, A), snapshot(world, B)
    started = len(world["sfn"].started)
    got = _call(route, B, SA)
    assert got["statusCode"] == 404, got["body"]
    assert "alpha" not in got["body"] and "Secret question" not in got["body"]
    assert snapshot(world, A) == before_a
    assert snapshot(world, B) == before_b
    assert len(world["sfn"].started) == started


@pytest.mark.parametrize("route", list(HANDLERS), ids=_id)
@pytest.mark.parametrize("claims", [{}, {"sub": ""}, None], ids=["empty-claims", "empty-sub", "no-context"])
def test_missing_sign_in_is_401(world, route, claims):
    fn, path, body, _ = HANDLERS[route]
    path = {k: v.replace("{sid}", SA) for k, v in path.items()}
    ev = event(None, path or None, body, claims=False)
    if claims is not None:
        ev["requestContext"] = {"authorizer": {"claims": claims}}
    before = snapshot(world, A)
    assert fn(ev, None)["statusCode"] == 401
    assert snapshot(world, A) == before
    assert not world["sfn"].started


@pytest.mark.parametrize("route", list(HANDLERS), ids=_id)
def test_forged_ids_in_path_or_body_are_ignored(world, route):
    """The caller is the token. A user_id or session_id in the path or body changes nothing."""
    before_b = snapshot(world, B)
    got = _call(route, A, SA, {"user_id": B, "session_id": SB}, {"user_id": B, "session_id": SB, "sub": B})
    assert got["statusCode"] == HANDLERS[route][3], got["body"]
    assert snapshot(world, B) == before_b
    for call in world["sfn"].started:
        assert call["input"].get("user_id") == A
        assert call["input"].get("session_id", SA) == SA


@pytest.mark.parametrize("route", SESSION_ROUTES, ids=_id)
def test_forged_user_id_cannot_reach_another_session(world, route):
    """B names A's user_id in the body and path. Still B's identity, so still 404."""
    before_a = snapshot(world, A)
    got = _call(route, B, SA, {"user_id": A}, {"user_id": A, "session_id": SA})
    assert got["statusCode"] == 404
    assert snapshot(world, A) == before_a


def test_session_list_holds_only_the_callers_sessions(world):
    body = json.loads(_call(("GET", "sessions"), A, SA)["body"])
    assert [s["session_id"] for s in body["sessions"]] == [SA]
    assert "bravo" not in json.dumps(body)


def test_grades_hold_only_the_callers_rows(world):
    body = json.loads(_call(("GET", "sessions/{id}/grades"), A, SA)["body"])
    assert body["grades"] and all(g["session_id"] == SA for g in body["grades"])
    assert all(p["session_id"] == SA for p in body["trend"])


def test_delete_starts_a_run_for_the_token_user_only(world):
    _call(("DELETE", "profile"), A, SA, extra_body={"user_id": B})
    assert [c["input"] for c in world["sfn"].started] == [{"user_id": A}]


def test_created_session_belongs_to_the_caller(world):
    got = _call(("POST", "sessions"), A, SA, extra_body={"user_id": B})
    sid = json.loads(got["body"])["session_id"]
    table = world["ddb"].Table("SessionState")
    assert table.get_item(Key={"user_id": A, "session_id": sid}).get("Item")
    assert not table.get_item(Key={"user_id": B, "session_id": sid}).get("Item")


def test_resume_lands_under_the_callers_prefix(world):
    _call(("POST", "profile/resume"), A, SA, extra_body={"user_id": B})
    keys = [o["Key"] for o in world["s3"].list_objects_v2(Bucket="docs-test").get("Contents", [])]
    assert any(k.startswith(f"{A}/resume/v3/") for k in keys)
    assert not any(k.startswith(f"{B}/resume/v3/") for k in keys)


def _stall_company(world, user, sid):
    """Company has no status and the JD is indexed long ago: the tab is stalled."""
    world["ddb"].Table("SessionState").update_item(
        Key={"user_id": user, "session_id": sid},
        UpdateExpression="SET index_status = :r",
        ExpressionAttributeValues={":r": "ready"},
    )


def test_owner_can_retry_a_stalled_tab(world):
    _stall_company(world, A, SA)
    got = _call(("POST", "sessions/{id}/tabs/{tab}/retry"), A, SA, {"tab": "company"})
    assert got["statusCode"] == 202, got["body"]
    # Company and Behavioral are both checked, each against the session's own execution name only.
    assert set(world["sfn"].described) == {f"arn:aws:states:us-east-1:111111111111:execution:test-ProvisionSession:{SA}"}
    assert [c["input"]["user_id"] for c in world["sfn"].started] == [A]


def test_another_users_stalled_tab_is_404_and_untouched(world):
    _stall_company(world, A, SA)
    before = snapshot(world, A)
    got = _call(("POST", "sessions/{id}/tabs/{tab}/retry"), B, SA, {"tab": "company"}, {"user_id": A})
    assert got["statusCode"] == 404
    assert snapshot(world, A) == before
    assert world["sfn"].started == [] and world["sfn"].described == []


def test_cards_route_progress_is_the_callers_own(world):
    world["ddb"].Table("SessionState").update_item(
        Key={"user_id": B, "session_id": SB},
        UpdateExpression="SET tab_progress = :p",
        ExpressionAttributeValues={":p": {"company": {"percent": 85, "step": "Checking your questions", "updated_at": "2026-01-01T00:00:00Z"}}},
    )
    mine = json.loads(_call(("GET", "sessions/{id}/tabs/{tab}/cards"), A, SA, {"tab": "company"})["body"])
    assert mine["progress"]["percent"] == 0
    assert _call(("GET", "sessions/{id}/tabs/{tab}/cards"), A, SB, {"tab": "company"})["statusCode"] == 404


# Rename and delete a session


def test_rename_own_session_other_users_is_404_and_no_sign_in_is_401(world):
    before_a, before_b = snapshot(world, A), snapshot(world, B)
    got = _call(("PATCH", "sessions/{id}"), A, SA, extra_body={"mode": None, "title": "Acme loop"})
    assert got["statusCode"] == 200 and json.loads(got["body"])["title"] == "Acme loop"
    stored = world["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": SA})["Item"]
    assert stored["title"] == "Acme loop" and stored["mode"] == "learning"
    after_a = snapshot(world, A)
    other = _call(("PATCH", "sessions/{id}"), B, SA, extra_body={"mode": None, "title": "Mine now", "user_id": A})
    assert other["statusCode"] == 404 and "alpha" not in other["body"]
    assert snapshot(world, A) == after_a
    assert snapshot(world, B) == before_b
    ev = event(None, {"id": SA}, {"title": "x"}, claims=False)
    assert provisioning.patch_session(ev, None)["statusCode"] == 401
    assert snapshot(world, A) == after_a


def test_delete_session_flags_only_the_callers_session_and_starts_one_run(world):
    got = _call(("DELETE", "sessions/{id}"), A, SA, extra_body={"user_id": B, "session_id": SB})
    assert got["statusCode"] == 202 and json.loads(got["body"]) == {"session_id": SA, "status": "deleting"}
    assert [c["input"] for c in world["sfn"].started] == [{"user_id": A, "session_id": SA}]
    table = world["ddb"].Table("SessionState")
    assert table.get_item(Key={"user_id": A, "session_id": SA})["Item"]["deleting"]
    assert "deleting" not in table.get_item(Key={"user_id": B, "session_id": SB})["Item"]


def test_a_deleting_session_is_404_on_every_session_route_and_missing_from_the_list(world):
    assert _call(("DELETE", "sessions/{id}"), A, SA)["statusCode"] == 202
    for route in SESSION_ROUTES:
        if route == ("DELETE", "sessions/{id}"):
            continue
        extra = None
        got = _call(route, A, SA, extra)
        assert got["statusCode"] == 404, (route, got["body"])
    assert json.loads(_call(("GET", "sessions"), A, SA)["body"]) == {"sessions": []}
    # The repeat is the same 202, not a 404.
    assert _call(("DELETE", "sessions/{id}"), A, SA)["statusCode"] == 202


# Focus pick on PATCH, and the focus route


def _wait_for_focus(world, user, sid, token, label):
    """The session is waiting for the pick, with one topic per tab and a stored task token."""
    topics = {
        tab: [{"topic_id": f"{tab[:3]}-{label}", "label": f"{label} {tab}", "kind": "gap", "critical": True, "sources": [f"jd:{sid}:requirements:1"]}]
        for tab in ("technical", "behavioral", "experience")
    }
    world["ddb"].Table("SessionState").update_item(
        Key={"user_id": user, "session_id": sid},
        UpdateExpression="SET focus_topics = :t, focus_task_token = :k, tab_status = :s",
        ExpressionAttributeValues={
            ":t": topics,
            ":k": token,
            ":s": {"technical": "awaiting_focus", "behavioral": "awaiting_focus", "experience": "awaiting_focus"},
        },
    )
    return topics


PICK = {"focus": {"technical": {"topic_ids": ["tec-alpha"], "count": 12}}}


def test_owner_pick_saves_on_the_row_and_releases_only_their_own_token(world):
    _wait_for_focus(world, A, SA, "token-a", "alpha")
    _wait_for_focus(world, B, SB, "token-b", "bravo")
    before_b = snapshot(world, B)
    got = _call(("PATCH", "sessions/{id}"), A, SA, extra_body={**PICK, "user_id": B, "session_id": SB, "focus_task_token": "token-b"})
    assert got["statusCode"] == 200, got["body"]
    assert world["sfn"].task_successes == [("token-a", "{}")]
    stored = world["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": SA})["Item"]
    assert stored["focus"]["technical"] == {"topic_ids": ["tec-alpha"], "count": 12} and stored["focus_chosen_at"]
    assert snapshot(world, B) == before_b
    assert "token-a" not in got["body"] and "token-b" not in got["body"]


def test_another_users_pick_is_404_leaves_both_rows_alone_and_releases_nothing(world):
    _wait_for_focus(world, A, SA, "token-a", "alpha")
    _wait_for_focus(world, B, SB, "token-b", "bravo")
    before_a, before_b = snapshot(world, A), snapshot(world, B)
    got = _call(("PATCH", "sessions/{id}"), B, SA, extra_body={**PICK, "user_id": A})
    assert got["statusCode"] == 404 and "alpha" not in got["body"] and "token-a" not in got["body"]
    got = _call(("PATCH", "sessions/{id}"), B, SA, extra_body={"use_defaults": True, "user_id": A})
    assert got["statusCode"] == 404
    assert snapshot(world, A) == before_a and snapshot(world, B) == before_b
    assert world["sfn"].task_successes == []


REBUILD = {"focus": {"experience": {"topic_ids": [], "count": 12}}}


def test_a_rebuild_starts_only_for_the_owner_and_never_touches_the_other_users_row(world):
    before_b = snapshot(world, B)
    got = _call(("PATCH", "sessions/{id}"), A, SA, extra_body={**REBUILD, "user_id": B, "session_id": SB})
    assert got["statusCode"] == 200, got["body"]
    assert json.loads(got["body"])["rebuilding"] == ["experience"]
    (started,) = world["sfn"].started
    assert started["name"].startswith(f"{SA}-focus-experience-")
    assert started["input"] == {"user_id": A, "session_id": SA, "index_version": 1, "tabs": ["experience"], "rebuild": True}
    assert snapshot(world, B) == before_b


def test_another_users_rebuild_is_404_and_starts_nothing(world):
    before_a, before_b = snapshot(world, A), snapshot(world, B)
    got = _call(("PATCH", "sessions/{id}"), B, SA, extra_body={**REBUILD, "user_id": A})
    assert got["statusCode"] == 404
    assert snapshot(world, A) == before_a and snapshot(world, B) == before_b
    assert world["sfn"].started == []


def test_pick_without_sign_in_is_401_and_changes_nothing(world):
    _wait_for_focus(world, A, SA, "token-a", "alpha")
    before = snapshot(world, A)
    ev = event(None, {"id": SA}, {"use_defaults": True}, claims=False)
    assert provisioning.patch_session(ev, None)["statusCode"] == 401
    assert snapshot(world, A) == before and world["sfn"].task_successes == []


def test_focus_route_returns_only_the_callers_topics_and_never_the_token_or_sources(world):
    _wait_for_focus(world, A, SA, "token-a", "alpha")
    _wait_for_focus(world, B, SB, "token-b", "bravo")
    got = _call(("GET", "sessions/{id}/focus"), A, SA)
    assert got["statusCode"] == 200
    body = json.loads(got["body"])
    assert body["status"] == "awaiting_focus" and body["topics"]["technical"][0]["label"] == "alpha technical"
    for secret in ("bravo", "token-a", "token-b", "focus_task_token", "sources", "jd:sa:"):
        assert secret not in got["body"], secret
    other = _call(("GET", "sessions/{id}/focus"), B, SA)
    assert other["statusCode"] == 404 and "alpha" not in other["body"]
