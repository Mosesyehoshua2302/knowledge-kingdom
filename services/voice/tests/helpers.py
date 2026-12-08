import io
import json

import boto3
import pytest
from moto import mock_aws

from agents.shared import state
from provisioning import aws as prov_aws
from voice import aws

BUCKET = "docs-test"
ENV = {
    "AWS_DEFAULT_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "DOCS_BUCKET": BUCKET,
    "SESSION_TABLE": "SessionState",
    "USER_PROFILE_TABLE": "UserProfile",
    "CONNECTIONS_TABLE": "Connections",
    "WS_ENDPOINT": "https://ws.example.com/notifications",
    "KMS_KEY_ARN": "arn:aws:kms:us-east-1:111111111111:key/test",
    "AGENT_RUNTIME_ARNS": json.dumps({
        name: f"arn:aws:bedrock-agentcore:us-east-1:111111111111:runtime/{name}"
        for name in ("experience_auditor", "technical", "behavioral", "company_researcher")
    }),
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


class Conflict(Exception):
    pass


class FakeTranscribe:
    """Stands in for Transcribe. Writes the output file to S3 when the job is started, like the service does."""

    class exceptions:
        ConflictException = Conflict

    def __init__(self, s3):
        self.s3 = s3
        self.text = "I led the migration and cut deploy time by half."
        self.end_time = 20.0
        self.status = "COMPLETED"
        self.in_progress_polls = 2
        self.started = []
        self.polls = 0

    def start_transcription_job(self, **kwargs):
        if kwargs["TranscriptionJobName"] in [s["TranscriptionJobName"] for s in self.started]:
            raise Conflict()
        self.started.append(kwargs)
        body = {
            "results": {
                "transcripts": [{"transcript": self.text}],
                "items": [{"type": "pronunciation", "start_time": "0.0", "end_time": str(self.end_time)}],
            }
        }
        if self.status == "COMPLETED":
            self.s3.put_object(Bucket=kwargs["OutputBucketName"], Key=kwargs["OutputKey"], Body=json.dumps(body).encode())

    def get_transcription_job(self, TranscriptionJobName):
        self.polls += 1
        never = self.in_progress_polls is None
        status = "IN_PROGRESS" if never or self.polls <= self.in_progress_polls else self.status
        return {"TranscriptionJob": {"TranscriptionJobName": TranscriptionJobName, "TranscriptionJobStatus": status}}


class FakePolly:
    def __init__(self):
        self.calls = []

    def synthesize_speech(self, **kwargs):
        self.calls.append(kwargs)
        return {"AudioStream": io.BytesIO(b"mp3-bytes")}


def card(card_id="exp-0001", card_type="experience", status="not_started", tab=None, **extra):
    return {
        "card_id": card_id, "card_type": card_type, "tab": tab or card_type, "difficulty": "intermediate",
        "prompt_content": "How did you decide on the migration plan?", "evaluation_criteria": ["a", "b", "c"],
        "hint": "Think about the trade-offs you weighed.", "hint_used": False, "context_pointer": "resume:v1:experience:0",
        "status": status, "parent_card_id": None, **extra,
    }


def evaluation(card_id="exp-0001", outcome="cleared", topics=("migration",), follow_up=None, mode="learning"):
    return {
        "card_id": card_id, "criteria_met": ["a", "b"], "criteria_missed": ["c"], "outcome": outcome, "score": 80,
        "feedback": "Good detail on the plan. Add the measured result next time.",
        "feedback_deferred": mode == "grill", "follow_up_card": follow_up, "topics_covered": list(topics),
    }


def follow_card(parent="exp-0001"):
    made = card(f"{parent}-f1", parent_card_id=parent, difficulty="advanced", hint="Think about the result.")
    return {k: v for k, v in made.items() if k != "tab"}  # agents return cards without the tab tag


@pytest.fixture
def cloud(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    for cache in (state._resource, aws.s3, aws.dynamodb, prov_aws.dynamodb):
        cache.cache_clear()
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
            TableName="UserProfile",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}],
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
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)
        fakes = {"ws": FakeWs(), "transcribe": FakeTranscribe(s3), "polly": FakePolly(), "s3": s3}
        monkeypatch.setattr(prov_aws, "ws_client", lambda endpoint: fakes["ws"])
        monkeypatch.setattr(aws, "transcribe", lambda: fakes["transcribe"])
        monkeypatch.setattr(aws, "polly", lambda: fakes["polly"])
        sessions = ddb.Table("SessionState")
        for user in ("user-a", "user-b"):
            sessions.put_item(Item={
                "user_id": user, "session_id": "s1", "mode": "learning", "tab_status": {"experience": "ready"},
                "flashcards": [card(f"exp-000{n}") for n in range(1, 7)],
            })
            ddb.Table("Connections").put_item(Item={"connection_id": f"{user}-c1", "user_id": user})
        fakes["sessions"] = sessions
        fakes["profiles"] = ddb.Table("UserProfile")
        yield fakes
    for cache in (state._resource, aws.s3, aws.dynamodb, prov_aws.dynamodb):
        cache.cache_clear()


def row(cloud, user="user-a", session="s1"):
    return cloud["sessions"].get_item(Key={"user_id": user, "session_id": session})["Item"]


def set_mode(cloud, mode, user="user-a"):
    cloud["sessions"].update_item(
        Key={"user_id": user, "session_id": "s1"}, UpdateExpression="SET #m = :m",
        ExpressionAttributeNames={"#m": "mode"}, ExpressionAttributeValues={":m": mode},
    )


def api_event(user, path, body=None, query=None):
    return {
        "requestContext": {"authorizer": {"claims": {"sub": user}}},
        "pathParameters": path,
        "queryStringParameters": query,
        "body": json.dumps(body) if body is not None else None,
    }


def sent_to(cloud, user):
    return [msg for conn, msg in cloud["ws"].sent if conn.startswith(user)]
