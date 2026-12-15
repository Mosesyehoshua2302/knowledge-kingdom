"""Two users in moto with the same tables the real stacks create, and fakes for the network edges."""
import json

import boto3
import pytest
from moto import mock_aws

from agents.shared import state
from deletion import aws as deletion_aws
from ingestion import aws as ingestion_aws
from provisioning import aws as prov_aws
from voice import aws as voice_aws

BUCKET = "docs-test"
REGION = "us-east-1"
ENV = {
    "AWS_DEFAULT_REGION": REGION,
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "DOCS_BUCKET": BUCKET,
    "SESSION_TABLE": "SessionState",
    "GRADING_TABLE": "GradingHistory",
    "USER_PROFILE_TABLE": "UserProfile",
    "CONNECTIONS_TABLE": "Connections",
    "WS_ENDPOINT": "https://ws.example.com/notifications",
    "KNOWLEDGE_BASE_ID": "KB123",
    "DATA_SOURCE_ID": "DS123",
    "PROVISION_STATE_MACHINE_ARN": f"arn:aws:states:{REGION}:111111111111:stateMachine:test-ProvisionSession",
    "GRADE_STATE_MACHINE_ARN": f"arn:aws:states:{REGION}:111111111111:stateMachine:test-GradeSession",
    "DELETE_STATE_MACHINE_ARN": f"arn:aws:states:{REGION}:111111111111:stateMachine:test-DeleteProfile",
    "DELETE_SESSION_STATE_MACHINE_ARN": f"arn:aws:states:{REGION}:111111111111:stateMachine:test-DeleteSession",
}
A, B = "user-a", "user-b"
# user-a owns session SA and user-b owns SB. Nobody else has either id.
SA, SB = "sa", "sb"


class Gone(Exception):
    pass


class FakeWs:
    class exceptions:
        GoneException = Gone

    def __init__(self):
        self.sent = []

    def post_to_connection(self, ConnectionId, Data):
        self.sent.append((ConnectionId, json.loads(Data)))


class NoSuchExecution(Exception):
    pass


class FakeSfn:
    class exceptions:
        ExecutionDoesNotExist = NoSuchExecution

    def __init__(self):
        self.started = []
        self.described = []
        self.task_successes = []

    def send_task_success(self, taskToken, output):
        self.task_successes.append((taskToken, output))

    def describe_execution(self, executionArn):
        self.described.append(executionArn)
        raise NoSuchExecution()

    def start_execution(self, stateMachineArn, name, input):
        self.started.append({"arn": stateMachineArn, "name": name, "input": json.loads(input)})
        return {"executionArn": "arn:aws:states:::execution:x"}


def card(card_id, status="not_started", tab="technical"):
    return {
        "card_id": card_id, "card_type": tab, "tab": tab, "difficulty": "intermediate",
        "prompt_content": f"Secret question of {card_id}", "evaluation_criteria": ["a", "b", "c"],
        "hint": "Think about trade-offs.", "hint_used": False, "context_pointer": "resume:v1:experience:0",
        "status": status, "parent_card_id": None,
    }


def create_tables(ddb):
    S = "S"
    ddb.create_table(
        TableName="SessionState",
        KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
        AttributeDefinitions=[
            {"AttributeName": "user_id", "AttributeType": S},
            {"AttributeName": "session_id", "AttributeType": S},
            {"AttributeName": "last_active_at", "AttributeType": S},
        ],
        GlobalSecondaryIndexes=[{
            "IndexName": "user_id-last_active_at-index",
            "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "last_active_at", "KeyType": "RANGE"}],
            "Projection": {"ProjectionType": "ALL"},
        }],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.create_table(
        TableName="GradingHistory",
        KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "graded_at", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}, {"AttributeName": "graded_at", "AttributeType": S}],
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


def clear_caches():
    for fn in (
        state._resource, ingestion_aws.s3, ingestion_aws.dynamodb, prov_aws.dynamodb,
        voice_aws.s3, voice_aws.dynamodb, deletion_aws.s3, deletion_aws.dynamodb,
    ):
        fn.cache_clear()


@pytest.fixture
def world(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    monkeypatch.setattr(ingestion_aws, "_session", None)
    clear_caches()
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)
        ddb = boto3.resource("dynamodb")
        create_tables(ddb)
        ws, sfn = FakeWs(), FakeSfn()
        monkeypatch.setattr(prov_aws, "ws_client", lambda endpoint: ws)
        monkeypatch.setattr(ingestion_aws, "ws_client", lambda endpoint: ws)
        for module in (prov_aws, deletion_aws):
            monkeypatch.setattr(module, "stepfunctions", lambda: sfn)
        for user, sid, secret in ((A, SA, "alpha"), (B, SB, "bravo")):
            ddb.Table("UserProfile").put_item(Item={
                "user_id": user, "resume_version": 2, "indexed_version": 2, "index_status_v2": "ready",
                "resume_s3_key": f"{user}/resume/v2/cv.txt", "note": f"private {secret}",
            })
            ddb.Table("SessionState").put_item(Item={
                "user_id": user, "session_id": sid, "job_title": f"Role {secret}", "company": "Acme",
                "mode": "learning", "index_version": 1, "last_active_at": "2026-01-01T00:00:00Z",
                "tab_status": {"technical": "failed", "experience": "ready"},
                "flashcards": [card("tech-0001", tab="experience"), card("tech-0002", tab="experience", status="cleared")],
                # One answered card, so the owner can submit the Experience tab.
                "attempts": {"att-0002": {
                    "card_id": "tech-0002", "status": "applied", "applied_at": "2026-01-01T00:00:00Z",
                    "evaluation": {
                        "card_id": "tech-0002", "criteria_met": ["a"], "criteria_missed": [], "outcome": "cleared",
                        "score": 80, "feedback": f"Feedback for {secret}", "feedback_deferred": False,
                        "follow_up_card": None, "topics_covered": [],
                    },
                }},
            })
            ddb.Table("GradingHistory").put_item(Item={
                "user_id": user, "graded_at": "2026-01-02T00:00:00Z", "session_id": sid, "readiness_score": 70,
            })
            s3.put_object(Bucket=BUCKET, Key=f"{user}/resume/v2/cv.txt", Body=f"{secret} resume".encode())
            ddb.Table("Connections").put_item(Item={"connection_id": f"{user}-c1", "user_id": user})
        yield {"ddb": ddb, "s3": s3, "ws": ws, "sfn": sfn}
    clear_caches()


def event(user, path=None, body=None, query=None, claims=True):
    """An API Gateway proxy event. `claims=False` leaves out the authorizer context."""
    ev = {"pathParameters": path, "queryStringParameters": query, "body": json.dumps(body) if body is not None else None}
    ev["requestContext"] = {"authorizer": {"claims": {"sub": user, "cognito:username": user}}} if claims else {}
    return ev


def snapshot(world, user):
    """Everything stored for `user` in the tables and bucket, to compare before and after."""
    from boto3.dynamodb.conditions import Key
    out = {}
    for name in ("SessionState", "GradingHistory", "UserProfile"):
        out[name] = world["ddb"].Table(name).query(KeyConditionExpression=Key("user_id").eq(user), ConsistentRead=True)["Items"]
    listed = world["s3"].list_objects_v2(Bucket=BUCKET, Prefix=f"{user}/").get("Contents", [])
    out["files"] = {o["Key"]: world["s3"].get_object(Bucket=BUCKET, Key=o["Key"])["Body"].read().decode("latin-1") for o in listed}
    return json.loads(json.dumps(out, default=str, sort_keys=True))
