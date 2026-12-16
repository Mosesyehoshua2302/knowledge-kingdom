import base64
import json
from pathlib import Path

import pytest

from voice import common, handlers
from voice.tests.helpers import api_event, card, row, set_mode

PATH = {"id": "s1", "card_id": "exp-0001"}
GOOD = {"content_type": "audio/webm", "size_bytes": 500_000, "duration_seconds": 45}
STORAGE = Path(__file__).resolve().parents[3] / "infra" / "stacks" / "storage.py"


def answer(user="user-a", body=None, path=PATH):
    return handlers.submit_answer(api_event(user, path, GOOD if body is None else body), None)


def hint(user="user-a", path=PATH):
    return handlers.request_hint(api_event(user, path), None)


def test_answer_returns_a_tagged_size_limited_upload_form(cloud):
    out = answer()
    assert out["statusCode"] == 201
    body = json.loads(out["body"])
    form = body["upload"]
    assert form["method"] == "POST" and form["url"]
    key = form["fields"]["key"]
    assert key == f"user-a/audio/s1/exp-0001/{body['attempt_id']}.webm"
    assert "<Key>retention</Key><Value>audio-30d</Value>" in form["fields"]["tagging"]
    policy = json.loads(base64.b64decode(form["fields"]["policy"]))
    assert ["content-length-range", 1, common.MAX_BYTES] in policy["conditions"]
    assert {"tagging": form["fields"]["tagging"]} in policy["conditions"]
    assert {"Content-Type": "audio/webm"} in policy["conditions"]
    # KMS-encrypted bucket: S3 rejects a form that is not signed with Signature Version 4.
    assert form["fields"]["x-amz-algorithm"] == "AWS4-HMAC-SHA256"
    assert "x-amz-credential" in form["fields"] and "x-amz-signature" in form["fields"]
    assert "AWSAccessKeyId" not in form["fields"] and "signature" not in form["fields"]
    attempt = row(cloud)["attempts"][body["attempt_id"]]
    assert attempt["status"] == "awaiting_upload" and attempt["audio_key"] == key and attempt["card_id"] == "exp-0001"


def test_answer_and_hint_bump_last_active_at(cloud):
    assert "last_active_at" not in row(cloud)
    assert answer()["statusCode"] == 201
    first = row(cloud)["last_active_at"]
    assert first
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET last_active_at = :o",
        ExpressionAttributeValues={":o": "2000-01-01T00:00:00Z"},
    )
    assert hint()["statusCode"] == 200
    assert row(cloud)["last_active_at"] > "2000-01-01T00:00:00Z"


def test_reload_round_trip_returns_mode_status_difficulty_and_streak(cloud):
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"},
        UpdateExpression="SET difficulty = :d, streak = :s, #m = :g",
        ExpressionAttributeNames={"#m": "mode"},
        ExpressionAttributeValues={":d": {"experience": "advanced"}, ":s": {"experience": 1}, ":g": "grill"},
    )
    out = handlers.list_cards(api_event("user-a", {"id": "s1", "tab": "experience"}), None)
    body = json.loads(out["body"])
    assert out["statusCode"] == 200
    assert (body["mode"], body["tab_status"], body["difficulty"], body["streak"]) == ("grill", "ready", "advanced", 1)
    assert len(body["cards"]) == 6
    # A tab with no stored level reads as no level and a zero streak. Another user's session stays 404.
    other = json.loads(handlers.list_cards(api_event("user-a", {"id": "s1", "tab": "technical"}), None)["body"])
    assert other["difficulty"] is None and other["streak"] == 0
    assert handlers.list_cards(api_event("user-b", {"id": "s9", "tab": "experience"}), None)["statusCode"] == 404


def test_cards_body_carries_pending_index_version(cloud):
    path = {"id": "s1", "tab": "experience"}
    assert json.loads(handlers.list_cards(api_event("user-a", path), None)["body"])["pending_index_version"] is None
    before = row(cloud)["flashcards"]
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET pending_index_version = :v",
        ExpressionAttributeValues={":v": 3},
    )
    body = json.loads(handlers.list_cards(api_event("user-a", path), None)["body"])
    assert body["pending_index_version"] == 3
    assert row(cloud)["flashcards"] == before


def test_wav_is_accepted(cloud):
    body = json.loads(answer(body={**GOOD, "content_type": "audio/wav"})["body"])
    assert body["upload"]["fields"]["key"].endswith(".wav")


def test_tag_matches_the_storage_stack_rule():
    text = STORAGE.read_text()
    assert f'AUDIO_TAG_KEY = "{common.AUDIO_TAG_KEY}"' in text
    assert f'AUDIO_TAG_VALUE = "{common.AUDIO_TAG_VALUE}"' in text


@pytest.mark.parametrize(
    "patch, status",
    [
        ({"content_type": "audio/mp3"}, 415),
        ({"content_type": None}, 415),
        ({"size_bytes": 10 * 1024 * 1024 + 1}, 413),
        ({"duration_seconds": 181}, 413),
        ({"size_bytes": 0}, 400),
        ({"duration_seconds": "long"}, 400),
        ({"duration_seconds": True}, 400),
        ({"attempt_id": "../x"}, 400),
    ],
)
def test_bad_requests_are_rejected_and_write_nothing(cloud, patch, status):
    assert answer(body={**GOOD, **patch})["statusCode"] == status
    assert "attempts" not in row(cloud)


def test_exactly_the_limits_are_accepted(cloud):
    assert answer(body={**GOOD, "size_bytes": common.MAX_BYTES, "duration_seconds": 180})["statusCode"] == 201


def test_empty_and_non_json_bodies(cloud):
    assert handlers.submit_answer(api_event("user-a", PATH), None)["statusCode"] == 400
    event = api_event("user-a", PATH)
    event["body"] = "not json"
    assert handlers.submit_answer(event, None)["statusCode"] == 400


def test_other_users_sessions_and_unknown_cards_are_404(cloud):
    cloud["sessions"].put_item(Item={"user_id": "user-a", "session_id": "only-a", "flashcards": [card()], "mode": "learning"})
    assert answer("user-b", path={"id": "only-a", "card_id": "exp-0001"})["statusCode"] == 404
    assert answer(path={"id": "s1", "card_id": "nope-1"})["statusCode"] == 404
    assert answer("user-b", path={"id": "s1", "card_id": "nope-1"})["statusCode"] == 404
    assert "attempts" not in row(cloud, "user-b")


def test_identity_comes_from_the_token_not_the_body(cloud):
    out = answer("user-a", body={**GOOD, "user_id": "user-b", "session_id": "other"})
    assert out["statusCode"] == 201
    assert "attempts" in row(cloud, "user-a") and "attempts" not in row(cloud, "user-b")
    assert handlers.submit_answer({"pathParameters": PATH, "body": json.dumps(GOOD)}, None)["statusCode"] == 401


def test_a_settled_card_takes_a_new_answer_but_a_pending_follow_up_blocks_one(cloud):
    cards = row(cloud)["flashcards"]
    cards[0]["status"] = "cleared"
    cards[1]["status"] = "in_progress"
    cards.append(card("exp-0002-f1", parent_card_id="exp-0002"))
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET flashcards = :c", ExpressionAttributeValues={":c": cards}
    )
    assert answer()["statusCode"] == 201  # cleared, and the tab is not submitted: the user may record again
    assert answer(path={"id": "s1", "card_id": "exp-0002"})["statusCode"] == 409
    assert answer(path={"id": "s1", "card_id": "exp-0003"})["statusCode"] == 201


def test_client_attempt_id_makes_a_repeated_request_idempotent(cloud):
    first = json.loads(answer(body={**GOOD, "attempt_id": "abc12345"})["body"])
    again = json.loads(answer(body={**GOOD, "attempt_id": "abc12345"})["body"])
    assert first["attempt_id"] == again["attempt_id"] == "abc12345"
    assert first["upload"]["fields"]["key"] == again["upload"]["fields"]["key"]
    assert len(row(cloud)["attempts"]) == 1
    # Once the upload was claimed the attempt cannot be reused.
    from voice import store

    store.claim_attempt("user-a", "s1", "abc12345")
    assert answer(body={**GOOD, "attempt_id": "abc12345"})["statusCode"] == 409
    # Another card cannot take over the attempt id.
    assert answer(body={**GOOD, "attempt_id": "abc12345"}, path={"id": "s1", "card_id": "exp-0002"})["statusCode"] == 409


def test_session_attempt_cap(cloud, monkeypatch):
    monkeypatch.setattr(common, "MAX_ATTEMPTS_PER_SESSION", 2)
    for _ in range(2):
        assert answer()["statusCode"] == 201
    assert answer()["statusCode"] == 409


# Hints
def test_learning_hint_returns_the_hint_and_sets_hint_used(cloud):
    out = hint()
    assert out["statusCode"] == 200
    assert json.loads(out["body"]) == {"card_id": "exp-0001", "hint": "Think about the trade-offs you weighed.", "hint_used": True}
    cards = row(cloud)["flashcards"]
    assert cards[0]["hint_used"] is True
    assert all(c["hint_used"] is False for c in cards[1:])
    assert hint()["statusCode"] == 200  # asking again is fine and stays true


def test_grill_hint_is_409_and_changes_nothing(cloud):
    set_mode(cloud, "grill")
    before = row(cloud)
    out = hint()
    assert out["statusCode"] == 409
    assert "hint" not in json.loads(out["body"]) and "Think" not in out["body"]
    assert row(cloud) == before


def test_hint_for_other_users_or_unknown_cards_is_404_and_changes_nothing(cloud):
    assert hint("user-a", {"id": "s1", "card_id": "zzz"})["statusCode"] == 404
    cloud["sessions"].put_item(Item={"user_id": "user-a", "session_id": "only-a", "flashcards": [card()], "mode": "learning"})
    assert hint("user-b", {"id": "only-a", "card_id": "exp-0001"})["statusCode"] == 404
    assert row(cloud, "user-a", "only-a")["flashcards"][0]["hint_used"] is False


def test_hint_on_a_settled_card_is_409(cloud):
    cards = row(cloud)["flashcards"]
    cards[0]["status"] = "failed"
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET flashcards = :c", ExpressionAttributeValues={":c": cards}
    )
    assert hint()["statusCode"] == 409
    assert row(cloud)["flashcards"][0]["hint_used"] is False


def test_mode_flip_between_read_and_write_leaves_hint_unset(cloud, monkeypatch):
    from voice import store

    real = store.state.read_session

    def flip_after_read(user_id, session_id):
        session = real(user_id, session_id)
        set_mode(cloud, "grill")  # the user switches right after the handler read the session
        return session

    monkeypatch.setattr(store.state, "read_session", flip_after_read)
    assert store.mark_hint_used("user-a", "s1", "exp-0001") is False
    assert row(cloud)["flashcards"][0]["hint_used"] is False
