import json

import boto3
import pytest
from moto import mock_aws

from agents.shared import state
from deletion import aws as deletion_aws
from voice import aws as voice_aws

BUCKET = "docs-test"
KB, DS = "kb-1", "ds-1"
REGION, ACCOUNT = "us-east-1", "111111111111"
MACHINES = [f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:ic-{n}" for n in ("ProvisionSession", "GradeSession", "EvaluateAnswer")]
DELETE_MACHINE = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:ic-DeleteProfile"
DELETE_SESSION_MACHINE = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:ic-DeleteSession"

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
    "KNOWLEDGE_BASE_ID": KB,
    "DATA_SOURCE_ID": DS,
    "WORKFLOW_ARNS": ",".join(MACHINES),
    "DELETE_STATE_MACHINE_ARN": DELETE_MACHINE,
    "DELETE_SESSION_STATE_MACHINE_ARN": DELETE_SESSION_MACHINE,
}

# What each user owns. Keys cover every folder the product writes.
KEYS = [
    "{u}/resume/v1/cv.pdf",
    "{u}/resume/v2/cv.pdf",
    "{u}/jd/s1/jd.txt",
    "{u}/audio/s1/c1/a1.webm",
    "{u}/transcripts/s1/c1/a1.json",
    "{u}/tts/s1/c1.mp3",
    "chunks/{u}/resume-v1/experience/0.txt",
    "chunks/{u}/resume-v1/experience/0.txt.metadata.json",
    "chunks/{u}/jd-s1/requirements/0.txt",
]


class Conflict(Exception):
    pass


class FakeAgent:
    """Stands in for Bedrock Knowledge Bases. Records each sync."""

    class exceptions:
        ConflictException = Conflict

    def __init__(self):
        self.jobs = []
        self.busy = 0

    def start_ingestion_job(self, knowledgeBaseId, dataSourceId):
        if self.busy:
            self.busy -= 1
            raise Conflict("a job is running")
        self.jobs.append((knowledgeBaseId, dataSourceId))
        return {"ingestionJob": {"ingestionJobId": f"job-{len(self.jobs)}"}}


class AlreadyExists(Exception):
    pass


class FakeSteps:
    """Stands in for Step Functions. Holds running executions with their input."""

    def __init__(self):
        self.running = {m: [] for m in MACHINES}
        self.stopped = []
        self.started = []
        self.status = {}  # execution arn -> status, for the delete machine's own runs
        self.names = set()

    def add_run(self, machine, user_id, name, session_id="s1"):
        arn = machine.replace(":stateMachine:", ":execution:") + ":" + name
        self.running[machine].append({"executionArn": arn, "input": json.dumps({"user_id": user_id, "session_id": session_id})})

    def list_executions(self, stateMachineArn, statusFilter, nextToken=None):
        assert statusFilter == "RUNNING"
        return {"executions": [{"executionArn": r["executionArn"]} for r in self.running[stateMachineArn]]}

    def describe_execution(self, executionArn):
        for runs in self.running.values():
            for r in runs:
                if r["executionArn"] == executionArn:
                    return {"input": r["input"], "status": "RUNNING"}
        return {"status": self.status.get(executionArn, "SUCCEEDED"), "input": "{}"}

    def stop_execution(self, executionArn, error, cause):
        self.stopped.append(executionArn)
        for runs in self.running.values():
            runs[:] = [r for r in runs if r["executionArn"] != executionArn]

    def start_execution(self, stateMachineArn, name, input):
        if name in self.names:
            exc = AlreadyExists("exists")
            exc.response = {"Error": {"Code": "ExecutionAlreadyExists"}}
            raise exc
        self.names.add(name)
        self.started.append({"arn": stateMachineArn, "name": name, "input": json.loads(input)})
        self.status[stateMachineArn.replace(":stateMachine:", ":execution:") + ":" + name] = "RUNNING"
        return {"executionArn": "x"}


def _create_tables(ddb):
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
        TableName="UserProfile",
        KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": S}],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.create_table(
        TableName="Connections",
        KeySchema=[{"AttributeName": "connection_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "connection_id", "AttributeType": S}, {"AttributeName": "user_id", "AttributeType": S}],
        GlobalSecondaryIndexes=[
            {"IndexName": "user_id-index", "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}], "Projection": {"ProjectionType": "KEYS_ONLY"}}
        ],
        BillingMode="PAY_PER_REQUEST",
    )


def seed(cloud, user):
    """Two sessions, two grades, a profile, two sockets and every kind of file for one user."""
    ddb, s3 = cloud["ddb"], cloud["s3"]
    for sid in ("s1", "s2"):
        ddb.Table("SessionState").put_item(Item={"user_id": user, "session_id": sid, "job_title": "Engineer", "email": f"{user}@example.com"})
        ddb.Table("GradingHistory").put_item(Item={"user_id": user, "graded_at": f"2026-01-0{sid[-1]}T00:00:00Z", "session_id": sid})
    ddb.Table("UserProfile").put_item(Item={"user_id": user, "resume_version": 2})
    for n in (1, 2):
        ddb.Table("Connections").put_item(Item={"connection_id": f"{user}-conn{n}", "user_id": user})
    for key in KEYS:
        s3.put_object(Bucket=BUCKET, Key=key.format(u=user), Body=b"x")


def snapshot(cloud, user) -> dict:
    """Everything stored for `user`, so a test can compare before and after."""
    ddb, s3 = cloud["ddb"], cloud["s3"]
    from boto3.dynamodb.conditions import Key

    out = {}
    for table in ("SessionState", "GradingHistory", "UserProfile"):
        out[table] = ddb.Table(table).query(KeyConditionExpression=Key("user_id").eq(user))["Items"]
    out["Connections"] = ddb.Table("Connections").query(IndexName="user_id-index", KeyConditionExpression=Key("user_id").eq(user))["Items"]
    keys = []
    for prefix in (f"{user}/", f"chunks/{user}/"):
        keys += [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])]
    out["keys"] = sorted(keys)
    return out


@pytest.fixture
def cloud(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    for fn in (deletion_aws.s3, deletion_aws.dynamodb, voice_aws.s3, voice_aws.dynamodb, state._resource):
        fn.cache_clear()
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket=BUCKET)
        ddb = boto3.resource("dynamodb")
        _create_tables(ddb)
        fakes = {"s3": s3, "ddb": ddb, "agent": FakeAgent(), "steps": FakeSteps()}
        monkeypatch.setattr(deletion_aws, "bedrock_agent", lambda: fakes["agent"])
        monkeypatch.setattr(deletion_aws, "stepfunctions", lambda: fakes["steps"])
        yield fakes
    for fn in (deletion_aws.s3, deletion_aws.dynamodb, voice_aws.s3, voice_aws.dynamodb, state._resource):
        fn.cache_clear()
