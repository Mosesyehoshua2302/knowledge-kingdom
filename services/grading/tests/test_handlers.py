import json

import pytest

from grading import handlers
from grading.common import EVENT_FEEDBACK_CHARS, execution_name
from grading.tests.helpers import api_event, grade, sent_to

U, S, AT = "user-a", "s1", "2026-03-01T10:00:00.000001Z"


def run_event(result=None, **over):
    return {"user_id": U, "session_id": S, "graded_at": AT, "result": {"grade": grade()} if result is None else result, **over}


# start_grade

def test_start_grade_returns_202_and_starts_the_run_for_the_claim_user(cloud):
    out = handlers.start_grade(api_event(U), None)
    body = json.loads(out["body"])
    assert out["statusCode"] == 202
    assert body["session_id"] == S and body["status"] == "grading" and body["graded_at"].endswith("Z")
    (call,) = cloud["sfn"].started
    assert call["stateMachineArn"].endswith("test-GradeSession")
    assert json.loads(call["input"]) == {"user_id": U, "session_id": S, "graded_at": body["graded_at"]}
    assert len(call["name"]) <= 80


def test_start_grade_ignores_a_body(cloud):
    out = handlers.start_grade(api_event(U, body={"user_id": "user-b", "session_id": "other"}), None)
    assert out["statusCode"] == 202
    sent = json.loads(cloud["sfn"].started[0]["input"])
    assert sent["user_id"] == U and sent["session_id"] == S


def test_another_users_session_and_a_missing_session_are_404(cloud):
    cloud["sessions"].put_item(Item={"user_id": "user-b", "session_id": "only-b", "mode": "learning"})
    assert handlers.start_grade(api_event(U, "only-b"), None)["statusCode"] == 404
    assert handlers.start_grade(api_event(U, "nope"), None)["statusCode"] == 404
    assert cloud["sfn"].started == []


def test_start_grade_needs_a_signed_in_user(cloud):
    event = api_event(U)
    event["requestContext"] = {}
    assert handlers.start_grade(event, None)["statusCode"] == 401


def test_a_start_failure_is_a_plain_500(cloud, monkeypatch):
    def boom(**kw):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(cloud["sfn"], "start_execution", boom)
    out = handlers.start_grade(api_event(U), None)
    assert out["statusCode"] == 500 and "secret" not in out["body"]


def test_execution_name_is_unique_per_run_and_at_most_80_characters():
    long = "s" * 200
    a, b = execution_name(long, "2026-03-01T10:00:00.000001Z"), execution_name(long, "2026-03-01T10:00:00.000002Z")
    assert a != b and len(a) <= 80 and a.endswith("-2026-03-01T100000000001Z")
    assert execution_name("a b/c", AT).startswith("a-b-c-")


# write_grade

def rows(cloud):
    return cloud["grades"].scan()["Items"]


def test_write_grade_writes_one_row_with_the_execution_ids(cloud):
    handlers.write_grade(run_event())
    (item,) = rows(cloud)
    assert item["user_id"] == U and item["graded_at"] == AT and item["session_id"] == S
    assert item["readiness_score"] == 80


def test_a_retried_step_writes_no_second_row_but_still_notifies(cloud):
    assert handlers.write_grade(run_event()) == {"written": True}
    assert handlers.write_grade(run_event()) == {"written": False}
    assert len(rows(cloud)) == 1
    assert len([m for m in sent_to(cloud, U) if m["type"] == "grading_complete"]) == 2


@pytest.mark.parametrize("bad", [{"grade": {**grade(), "readiness_score": 101}}, {"grade": {"nope": 1}}, {}, {"grade": grade("other")}])
def test_a_bad_grade_is_rejected_and_nothing_is_written(cloud, bad):
    with pytest.raises(ValueError):
        handlers.write_grade(run_event(bad))
    assert rows(cloud) == [] and cloud["ws"].sent == []


def test_a_missing_graded_at_is_rejected(cloud):
    event = run_event()
    del event["graded_at"]
    with pytest.raises(ValueError):
        handlers.write_grade(event)


def test_event_goes_only_to_that_users_sockets_with_grade_and_trend(cloud):
    for n in range(12):
        cloud["grades"].put_item(Item={"user_id": U, "graded_at": f"2026-01-{n + 1:02d}T00:00:00Z", "session_id": f"o{n}", "readiness_score": 50 + n})
    cloud["grades"].put_item(Item={"user_id": "user-b", "graded_at": "2026-02-01T00:00:00Z", "session_id": "b", "readiness_score": 5})
    handlers.write_grade(run_event())
    assert sent_to(cloud, "user-b") == []
    (msg,) = sent_to(cloud, U)
    assert msg["type"] == "grading_complete" and msg["status"] == "complete" and msg["graded_at"] == AT
    assert msg["grade"]["readiness_score"] == 80 and "user_id" not in msg["grade"]
    trend = msg["trend"]
    assert len(trend) == 10 and trend[-1] == {"graded_at": AT, "session_id": S, "readiness_score": 80}
    assert [t["graded_at"] for t in trend] == sorted(t["graded_at"] for t in trend)
    assert 5 not in [t["readiness_score"] for t in trend]


def test_deferred_feedback_is_cut_in_the_event_but_not_in_the_row(cloud):
    long = "x" * 1000
    g = grade(mode="grill", deferred_feedback=[{"card_id": "t1", "domain": "technical", "feedback": long}])
    handlers.write_grade(run_event({"grade": g}))
    assert rows(cloud)[0]["deferred_feedback"][0]["feedback"] == long
    assert len(sent_to(cloud, U)[0]["grade"]["deferred_feedback"][0]["feedback"]) == EVENT_FEEDBACK_CHARS


def test_the_event_for_sixty_cards_stays_under_30_kb(cloud):
    cards = [
        {"card_id": f"{d[:4]}-{n:04d}", "domain": d, "feedback": "Good structure, but name the trade-off you weighed and the result. " * 8}
        for n in range(15)
        for d in ("technical", "behavioral", "experience", "company")
    ]
    weakness = {"domain": "technical", "weakness": "w" * 300, "practice": "p" * 300, "retry_card_ids": [c["card_id"] for c in cards[:6]]}
    g = grade(
        mode="grill",
        deferred_feedback=cards,
        rationale="r" * 1500,
        improvement_plan={"weaknesses": [weakness] * 3},
        comparison={"previous_count": 5, "change": "improved", "delta": 4, "summary": "s" * 300},
    )
    for n in range(12):
        cloud["grades"].put_item(Item={"user_id": U, "graded_at": f"2026-01-{n + 1:02d}T00:00:00Z", "session_id": f"o{n}", "readiness_score": 50})
    handlers.write_grade(run_event({"grade": g}))
    assert len(json.dumps(sent_to(cloud, U)[0]).encode()) < 30 * 1024


# fail_grade

def test_fail_grade_sends_a_plain_failed_event_to_that_user_only(cloud):
    out = handlers.fail_grade(run_event(error={"Error": "AgentError", "Cause": "Traceback: arn:aws:secret"}))
    assert out == {"notified": True}
    assert sent_to(cloud, "user-b") == []
    (msg,) = sent_to(cloud, U)
    assert msg == {"type": "grading_complete", "session_id": S, "graded_at": AT, "status": "failed", "message": handlers.FAILED_MESSAGE}
    assert "Traceback" not in json.dumps(msg) and "arn:" not in json.dumps(msg)
    assert rows(cloud) == []
