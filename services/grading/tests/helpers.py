import json

import boto3
import pytest
from moto import mock_aws

from agents.shared import state
from provisioning import aws

ENV = {
    "AWS_DEFAULT_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "SESSION_TABLE": "SessionState",
    "GRADING_TABLE": "GradingHistory",
    "CONNECTIONS_TABLE": "Connections",
    "WS_ENDPOINT": "https://ws.example.com/notifications",
    "GRADE_STATE_MACHINE_ARN": "arn:aws:states:us-east-1:111111111111:stateMachine:test-GradeSession",
}


class Gone(Exception):
    pass


class FakeWs:
    class exceptions:
        GoneException = Gone

    def __init__(self):
        self.sent = []

    def post_to_connection(self, ConnectionId, Data):
        self.sent.append((ConnectionId, json.loads(Data)))


class FakeSfn:
    def __init__(self):
        self.started = []

    def start_execution(self, **kwargs):
        self.started.append(kwargs)
        return {"executionArn": "arn:aws:states:::execution:x"}


def grade(session_id="s1", **over):
    base = {
        "session_id": session_id,
        "mode": "learning",
        "readiness_score": 80,
        "domain_scores": {"technical": 80, "behavioral": None, "experience": None, "company": None},
        "rationale": "Solid technical answers.",
        "improvement_plan": {
            "weaknesses": [{"domain": "technical", "weakness": "Indexes", "practice": "Explain one query plan.", "retry_card_ids": ["t1"]}]
        },
        "comparison": {"previous_count": 0, "change": "first_grade", "delta": None, "summary": "First grade."},
        "deferred_feedback": [],
    }
    return {**base, **over}


@pytest.fixture
def cloud(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    state._resource.cache_clear()
    aws.dynamodb.cache_clear()
    with mock_aws():
        ddb = boto3.resource("dynamodb")
        S = "S"
        ddb.create_table(
            TableName="SessionState",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}, {"AttributeName": "session_id", "AttributeType": S}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="GradingHistory",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "graded_at", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}, {"AttributeName": "graded_at", "AttributeType": S}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="Connections",
            KeySchema=[{"AttributeName": "connection_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "connection_id", "AttributeType": S}, {"AttributeName": "user_id", "AttributeType": S}],
            GlobalSecondaryIndexes=[{
                "IndexName": "user_id-index",
                "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "KEYS_ONLY"},
            }],
            BillingMode="PAY_PER_REQUEST",
        )
        fakes = {"ws": FakeWs(), "sfn": FakeSfn()}
        monkeypatch.setattr(aws, "ws_client", lambda endpoint: fakes["ws"])
        monkeypatch.setattr(aws, "stepfunctions", lambda: fakes["sfn"])
        sessions = ddb.Table("SessionState")
        for user in ("user-a", "user-b"):
            sessions.put_item(Item={"user_id": user, "session_id": "s1", "mode": "learning", "tab_status": {}})
            ddb.Table("Connections").put_item(Item={"connection_id": f"{user}-c1", "user_id": user})
        fakes["sessions"] = sessions
        fakes["grades"] = ddb.Table("GradingHistory")
        yield fakes
    state._resource.cache_clear()
    aws.dynamodb.cache_clear()


def api_event(user, session_id="s1", body=None):
    return {
        "requestContext": {"authorizer": {"claims": {"sub": user}}},
        "pathParameters": {"id": session_id},
        "body": json.dumps(body) if body is not None else None,
    }


def sent_to(cloud, user):
    return [msg for conn, msg in cloud["ws"].sent if conn.startswith(user)]
