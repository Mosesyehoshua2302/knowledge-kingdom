import json

import pytest

from agents.shared import difficulty, validate
from voice import common, handlers, store, tts, views
from voice.tests.helpers import card, evaluation, follow_card, row, set_mode

U, S = "user-a", "s1"


def seed_attempt(cloud, attempt_id, card_id, status="processing", user=U):
    store.create_attempt(user, S, attempt_id, {"card_id": card_id, "status": status, "audio_key": "k", "media_format": "webm"})


def apply(cloud, attempt_id, card_id, outcome, **kw):
    follow = follow_card(card_id) if outcome == "follow_up" else None
    seed = store.get_attempt(U, S, attempt_id)
    if not seed:
        seed_attempt(cloud, attempt_id, card_id)
    return store.apply_result(U, S, attempt_id, evaluation(card_id, outcome, follow_up=follow, **kw), "experience_auditor")


# Streak and level table. Each row starts at intermediate with streak 0 and applies one outcome per card.
TABLE = [
    (["cleared"], "intermediate", 1),
    (["cleared", "cleared"], "advanced", 0),
    (["cleared", "cleared", "cleared"], "advanced", 1),
    (["failed", "failed"], "basic", 0),
    (["failed", "failed", "failed", "failed"], "basic", 0),  # clamped at basic
    (["cleared", "failed"], "intermediate", -1),
    (["cleared", "follow_up", "cleared"], "advanced", 0),  # follow_up resets neither streak
    (["failed", "follow_up", "failed"], "basic", 0),
    (["follow_up"], "intermediate", 0),
    (["cleared", "cleared", "cleared", "cleared"], "advanced", 0),  # clamped at advanced
]


@pytest.mark.parametrize("outcomes, level, streak", TABLE)
def test_level_and_streak_table(cloud, outcomes, level, streak):
    for n, outcome in enumerate(outcomes, start=1):
        result = apply(cloud, f"att{n}", f"exp-000{n}", outcome)
        assert result["applied"] is True
    item = row(cloud)
    assert item["difficulty"]["experience"] == level
    assert item["streak"]["experience"] == streak
    # Same rule as agents/shared/difficulty.py.
    expect = ("intermediate", 0)
    for outcome in outcomes:
        expect = difficulty.next_state(*expect, outcome)
    assert (level, streak) == expect


def test_card_status_follows_the_outcome(cloud):
    apply(cloud, "a1", "exp-0001", "cleared")
    apply(cloud, "a2", "exp-0002", "failed")
    apply(cloud, "a3", "exp-0003", "follow_up")
    status = {c["card_id"]: c["status"] for c in row(cloud)["flashcards"]}
    assert status["exp-0001"] == "cleared" and status["exp-0002"] == "failed"
    assert status["exp-0003"] == "in_progress"  # a follow-up is pending, so the card is neither cleared nor failed


def test_same_attempt_twice_counts_once(cloud):
    first = apply(cloud, "a1", "exp-0001", "follow_up", topics=("migration",))
    second = apply(cloud, "a1", "exp-0001", "follow_up", topics=("migration",))
    assert first["applied"] is True
    assert second == {"applied": False, "reason": "already_applied"}
    item = row(cloud)
    assert item["streak"]["experience"] == 0
    assert [c["card_id"] for c in item["flashcards"]].count("exp-0001-f1") == 1
    cleared = apply(cloud, "b1", "exp-0002", "cleared")
    assert cleared["applied"] and apply(cloud, "b1", "exp-0002", "cleared")["applied"] is False
    assert row(cloud)["streak"]["experience"] == 1  # not 2


def test_a_half_finished_apply_completes_on_retry_without_a_second_follow_up(cloud):
    seed_attempt(cloud, "a1", "exp-0001")
    # Simulate a crash after the follow-up was appended and flagged but before the main write.
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET flashcards = list_append(flashcards, :f), attempts.a1.followup_added = :t",
        ExpressionAttributeValues={":f": [{**follow_card("exp-0001"), "tab": "experience"}], ":t": True},
    )
    assert apply(cloud, "a1", "exp-0001", "follow_up")["applied"] is True
    item = row(cloud)
    assert [c["card_id"] for c in item["flashcards"]].count("exp-0001-f1") == 1
    assert item["attempts"]["a1"]["status"] == "applied"


def test_follow_up_card_is_appended_with_parent_and_tab(cloud):
    apply(cloud, "a1", "exp-0001", "follow_up")
    added = row(cloud)["flashcards"][-1]
    assert added["card_id"] == "exp-0001-f1" and added["parent_card_id"] == "exp-0001"
    assert added["tab"] == "experience" and added["status"] == "not_started"
    # Cleared and failed outcomes add no card.
    before = len(row(cloud)["flashcards"])
    apply(cloud, "a2", "exp-0002", "cleared")
    assert len(row(cloud)["flashcards"]) == before


def test_topic_coverage_merges_and_never_overwrites(cloud):
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET topic_coverage = :t",
        ExpressionAttributeValues={":t": {"leadership": {"status": "covered", "agent": "technical"}}},
    )
    apply(cloud, "a1", "exp-0001", "cleared", topics=("Migration Plan", "leadership", "  migration   plan "))
    apply(cloud, "a2", "exp-0002", "failed", topics=("tradeoffs",))
    coverage = row(cloud)["topic_coverage"]
    assert coverage["leadership"] == {"status": "covered", "agent": "technical"}
    assert coverage["migration plan"] == {"status": "covered", "agent": "experience_auditor"}
    assert coverage["tradeoffs"]["agent"] == "experience_auditor"
    assert set(coverage) == {"leadership", "migration plan", "tradeoffs"}


def test_attempt_keeps_transcript_beside_the_evaluation(cloud):
    seed_attempt(cloud, "a1", "exp-0001")
    store.update_attempt(U, S, "a1", {"status": "transcribed", "transcript": "my words"}, only_from=("processing",))
    apply(cloud, "a1", "exp-0001", "cleared")
    attempt = row(cloud)["attempts"]["a1"]
    assert attempt["transcript"] == "my words" and attempt["evaluation"]["outcome"] == "cleared"
    assert "transcript" not in attempt["evaluation"]  # the Evaluation Result schema has no transcript field
    validate.validate("evaluation_result", {**attempt["evaluation"], "score": int(attempt["evaluation"]["score"])})


def test_second_attempt_on_a_settled_card_applies_but_moves_no_streak(cloud):
    seed_attempt(cloud, "a1", "exp-0001")
    seed_attempt(cloud, "a2", "exp-0001")
    assert store.apply_result(U, S, "a1", evaluation("exp-0001", "cleared"), "x")["applied"] is True
    out = store.apply_result(U, S, "a2", evaluation("exp-0001", "cleared"), "x")
    assert out["applied"] is True and out["reanswer"] is True
    item = row(cloud)
    assert item["attempts"]["a2"]["status"] == "applied" and item["streak"]["experience"] == 1


def test_tabs_keep_separate_streaks(cloud):
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET flashcards = list_append(flashcards, :c)",
        ExpressionAttributeValues={":c": [card("tech-0001", "technical")]},
    )
    apply(cloud, "a1", "exp-0001", "cleared")
    seed_attempt(cloud, "t1", "tech-0001")
    store.apply_result(U, S, "t1", evaluation("tech-0001", "failed"), "technical")
    item = row(cloud)
    assert item["streak"] == {"experience": 1, "technical": -1}


def test_grill_apply_stores_feedback_as_deferred(cloud):
    set_mode(cloud, "grill")
    seed_attempt(cloud, "a1", "exp-0001")
    leaky = evaluation("exp-0001", "cleared")  # an agent that forgot to set the flag
    leaky["feedback_deferred"] = False
    store.apply_result(U, S, "a1", leaky, "x")
    assert row(cloud)["attempts"]["a1"]["evaluation"]["feedback_deferred"] is True


def test_bad_results_write_nothing(cloud):
    seed_attempt(cloud, "a1", "exp-0001")
    before = row(cloud)
    with pytest.raises(validate.SchemaError):
        store.apply_result(U, S, "a1", {**evaluation(), "outcome": "great"}, "x")
    with pytest.raises(ValueError):
        store.apply_result(U, S, "a1", evaluation("exp-0002"), "x")  # wrong card
    assert row(cloud) == before


def test_apply_never_touches_another_users_session(cloud):
    seed_attempt(cloud, "a1", "exp-0001")
    apply(cloud, "a1", "exp-0001", "cleared")
    other = row(cloud, "user-b")
    assert "attempts" not in other and "streak" not in other
    assert all(c["status"] == "not_started" for c in other["flashcards"])
    with pytest.raises(LookupError):
        store.apply_result("user-b", S, "a1", evaluation(), "x")  # the attempt belongs to user-a


# Response builder
BANNED = {"feedback", "score", "outcome", "criteria_met", "criteria_missed", "evaluation", "hint", "evaluation_criteria", "feedback_audio_url"}


def keys_deep(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from keys_deep(v)
    elif isinstance(value, list):
        for v in value:
            yield from keys_deep(v)


def settled_session(cloud, mode):
    set_mode(cloud, mode)
    apply(cloud, "a1", "exp-0001", "follow_up")
    return row(cloud)


def test_grill_event_is_a_neutral_acknowledgement(cloud):
    session = settled_session(cloud, "grill")
    attempt = {**session["attempts"]["a1"], "attempt_id": "a1"}
    event = views.evaluation_event("grill", S, attempt)
    assert event == {"session_id": S, "card_id": "exp-0001", "attempt_id": "a1", "status": "received"}


def test_learning_event_carries_the_feedback(cloud):
    session = settled_session(cloud, "learning")
    attempt = {**session["attempts"]["a1"], "attempt_id": "a1"}
    event = views.evaluation_event("learning", S, attempt)
    assert event["status"] == "evaluated" and event["outcome"] == "follow_up" and event["score"] == 80
    assert event["feedback"] and event["follow_up_card"]["card_id"] == "exp-0001-f1"
    assert not (BANNED & set(keys_deep(event["follow_up_card"])))


def test_deferred_feedback_stays_hidden_even_if_the_mode_changed_to_learning(cloud):
    set_mode(cloud, "grill")
    apply(cloud, "a1", "exp-0001", "cleared", mode="grill")
    set_mode(cloud, "learning")
    attempt = {**row(cloud)["attempts"]["a1"], "attempt_id": "a1"}
    assert views.evaluation_event("learning", S, attempt)["status"] == "received"


def test_grill_card_views_leak_nothing(cloud):
    session = settled_session(cloud, "grill")
    cards = views.cards_view(session, "experience")
    assert cards and not (BANNED & set(keys_deep(cards)))
    assert {c["status"] for c in cards} <= {"not_started", "in_progress", "answered"}
    assert all(c["hint_available"] is False for c in cards)
    assert "Think about" not in json.dumps(cards)


def test_learning_card_views_hide_the_answer_key_but_carry_recorded_feedback(cloud):
    apply(cloud, "a1", "exp-0001", "cleared")
    cards = views.cards_view(row(cloud), "experience")
    assert not ({"hint", "evaluation_criteria", "context_pointer"} & set(cards[0]))
    assert cards[0]["status"] == "cleared" and cards[0]["evaluation"]["feedback"]
    assert cards[1]["hint_available"] is True and "evaluation" not in cards[1]


def test_failure_event_has_only_a_reason_and_a_message(cloud):
    event = views.failure_event(S, {"card_id": "exp-0001", "attempt_id": "a1", "evaluation": {"feedback": "secret"}}, "empty_transcript")
    assert set(event) == {"session_id", "card_id", "attempt_id", "reason", "message"}
    assert "secret" not in json.dumps(event)


# Polly
def test_prompt_audio_is_made_once_and_cached_per_card(cloud):
    session = row(cloud)
    c = session["flashcards"][0]
    url = tts.prompt_audio_url(U, S, c)
    again = tts.prompt_audio_url(U, S, c)
    assert len(cloud["polly"].calls) == 1
    assert "user-a/tts/s1/exp-0001.mp3" in url and url.split("?")[0] == again.split("?")[0]
    # The audio is KMS-encrypted, so the link must use Signature Version 4.
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url and "AWSAccessKeyId=" not in url
    assert cloud["s3"].get_object(Bucket="docs-test", Key="user-a/tts/s1/exp-0001.mp3")["Body"].read() == b"mp3-bytes"
    assert cloud["polly"].calls[0]["Engine"] == "neural" and cloud["polly"].calls[0]["VoiceId"] == "Joanna"


def test_voice_comes_from_the_profile_and_bad_values_fall_back(cloud):
    cloud["profiles"].put_item(Item={"user_id": U, "preferences": {"voice": "Matthew"}})
    tts.prompt_audio_url(U, S, card())
    assert cloud["polly"].calls[-1]["VoiceId"] == "Matthew"
    cloud["profiles"].put_item(Item={"user_id": "user-b", "preferences": {"voice": "x; drop"}})
    tts.prompt_audio_url("user-b", S, card())
    assert cloud["polly"].calls[-1]["VoiceId"] == "Joanna"


def test_feedback_audio_is_refused_in_grill_and_uses_its_own_key(cloud):
    with pytest.raises(PermissionError):
        tts.feedback_audio_url(U, S, "exp-0001", "Nice work.", "grill")
    assert cloud["polly"].calls == []
    url = tts.feedback_audio_url(U, S, "exp-0001", "Nice work.", "learning")
    assert "user-a/tts/s1/exp-0001-feedback.mp3" in url


def test_tts_is_keyed_by_user(cloud):
    tts.prompt_audio_url(U, S, card())
    tts.prompt_audio_url("user-b", S, card())
    assert len(cloud["polly"].calls) == 2  # user-b does not get user-a's cached file
    assert common.tts_key("user-b", S, "exp-0001").startswith("user-b/tts/")


def test_cards_route_adds_prompt_audio_only_on_request(cloud):
    from voice.tests.helpers import api_event

    path = {"id": S, "tab": "experience"}
    plain = json.loads(handlers.list_cards(api_event(U, path), None)["body"])
    assert all("prompt_audio_url" not in c for c in plain["cards"]) and cloud["polly"].calls == []
    audio = json.loads(handlers.list_cards(api_event(U, path, query={"include_audio": "true"}), None)["body"])
    assert all(c["prompt_audio_url"] for c in audio["cards"]) and len(cloud["polly"].calls) == 6
    assert handlers.list_cards(api_event("user-b", {"id": "nope", "tab": "experience"}), None)["statusCode"] == 404
    assert handlers.list_cards(api_event(U, {"id": S, "tab": "bogus"}), None)["statusCode"] == 404


def test_audio_delete_removes_recordings_and_transcripts_only_for_that_user(cloud):
    from voice import audio

    s3 = cloud["s3"]
    for key in ("user-a/audio/s1/c/a.webm", "user-a/audio/s2/c/b.webm", "user-a/transcripts/s1/c/a.json", "user-a/tts/s1/c.mp3", "user-b/audio/s1/c/a.webm"):
        s3.put_object(Bucket="docs-test", Key=key, Body=b"x")
    assert audio.delete_audio("user-a", "s1") == 2
    left = {o["Key"] for o in s3.list_objects_v2(Bucket="docs-test")["Contents"]}
    assert left == {"user-a/audio/s2/c/b.webm", "user-a/tts/s1/c.mp3", "user-b/audio/s1/c/a.webm"}
    assert audio.delete_audio("user-a") == 1
    assert {o["Key"] for o in s3.list_objects_v2(Bucket="docs-test")["Contents"]} == {"user-a/tts/s1/c.mp3", "user-b/audio/s1/c/a.webm"}


def _session_table(cloud):
    import boto3

    return boto3.resource("dynamodb").Table("SessionState")


def test_cards_route_returns_progress_while_the_tab_is_being_built(cloud):
    from voice.tests.helpers import api_event

    table = _session_table(cloud)
    table.update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET tab_status.technical = :p, tab_progress = :tp, index_status = :r, last_active_at = :t",
        ExpressionAttributeValues={
            ":p": "provisioning",
            ":tp": {"technical": {"percent": 45, "step": "Writing your questions", "updated_at": "2026-01-01T00:01:00Z"}},
            ":r": "ready",
            ":t": "2026-01-01T00:00:00Z",
        },
    )
    body = json.loads(handlers.list_cards(api_event(U, {"id": S, "tab": "technical"}), None)["body"])
    assert body["tab_status"] == "provisioning"
    assert body["progress"] == {"percent": 45, "step": "Writing your questions", "updated_at": "2026-01-01T00:01:00Z"}
    # No status and no progress yet: 0% with the session's own last activity time, so the client can spot a stall.
    body = json.loads(handlers.list_cards(api_event(U, {"id": S, "tab": "company"}), None)["body"])
    assert body["tab_status"] is None
    assert body["progress"] == {"percent": 0, "step": "Waiting to start", "updated_at": "2026-01-01T00:00:00Z"}
    # A ready tab carries no progress.
    ready = json.loads(handlers.list_cards(api_event(U, {"id": S, "tab": "experience"}), None)["body"])
    assert ready["progress"] is None


def test_cards_route_progress_while_the_jd_is_still_indexing_and_in_grill(cloud):
    from voice.tests.helpers import api_event

    _session_table(cloud).update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET index_status = :i, #m = :g",
        ExpressionAttributeNames={"#m": "mode"},
        ExpressionAttributeValues={":i": "indexing", ":g": "grill"},
    )
    body = json.loads(handlers.list_cards(api_event(U, {"id": S, "tab": "technical"}), None)["body"])
    assert set(body["progress"]) == {"percent", "step", "updated_at"}
    assert body["progress"]["step"] == "Reading your documents"


@pytest.mark.parametrize("status", ["failed", "ready", "in_progress", "complete"])
def test_progress_view_is_none_once_the_tab_is_past_building(status):
    session = {"tab_status": {"technical": status}, "tab_progress": {"technical": {"percent": 45, "step": "x"}}}
    assert views.progress_view(session, "technical") is None
