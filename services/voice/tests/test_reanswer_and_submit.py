"""Re-recording a card until its tab is submitted, and POST /sessions/{id}/tabs/{tab}/submit."""
import json
from decimal import Decimal

from agents.shared.scoring import compute_scores
from voice import handlers, store, views
from voice.tests.helpers import api_event, card, evaluation, follow_card, row, set_mode

U, S, TAB = "user-a", "s1", "experience"


def answer(card_id="exp-0001", user=U):
    body = {"content_type": "audio/webm", "size_bytes": 1000, "duration_seconds": 5}
    return handlers.submit_answer(api_event(user, {"id": S, "card_id": card_id}, body), None)


def hint(card_id="exp-0001", user=U):
    return handlers.request_hint(api_event(user, {"id": S, "card_id": card_id}), None)


def submit(tab=TAB, user=U, session=S):
    return handlers.submit_tab(api_event(user, {"id": session, "tab": tab}), None)


def cards(user=U):
    out = handlers.list_cards(api_event(user, {"id": S, "tab": TAB}), None)
    return json.loads(out["body"])


def evaluate(attempt_id, card_id, outcome="cleared", score=80, mode="learning", follow=None):
    """Run one answer through the store the way EvaluateAnswer does: create, claim, apply."""
    store.create_attempt(U, S, attempt_id, {"card_id": card_id, "status": "awaiting_upload", "audio_key": "k", "media_format": "webm"})
    assert store.claim_attempt(U, S, attempt_id)
    result = {**evaluation(card_id, outcome, follow_up=follow, mode=mode), "score": score}
    return store.apply_result(U, S, attempt_id, result, "experience_auditor")


def status_of(cloud, card_id):
    return next(c["status"] for c in row(cloud)["flashcards"] if c["card_id"] == card_id)


def test_a_cleared_or_failed_card_takes_a_new_answer(cloud):
    evaluate("a1", "exp-0001", "cleared")
    evaluate("a2", "exp-0002", "failed")
    assert answer("exp-0001")["statusCode"] == 201
    assert answer("exp-0002")["statusCode"] == 201


def test_the_newest_attempt_counts_and_older_ones_stay(cloud):
    evaluate("a1", "exp-0001", "failed", score=30)
    evaluate("a2", "exp-0001", "cleared", score=90)
    assert status_of(cloud, "exp-0001") == "cleared"
    item = row(cloud)
    assert item["attempts"]["a1"]["status"] == "applied" and item["attempts"]["a2"]["status"] == "applied"
    view = next(c for c in cards()["cards"] if c["card_id"] == "exp-0001")
    assert view["status"] == "cleared" and view["answers"] == 2
    assert view["evaluation"]["attempt_id"] == "a2" and view["evaluation"]["score"] == 90
    # The other way round: a worse second answer replaces a better first one.
    evaluate("b1", "exp-0002", "cleared", score=90)
    evaluate("b2", "exp-0002", "failed", score=20)
    assert status_of(cloud, "exp-0002") == "failed"


def test_a_re_answer_moves_neither_streak_nor_difficulty(cloud):
    evaluate("a1", "exp-0001", "cleared")
    before = row(cloud)
    assert before["streak"][TAB] == 1 and before["difficulty"][TAB] == "intermediate"
    out = evaluate("a2", "exp-0001", "cleared")
    assert out["applied"] is True and out["reanswer"] is True
    after = row(cloud)
    assert after["streak"][TAB] == 1 and after["difficulty"][TAB] == "intermediate"  # a second clear would have levelled up
    evaluate("a3", "exp-0001", "failed")
    assert row(cloud)["streak"][TAB] == 1
    # A new card still moves them.
    evaluate("b1", "exp-0002", "cleared")
    assert row(cloud)["difficulty"][TAB] == "advanced"


def test_a_re_answer_updates_topic_coverage(cloud):
    evaluate("a1", "exp-0001", "cleared")
    store.create_attempt(U, S, "a2", {"card_id": "exp-0001", "status": "awaiting_upload", "audio_key": "k", "media_format": "webm"})
    store.claim_attempt(U, S, "a2")
    store.apply_result(U, S, "a2", evaluation("exp-0001", "cleared", topics=("rollback plan",)), "experience_auditor")
    assert "rollback plan" in row(cloud)["topic_coverage"]


def test_a_card_with_a_pending_follow_up_still_refuses_an_answer(cloud):
    evaluate("a1", "exp-0001", "follow_up", follow=follow_card("exp-0001"))
    assert answer("exp-0001")["statusCode"] == 409
    assert answer("exp-0001-f1")["statusCode"] == 201


def test_a_re_answer_never_adds_a_follow_up(cloud):
    evaluate("a1", "exp-0001", "cleared")
    out = evaluate("a2", "exp-0001", "follow_up", follow=follow_card("exp-0001"))
    assert out["applied"] is True
    ids = [c["card_id"] for c in row(cloud)["flashcards"]]
    assert "exp-0001-f1" not in ids
    assert status_of(cloud, "exp-0001") == "failed"


def test_attempt_id_is_still_idempotent_on_a_re_answer(cloud):
    evaluate("a1", "exp-0001", "cleared")
    first = json.loads(answer("exp-0001")["body"])["attempt_id"]
    body = {"content_type": "audio/webm", "size_bytes": 1000, "duration_seconds": 5, "attempt_id": first}
    again = handlers.submit_answer(api_event(U, {"id": S, "card_id": "exp-0001"}, body), None)
    assert again["statusCode"] == 201 and json.loads(again["body"])["attempt_id"] == first
    assert store.claim_attempt(U, S, first)
    used = handlers.submit_answer(api_event(U, {"id": S, "card_id": "exp-0001"}, body), None)
    assert used["statusCode"] == 409


def test_submit_returns_the_score_and_a_repeat_returns_the_same(cloud):
    evaluate("a1", "exp-0001", "cleared", score=90)
    evaluate("a2", "exp-0002", "failed", score=40)
    first = submit()
    assert first["statusCode"] == 200, first["body"]
    body = json.loads(first["body"])
    assert body["session_id"] == S and body["tab"] == TAB
    assert body["answered"] == 2 and body["skipped"] == 4
    assert {f["card_id"] for f in body["feedback"]} == {"exp-0001", "exp-0002"}
    assert row(cloud)["tab_status"][TAB] == "submitted"
    again = submit()
    assert again["statusCode"] == 200 and json.loads(again["body"]) == body


def test_submit_score_matches_the_grading_weights_with_skipped_cards_left_out(cloud):
    # exp-0001 advanced with a hint, exp-0002 basic; four cards left unanswered.
    item = row(cloud)
    item["flashcards"][0]["difficulty"] = "advanced"
    item["flashcards"][0]["hint_used"] = True
    item["flashcards"][1]["difficulty"] = "basic"
    cloud["sessions"].put_item(Item=item)
    evaluate("a1", "exp-0001", "cleared", score=85)
    evaluate("a2", "exp-0002", "failed", score=40)
    evaluate("a3", "exp-0002", "cleared", score=70)  # the newest counts, not 40
    body = json.loads(submit()["body"])
    expected = compute_scores([
        {"card_type": TAB, "difficulty": "advanced", "score": 85, "hint_used": True},
        {"card_type": TAB, "difficulty": "basic", "score": 70, "hint_used": False},
    ])["domain_scores"][TAB]
    # (85 * 0.9 * 3 + 70 * 1) / 4 = 74.875 -> 75
    assert expected == 75 and body["score"] == 75
    assert body["answered"] == 2 and body["skipped"] == 4


def test_submit_with_no_answered_card_is_409_and_changes_nothing(cloud):
    before = row(cloud)
    out = submit()
    assert out["statusCode"] == 409
    assert row(cloud) == before
    # An answer still being evaluated does not count as answered.
    answer("exp-0001")
    assert submit()["statusCode"] == 409


def test_answers_and_hints_on_a_submitted_tab_are_409_before_any_write(cloud):
    evaluate("a1", "exp-0001", "cleared")
    submit()
    before = row(cloud)
    assert answer("exp-0001")["statusCode"] == 409
    assert answer("exp-0003")["statusCode"] == 409
    assert hint("exp-0003")["statusCode"] == 409
    assert row(cloud) == before


def test_a_hint_write_is_refused_once_the_tab_is_submitted(cloud):
    evaluate("a1", "exp-0001", "cleared")
    submit()
    assert store.mark_hint_used(U, S, "exp-0003") is False


def test_an_evaluation_that_finishes_after_submit_changes_nothing(cloud):
    evaluate("a1", "exp-0001", "cleared")
    store.create_attempt(U, S, "late", {"card_id": "exp-0002", "status": "awaiting_upload", "audio_key": "k", "media_format": "webm"})
    store.claim_attempt(U, S, "late")
    assert submit()["statusCode"] == 200
    before = row(cloud)
    out = store.apply_result(U, S, "late", evaluation("exp-0002", "failed", topics=("late topic",)), "experience_auditor")
    assert out == {"applied": False, "reason": "tab_submitted"}
    after = row(cloud)
    assert after["attempts"]["late"]["status"] == "superseded"
    for field in ("flashcards", "streak", "difficulty", "topic_coverage", "tab_status"):
        assert after.get(field) == before.get(field)


def test_the_conditional_write_holds_when_submit_lands_between_read_and_write(cloud, monkeypatch):
    """The submitted check in apply_result is also in the condition, not only in the read."""
    evaluate("a1", "exp-0001", "cleared")
    store.create_attempt(U, S, "race", {"card_id": "exp-0002", "status": "awaiting_upload", "audio_key": "k", "media_format": "webm"})
    store.claim_attempt(U, S, "race")
    real_read = store.state.read_session
    calls = {"n": 0}

    def stale_read(user_id, session_id):
        item = real_read(user_id, session_id)
        calls["n"] += 1
        if calls["n"] == 1:
            store.mark_tab_submitted(user_id, session_id, TAB)  # submit lands after this read
            item = {**item, "tab_status": {**item["tab_status"], TAB: "ready"}}
        return item

    monkeypatch.setattr(store.state, "read_session", stale_read)
    out = store.apply_result(U, S, "race", evaluation("exp-0002", "cleared"), "experience_auditor")
    assert out == {"applied": False, "reason": "tab_submitted"}
    monkeypatch.setattr(store.state, "read_session", real_read)
    item = row(cloud)
    assert next(c for c in item["flashcards"] if c["card_id"] == "exp-0002")["status"] == "not_started"
    assert item["streak"][TAB] == 1


def test_another_users_session_or_an_unknown_tab_is_404(cloud):
    evaluate("a1", "exp-0001", "cleared")
    before = row(cloud)
    assert submit(user="user-b", session="nope")["statusCode"] == 404
    assert submit(tab="sales")["statusCode"] == 404
    assert submit(tab="results")["statusCode"] == 404
    # user-b has an s1 of their own with nothing answered: 409 for them, and user-a's row is untouched.
    assert submit(user="user-b")["statusCode"] == 409
    assert row(cloud) == before


def test_a_tab_that_is_not_built_cannot_be_submitted(cloud):
    evaluate("a1", "exp-0001", "cleared")
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S}, UpdateExpression="SET tab_status.#t = :p",
        ExpressionAttributeNames={"#t": TAB}, ExpressionAttributeValues={":p": "provisioning"},
    )
    assert submit()["statusCode"] == 409


def test_grill_feedback_shows_only_for_a_submitted_tab(cloud):
    set_mode(cloud, "grill")
    evaluate("a1", "exp-0001", "cleared", mode="grill")
    item = row(cloud)
    # A second tab with an answered card, left unsubmitted.
    item["flashcards"].append(card("tech-0001", card_type="technical"))
    item["tab_status"]["technical"] = "ready"
    cloud["sessions"].put_item(Item=item)
    evaluate("t1", "tech-0001", "failed", mode="grill")

    open_tab = cards()["cards"][0]
    assert open_tab["status"] == "answered" and "evaluation" not in open_tab
    assert "Good detail" not in json.dumps(cards())

    body = json.loads(submit()["body"])
    assert body["feedback"][0]["feedback"].startswith("Good detail")
    shown = cards()["cards"][0]
    assert shown["status"] == "cleared" and shown["evaluation"]["feedback"].startswith("Good detail")
    assert all(not c["hint_available"] for c in cards()["cards"])

    # Grill reveals the held score and feedback, never the criteria (the answer key).
    assert shown["evaluation"]["criteria_met"] == [] and shown["evaluation"]["criteria_missed"] == []
    assert body["feedback"][0]["criteria_met"] == [] and body["feedback"][0]["criteria_missed"] == []

    tech = json.loads(handlers.list_cards(api_event(U, {"id": S, "tab": "technical"}), None)["body"])
    assert tech["cards"][0]["status"] == "answered" and "evaluation" not in tech["cards"][0]
    assert "Good detail" not in json.dumps(tech)


def test_views_never_reveal_grill_feedback_for_an_unsubmitted_tab():
    session = {
        "session_id": S, "mode": "grill", "tab_status": {TAB: "in_progress"},
        "flashcards": [card("exp-0001", status="cleared")],
        "attempts": {"a1": {"card_id": "exp-0001", "status": "applied", "applied_at": "2026-01-01T00:00:00Z",
                            "evaluation": {**evaluation("exp-0001", mode="grill"), "score": Decimal(80)}}},
    }
    for status in ("ready", "in_progress", "complete", None):
        session["tab_status"] = {TAB: status}
        out = views.cards_view(session, TAB)
        assert out[0]["status"] == "answered" and "evaluation" not in out[0]
    session["tab_status"] = {TAB: "submitted"}
    out = views.cards_view(session, TAB)
    assert out[0]["evaluation"]["score"] == 80
