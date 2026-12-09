"""PATCH mode, WebSocket connect/disconnect and the connect authorizer (Req 5, 10)."""
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from agents.shared import state
from provisioning import handlers

from .conftest import card

POOL, REGION, CLIENT = "us-east-1_Pool", "us-east-1", "client-1"
ISS = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"


def patch_event(user, body, sid="s1"):
    return {
        "requestContext": {"authorizer": {"claims": {"sub": user}}},
        "pathParameters": {"id": sid},
        "body": json.dumps(body) if body is not None else None,
    }


def test_patch_changes_mode_for_the_callers_session_only(cloud):
    out = handlers.patch_session(patch_event("user-a", {"mode": "grill"}), None)
    assert out["statusCode"] == 200
    assert json.loads(out["body"]) == {"session_id": "s1", "mode": "grill"}
    assert state.read_session("user-a", "s1")["mode"] == "grill"
    assert state.read_session("user-b", "s1")["mode"] == "learning"


def test_patch_leaves_cards_and_tab_status_alone(cloud):
    state.write_tab("user-a", "s1", "technical", [card()])
    handlers.patch_session(patch_event("user-a", {"mode": "grill"}), None)
    row = state.read_session("user-a", "s1")
    assert [c["card_id"] for c in row["flashcards"]] == ["tech-0001"]
    assert row["tab_status"] == {"technical": "ready"}


def test_patch_on_another_users_or_missing_session_is_404(cloud):
    cloud["sessions"].put_item(Item={"user_id": "user-b", "session_id": "only-b", "mode": "learning"})
    for sid in ("only-b", "nope"):
        assert handlers.patch_session(patch_event("user-a", {"mode": "grill"}, sid), None)["statusCode"] == 404
    assert state.read_session("user-b", "only-b")["mode"] == "learning"
    assert "Item" not in cloud["sessions"].get_item(Key={"user_id": "user-a", "session_id": "only-b"})


@pytest.mark.parametrize("body", [{"mode": "hard"}, {"mode": None}, {}, {"mode": ["grill"]}])
def test_patch_bad_mode_is_400(cloud, body):
    assert handlers.patch_session(patch_event("user-a", body), None)["statusCode"] == 400
    assert state.read_session("user-a", "s1")["mode"] == "learning"


def test_patch_bad_body_and_missing_identity(cloud):
    assert handlers.patch_session(patch_event("user-a", None), None)["statusCode"] == 400
    no_user = {"pathParameters": {"id": "s1"}, "body": json.dumps({"mode": "grill"})}
    assert handlers.patch_session(no_user, None)["statusCode"] == 401


# Rename


def test_patch_sets_a_trimmed_title_and_moves_last_active_at(cloud):
    before = state.read_session("user-a", "s1").get("last_active_at")
    out = handlers.patch_session(patch_event("user-a", {"title": "  Acme loop, round 2  "}), None)
    assert out["statusCode"] == 200
    assert json.loads(out["body"]) == {"session_id": "s1", "title": "Acme loop, round 2"}
    row = state.read_session("user-a", "s1")
    assert row["title"] == "Acme loop, round 2" and row["mode"] == "learning"
    assert row["last_active_at"] != before
    assert "title" not in state.read_session("user-b", "s1")


def test_rename_leaves_the_mode_and_a_mode_change_leaves_the_title(cloud):
    handlers.patch_session(patch_event("user-a", {"title": "Mine"}), None)
    handlers.patch_session(patch_event("user-a", {"mode": "grill"}), None)
    row = state.read_session("user-a", "s1")
    assert (row["title"], row["mode"]) == ("Mine", "grill")
    handlers.patch_session(patch_event("user-a", {"title": "Renamed"}), None)
    assert state.read_session("user-a", "s1")["mode"] == "grill"


def test_patch_can_change_both_at_once(cloud):
    out = handlers.patch_session(patch_event("user-a", {"title": "Both", "mode": "grill"}), None)
    assert json.loads(out["body"]) == {"session_id": "s1", "mode": "grill", "title": "Both"}
    row = state.read_session("user-a", "s1")
    assert (row["title"], row["mode"]) == ("Both", "grill")


def test_title_of_80_characters_is_accepted(cloud):
    assert handlers.patch_session(patch_event("user-a", {"title": "x" * 80}), None)["statusCode"] == 200


@pytest.mark.parametrize(
    "title",
    ["", "   ", "x" * 81, " " + "x" * 81 + " ", "a\nb", "tab\there", "nul\x00", "bell\x07", "esc\x1b[0m", "mid\x85dle", 5, ["a"], {"a": 1}, True],
)
def test_bad_titles_are_400_and_change_nothing(cloud, title):
    out = handlers.patch_session(patch_event("user-a", {"title": title, "mode": "grill"}), None)
    assert out["statusCode"] == 400
    row = state.read_session("user-a", "s1")
    assert "title" not in row and row["mode"] == "learning"


def test_a_null_title_with_no_mode_is_400(cloud):
    assert handlers.patch_session(patch_event("user-a", {"title": None}), None)["statusCode"] == 400


def test_rename_on_another_users_or_missing_session_is_404(cloud):
    cloud["sessions"].put_item(Item={"user_id": "user-b", "session_id": "only-b", "mode": "learning"})
    for sid in ("only-b", "nope"):
        assert handlers.patch_session(patch_event("user-a", {"title": "Mine now"}, sid), None)["statusCode"] == 404
    assert "title" not in state.read_session("user-b", "only-b")
    assert "Item" not in cloud["sessions"].get_item(Key={"user_id": "user-a", "session_id": "only-b"})


def test_rename_of_a_session_being_deleted_is_404_and_writes_nothing(cloud):
    assert state.mark_deleting("user-a", "s1")
    assert handlers.patch_session(patch_event("user-a", {"title": "Late"}), None)["statusCode"] == 404
    assert handlers.patch_session(patch_event("user-a", {"mode": "grill"}), None)["statusCode"] == 404
    row = cloud["sessions"].get_item(Key={"user_id": "user-a", "session_id": "s1"})["Item"]
    assert "title" not in row and row["mode"] == "learning"


def test_a_deleting_flag_blocks_every_state_writer_and_creates_no_row(cloud):
    assert state.mark_deleting("user-a", "s1")
    assert state.mark_deleting("user-a", "missing") is False
    assert "Item" not in cloud["sessions"].get_item(Key={"user_id": "user-a", "session_id": "missing"})
    assert state.begin_tab("user-a", "s1", "technical") is False
    assert state.set_progress("user-a", "s1", "technical", 10, "x") is False
    assert state.fail_tab("user-a", "s1", "technical") is False
    assert state.write_tab("user-a", "s1", "technical", [card()]) is False
    row = cloud["sessions"].get_item(Key={"user_id": "user-a", "session_id": "s1"})["Item"]
    assert "flashcards" not in row and "tab_progress" not in row


# WebSocket connect and disconnect

def test_connect_stores_the_authorized_user_with_a_ttl(cloud):
    event = {"requestContext": {"connectionId": "c1", "authorizer": {"user_id": "user-a"}}}
    assert handlers.ws_connect(event, None) == {"statusCode": 200}
    item = cloud["connections"].get_item(Key={"connection_id": "c1"})["Item"]
    assert item["user_id"] == "user-a"
    assert int(item["ttl"]) > time.time()


def test_connect_without_an_authorized_user_is_refused(cloud):
    event = {"requestContext": {"connectionId": "c1", "authorizer": {}}}
    assert handlers.ws_connect(event, None)["statusCode"] == 401
    assert "Item" not in cloud["connections"].get_item(Key={"connection_id": "c1"})


def test_disconnect_deletes_the_connection(cloud):
    cloud["connections"].put_item(Item={"connection_id": "c1", "user_id": "user-a"})
    handlers.ws_disconnect({"requestContext": {"connectionId": "c1"}}, None)
    assert "Item" not in cloud["connections"].get_item(Key={"connection_id": "c1"})


# Authorizer, with locally generated RSA keys

@pytest.fixture
def keys(monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("COGNITO_REGION", REGION)
    monkeypatch.setenv("COGNITO_USER_POOL_ID", POOL)
    monkeypatch.setenv("COGNITO_APP_CLIENT_ID", CLIENT)
    monkeypatch.setattr(handlers, "_signing_key", lambda token: private.public_key())
    return private, other


def token(key, **over):
    claims = {"sub": "user-a", "iss": ISS, "token_use": "access", "client_id": CLIENT, "exp": int(time.time()) + 600}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def authorize(tok):
    query = {"token": tok} if tok is not None else None
    return handlers.ws_authorize({"queryStringParameters": query, "methodArn": "arn:aws:execute-api:x/prod/$connect"}, None)


def test_valid_access_token_allows_and_sets_user_id(keys):
    out = authorize(token(keys[0]))
    assert out["context"] == {"user_id": "user-a"}
    assert out["principalId"] == "user-a"
    statement = out["policyDocument"]["Statement"][0]
    assert statement["Effect"] == "Allow"
    assert statement["Resource"] == "arn:aws:execute-api:x/prod/$connect"


def test_valid_id_token_is_accepted(keys):
    out = authorize(token(keys[0], token_use="id", client_id=None, aud=CLIENT))
    assert out["context"]["user_id"] == "user-a"


@pytest.mark.parametrize(
    "over",
    [
        {"exp": int(time.time()) - 10},
        {"iss": "https://evil.example.com/pool"},
        {"client_id": "other-client"},
        {"token_use": "refresh"},
        {"sub": "bad sub!"},
        {"sub": None},
    ],
)
def test_bad_claims_are_unauthorized(keys, over):
    with pytest.raises(Exception, match="^Unauthorized$"):
        authorize(token(keys[0], **over))


def test_wrong_signing_key_and_missing_token_are_unauthorized(keys):
    with pytest.raises(Exception, match="^Unauthorized$"):
        authorize(token(keys[1]))
    for tok in (None, "", "not.a.jwt"):
        with pytest.raises(Exception, match="^Unauthorized$"):
            authorize(tok)


def test_unsigned_token_is_unauthorized(keys):
    unsigned = jwt.encode({"sub": "user-a", "iss": ISS}, key=None, algorithm="none")
    with pytest.raises(Exception, match="^Unauthorized$"):
        authorize(unsigned)
