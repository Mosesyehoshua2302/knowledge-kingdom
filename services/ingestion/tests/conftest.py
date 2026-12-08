import base64
import json

import boto3
import pytest
from moto import mock_aws

from ingestion import aws

BUCKET = "docs-test"
ENV = {
    "AWS_DEFAULT_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "DOCS_BUCKET": BUCKET,
    "USER_PROFILE_TABLE": "UserProfile",
    "SESSION_TABLE": "SessionState",
    "CONNECTIONS_TABLE": "Connections",
    "WS_ENDPOINT": "https://ws.example.com/notifications",
    "KNOWLEDGE_BASE_ID": "KB123",
    "DATA_SOURCE_ID": "DS123",
    "CLEANUP_FUNCTION": "cleanup-fn",
}


class Conflict(Exception):
    pass


class FakeBedrockAgent:
    """Stands in for bedrock-agent. `outcomes` is the status each new job ends in."""

    class exceptions:
        ConflictException = Conflict

    def __init__(self):
        self.outcomes = []
        self.conflicts = 0
        self.started = []

    def start_ingestion_job(self, knowledgeBaseId, dataSourceId):
        if self.conflicts:
            self.conflicts -= 1
            raise Conflict()
        job_id = f"job-{len(self.started)}"
        self.started.append((knowledgeBaseId, dataSourceId))
        return {"ingestionJob": {"ingestionJobId": job_id}}

    def get_ingestion_job(self, knowledgeBaseId, dataSourceId, ingestionJobId):
        status = self.outcomes.pop(0) if self.outcomes else "COMPLETE"
        job = {"status": status, "statistics": {"numberOfDocumentsFailed": 0}}
        if status == "FAILED":
            job["failureReasons"] = ["embedding model unavailable"]
        return {"ingestionJob": job}


class FakeLambda:
    def __init__(self):
        self.invocations = []

    def invoke(self, FunctionName, InvocationType, Payload):
        self.invocations.append((FunctionName, InvocationType, json.loads(Payload)))


class Exists(Exception):
    pass


class FakeSfn:
    class exceptions:
        ExecutionAlreadyExists = Exists

    def __init__(self):
        self.started = []
        self.fail = None

    def start_execution(self, stateMachineArn, name, input):
        if self.fail:
            raise self.fail
        if any(n == name for _, n, _ in self.started):
            raise Exists()
        self.started.append((stateMachineArn, name, json.loads(input)))


class Gone(Exception):
    pass


class FakeWs:
    class exceptions:
        GoneException = Gone

    def __init__(self):
        self.sent = []

    def post_to_connection(self, ConnectionId, Data):
        self.sent.append((ConnectionId, json.loads(Data)))


@pytest.fixture
def cloud(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    monkeypatch.setattr(aws, "_session", None)
    for fn in (aws.s3, aws.dynamodb, aws.bedrock_agent, aws.lambda_client, aws.ws_client, aws.stepfunctions):
        fn.cache_clear()
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)
        ddb = boto3.resource("dynamodb")
        S = "S"
        ddb.create_table(
            TableName="UserProfile",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="SessionState",
            KeySchema=[
                {"AttributeName": "user_id", "KeyType": "HASH"},
                {"AttributeName": "session_id", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "user_id", "AttributeType": S},
                {"AttributeName": "session_id", "AttributeType": S},
                {"AttributeName": "last_active_at", "AttributeType": S},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "user_id-last_active_at-index",
                    "KeySchema": [
                        {"AttributeName": "user_id", "KeyType": "HASH"},
                        {"AttributeName": "last_active_at", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="Connections",
            KeySchema=[{"AttributeName": "connection_id", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "connection_id", "AttributeType": S},
                {"AttributeName": "user_id", "AttributeType": S},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "user_id-index",
                    "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "KEYS_ONLY"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        fakes = {"bedrock": FakeBedrockAgent(), "lambda": FakeLambda(), "ws": FakeWs(), "sfn": FakeSfn()}
        monkeypatch.setattr(aws, "bedrock_agent", lambda: fakes["bedrock"])
        monkeypatch.setattr(aws, "lambda_client", lambda: fakes["lambda"])
        monkeypatch.setattr(aws, "stepfunctions", lambda: fakes["sfn"])
        monkeypatch.setattr(aws, "ws_client", lambda endpoint: fakes["ws"])
        monkeypatch.setattr("ingestion.indexer.POLL_SECONDS", 0)
        fakes["s3"] = s3
        fakes["ddb"] = ddb
        yield fakes


def api_event(user_id, body, username=None):
    return {
        "requestContext": {"authorizer": {"claims": {"sub": user_id, "cognito:username": username or user_id}}},
        "body": json.dumps(body),
    }


def file_body(filename, data: bytes) -> dict:
    return {"filename": filename, "content_base64": base64.b64encode(data).decode()}


def keys(s3, prefix=""):
    out = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])
    return sorted(o["Key"] for o in out)


class Ctx:
    def __init__(self, ms=600_000):
        self.ms = ms

    def get_remaining_time_in_millis(self):
        return self.ms


def s3_event(key):
    return {
        "Records": [
            {
                "body": json.dumps({"detail": {"bucket": {"name": BUCKET}, "object": {"key": key}}}),
                "attributes": {"ApproximateReceiveCount": "1"},
            }
        ]
    }
