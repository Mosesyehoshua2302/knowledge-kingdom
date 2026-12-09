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
    "CONNECTIONS_TABLE": "Connections",
    "WS_ENDPOINT": "https://ws.example.com/notifications",
}


class Gone(Exception):
    pass


class FakeWs:
    class exceptions:
        GoneException = Gone

    def __init__(self):
        self.sent = []
        self.gone = set()
        self.broken = set()

    def post_to_connection(self, ConnectionId, Data):
        if ConnectionId in self.gone:
            raise Gone()
        if ConnectionId in self.broken:
            raise RuntimeError("socket error")
        self.sent.append((ConnectionId, json.loads(Data)))


class _Body:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data


class _RetryableConflict(Exception):
    """Stands in for botocore's modelled RetryableConflictException."""


class _Exceptions:
    RetryableConflictException = _RetryableConflict


class FakeAgentCore:
    exceptions = _Exceptions

    def __init__(self):
        self.calls = []
        self.reply = {"cards": []}
        self.conflicts = 0  # how many calls answer "session busy" before one succeeds

    def invoke_agent_runtime(self, **kwargs):
        self.calls.append(kwargs)
        if self.conflicts > 0:
            self.conflicts -= 1
            raise _RetryableConflict("Session operation in progress, please retry")
        return {"response": _Body(json.dumps(self.reply).encode())}


def card(card_id="tech-0001", card_type="technical"):
    return {
        "card_id": card_id, "card_type": card_type, "difficulty": "intermediate",
        "prompt_content": "Explain idempotency.", "evaluation_criteria": ["a", "b", "c"],
        "hint": "Think retries.", "hint_used": False, "context_pointer": "jd:s1:requirements:1",
        "status": "not_started", "parent_card_id": None,
    }


def open_socket(cloud, user, conn):
    cloud["connections"].put_item(Item={"connection_id": conn, "user_id": user})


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
        fakes = {"ws": FakeWs(), "agentcore": FakeAgentCore()}
        monkeypatch.setattr(aws, "ws_client", lambda endpoint: fakes["ws"])
        monkeypatch.setattr(aws, "agentcore", lambda: fakes["agentcore"])
        sessions = ddb.Table("SessionState")
        for user in ("user-a", "user-b"):
            sessions.put_item(Item={"user_id": user, "session_id": "s1", "tab_status": {}, "mode": "learning"})
        fakes["sessions"] = sessions
        fakes["connections"] = ddb.Table("Connections")
        yield fakes
    state._resource.cache_clear()
    aws.dynamodb.cache_clear()
