"""Task 2: state helpers are scoped by user_id and session_id."""
import boto3
import pytest
from moto import mock_aws

from agents.shared import state
from agents.shared.validate import SchemaError

GAP = {
    "matched_skills": [],
    "critical_gaps": [],
    "verification_points": [],
    "competencies": [],
    "company": "Acme",
    "fit_score": 60,
    "fit_rationale": "ok",
}


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("SESSION_TABLE", "SessionState")
    state._resource.cache_clear()
    with mock_aws():
        ddb = boto3.resource("dynamodb")
        t = ddb.create_table(
            TableName="SessionState",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": "S"}, {"AttributeName": "session_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        t.put_item(Item={"user_id": "user-a", "session_id": "s1", "job_title": "A"})
        t.put_item(Item={"user_id": "user-b", "session_id": "s1", "job_title": "B"})
        yield t
    state._resource.cache_clear()


def test_write_changes_only_the_owning_row(table):
    state.write_gap_analysis("user-a", "s1", GAP)
    assert state.read_session("user-a", "s1")["gap_analysis"]["company"] == "Acme"
    assert state.read_session("user-a", "s1")["job_title"] == "A"
    assert "gap_analysis" not in state.read_session("user-b", "s1")


def test_write_never_creates_a_row(table):
    with pytest.raises(Exception) as exc:
        state.write_gap_analysis("user-a", "missing", GAP)
    assert "ConditionalCheckFailed" in str(exc.value)
    assert "Item" not in table.get_item(Key={"user_id": "user-a", "session_id": "missing"})
    assert state.read_session("user-c", "s1") == {}


@pytest.mark.parametrize("user_id,session_id", [("", "s1"), ("user-a", ""), (None, "s1"), ("user-a", None), ("  ", "s1")])
def test_ids_are_required(table, user_id, session_id):
    with pytest.raises(ValueError):
        state.write_gap_analysis(user_id, session_id, GAP)
    with pytest.raises(ValueError):
        state.read_session(user_id, session_id)


def test_invalid_and_error_payloads_are_not_written(table):
    with pytest.raises(SchemaError):
        state.write_gap_analysis("user-a", "s1", {**GAP, "fit_score": 500})
    with pytest.raises(SchemaError):
        state.write_gap_analysis("user-a", "s1", {"error": "no resume"})
    assert "gap_analysis" not in state.read_session("user-a", "s1")
