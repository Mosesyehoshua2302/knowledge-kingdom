"""Grading Agent: prompt, schema, validator, retry and tenant scoping. moto and a stub model only."""
import json
import re
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from agents.grading import agent
from agents.profiler.local import StubModel
from agents.shared import state
from agents.shared.validate import SchemaError, validate

ROOT = Path(__file__).resolve().parents[3]
USER, OTHER, SESSION = "user-a", "user-b", "s1"


def test_prompt_matches_steering_file():
    text = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    expected = re.search(r"```text\n(.*?)\n```", text.split("### 3.8 Grading Agent", 1)[1], re.S).group(1)
    assert (ROOT / "agents/grading/prompt.txt").read_text().rstrip("\n") == expected
    assert agent.PROMPT == expected


def _grade(**over):
    base = {
        "session_id": SESSION,
        "mode": "learning",
        "readiness_score": 80,
        "domain_scores": {"technical": 80, "behavioral": None, "experience": None, "company": None},
        "rationale": "Solid technical answers.",
        "improvement_plan": {"weaknesses": [{"domain": "technical", "weakness": "Indexes", "practice": "Explain one query plan.", "retry_card_ids": ["t1"]}]},
        "comparison": {"previous_count": 0, "change": "first_grade", "delta": None, "summary": "First grade."},
        "deferred_feedback": [],
    }
    return {**base, **over}


# schema
def test_schema_accepts_a_grade_and_null_scores():
    validate("grade", _grade())
    validate("grade", _grade(readiness_score=None, domain_scores={d: None for d in agent.DOMAINS}))


@pytest.mark.parametrize(
    "bad",
    [
        _grade(readiness_score=101),
        _grade(domain_scores={"technical": 1, "behavioral": 1, "experience": 1}),
        _grade(extra=1),
        _grade(comparison={"previous_count": 6, "change": "first_grade", "delta": None, "summary": "x"}),
        _grade(comparison={"previous_count": 0, "change": "better", "delta": None, "summary": "x"}),
        _grade(mode="exam"),
        _grade(improvement_plan={"weaknesses": [_grade()["improvement_plan"]["weaknesses"][0]] * 4}),
    ],
)
def test_schema_rejects(bad):
    with pytest.raises(SchemaError):
        validate("grade", bad)


# validator
SCORES = {"readiness_score": 80, "domain_scores": {"technical": 80, "behavioral": None, "experience": None, "company": None}}
FIRST = {"previous_count": 0, "change": "first_grade", "delta": None}


@pytest.mark.parametrize(
    "bad",
    [
        _grade(readiness_score=79),
        _grade(domain_scores={"technical": 81, "behavioral": None, "experience": None, "company": None}),
        _grade(mode="grill"),
        _grade(session_id="other"),
        _grade(comparison={"previous_count": 0, "change": "improved", "delta": 5, "summary": "x"}),
        _grade(improvement_plan={"weaknesses": [{"domain": "technical", "weakness": "w", "practice": "p", "retry_card_ids": ["zzz"]}]}),
    ],
)
def test_check_grade_rejects_a_mismatch(bad):
    assert agent.check_grade(bad, SESSION, "learning", SCORES, FIRST, {"t1"})


def test_check_grade_accepts_the_computed_values():
    assert agent.check_grade(_grade(), SESSION, "learning", SCORES, FIRST, {"t1"}) == []


def test_check_grade_rejects_four_weaknesses():
    w = _grade()["improvement_plan"]["weaknesses"][0]
    assert agent.check_grade(_grade(improvement_plan={"weaknesses": [w] * 4}), SESSION, "learning", SCORES, FIRST, {"t1"})


@pytest.mark.parametrize(
    "readiness, previous, expected",
    [
        (80, [], ("first_grade", None, 0)),
        (80, [{"readiness_score": 70}, {"readiness_score": 99}], ("improved", 10, 2)),
        (60, [{"readiness_score": 70}], ("declined", -10, 1)),
        (70, [{"readiness_score": 70}], ("unchanged", 0, 1)),
        (70, [{"readiness_score": None}], ("first_grade", None, 1)),
        (None, [{"readiness_score": 70}], ("first_grade", None, 1)),
    ],
)
def test_compare(readiness, previous, expected):
    c = agent.compare(readiness, previous)
    assert (c["change"], c["delta"], c["previous_count"]) == expected


# handler against moto
def _table(name, hash_key, range_key):
    return boto3.resource("dynamodb").create_table(
        TableName=name,
        KeySchema=[{"AttributeName": hash_key, "KeyType": "HASH"}, {"AttributeName": range_key, "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": hash_key, "AttributeType": "S"}, {"AttributeName": range_key, "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _session_row(mode="learning", answered=True):
    row = {
        "user_id": USER,
        "session_id": SESSION,
        "mode": mode,
        "flashcards": [
            {"card_id": "t1", "card_type": "technical", "difficulty": "intermediate", "hint_used": False, "prompt_content": "Explain indexes."},
        ],
        "attempts": {},
    }
    if answered:
        row["attempts"]["a1"] = {
            "card_id": "t1",
            "status": "applied",
            "applied_at": "2026-01-01T10:00:00Z",
            "transcript": "An index speeds reads.",
            "evaluation": {"outcome": "cleared", "score": 80, "feedback": "Mention write cost.", "feedback_deferred": mode == "grill", "criteria_met": [], "criteria_missed": []},
        }
    return row


@pytest.fixture
def db(monkeypatch):
    for k, v in {
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "SESSION_TABLE": "SessionState",
        "GRADING_TABLE": "GradingHistory",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    state._resource.cache_clear()
    with mock_aws():
        sessions = _table("SessionState", "user_id", "session_id")
        grades = _table("GradingHistory", "user_id", "graded_at")
        yield sessions, grades
    state._resource.cache_clear()


def _previous(user, n, start=60):
    return [
        {"user_id": user, "graded_at": f"2026-01-0{i + 1}T00:00:00Z", "session_id": f"old{i}", "readiness_score": start + i, "mode": "learning"}
        for i in range(n)
    ]


def run(model, event=None):
    return agent.handler(event or {"user_id": USER, "session_id": SESSION}, model=model)


def test_valid_grade_in_learning_mode(db):
    db[0].put_item(Item=_session_row())
    out = run(StubModel(json.dumps(_grade())))
    assert out["grade"]["readiness_score"] == 80 and out["grade"]["deferred_feedback"] == []
    validate("grade", out["grade"])


def test_grill_mode_attaches_stored_feedback_and_ignores_the_models(db):
    db[0].put_item(Item=_session_row("grill"))
    fake = [{"card_id": "t1", "domain": "technical", "feedback": "invented"}]
    out = run(StubModel(json.dumps(_grade(mode="grill", deferred_feedback=fake))))
    assert out["grade"]["deferred_feedback"] == [{"card_id": "t1", "domain": "technical", "feedback": "Mention write cost."}]


def test_learning_mode_drops_model_supplied_feedback(db):
    db[0].put_item(Item=_session_row())
    fake = [{"card_id": "t1", "domain": "technical", "feedback": "invented"}]
    assert run(StubModel(json.dumps(_grade(deferred_feedback=fake))))["grade"]["deferred_feedback"] == []


def test_altered_scores_are_rejected_then_accepted_on_retry(db):
    db[0].put_item(Item=_session_row())
    model = StubModel(json.dumps(_grade(readiness_score=95)), json.dumps(_grade()))
    out = run(model)
    assert out["grade"]["readiness_score"] == 80
    assert len(model.calls) == 2 and "readiness_score must be 80" in model.calls[1][1]


def test_two_bad_outputs_give_an_error(db):
    db[0].put_item(Item=_session_row())
    model = StubModel(json.dumps(_grade(readiness_score=95)), "not json")
    out = run(model)
    assert "error" in out and "grade" not in out and len(model.calls) == 2


def test_previous_grades_are_the_last_five_for_this_user_only(db):
    db[0].put_item(Item=_session_row())
    for item in _previous(USER, 7) + _previous(OTHER, 3, start=10):
        db[1].put_item(Item=item)
    model = StubModel(json.dumps(_grade(comparison={"previous_count": 5, "change": "improved", "delta": 14, "summary": "Up."})))
    out = run(model)
    assert out["grade"]["comparison"]["previous_count"] == 5
    sent = model.calls[0][1]
    assert "old6" not in sent  # grades are listed by readiness only; the newest previous is 66
    body = json.loads(sent.split("SESSION HISTORY\n", 1)[1])
    scores = [g["readiness_score"] for g in body["previous_grades_newest_first"]]
    assert scores == [66, 65, 64, 63, 62]
    assert 10 not in scores and 11 not in scores


def test_another_users_session_is_not_found(db):
    db[0].put_item(Item=_session_row())
    assert run(StubModel(), {"user_id": OTHER, "session_id": SESSION}) == {"error": "session not found"}


def test_missing_ids(db):
    assert "error" in agent.handler({"user_id": USER}, model=StubModel())


def test_nothing_answered_gives_null_scores_and_a_valid_grade(db):
    db[0].put_item(Item=_session_row(answered=False))
    empty = _grade(readiness_score=None, domain_scores={d: None for d in agent.DOMAINS}, improvement_plan={"weaknesses": []})
    out = run(StubModel(json.dumps(empty)))
    assert out["grade"]["readiness_score"] is None
    validate("grade", out["grade"])
