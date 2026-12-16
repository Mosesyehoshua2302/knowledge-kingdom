"""AWS clients. Tests replace these through monkeypatch.

API handlers call `use_tenant(user_id)` first. With `TENANT_ROLE_ARN` set, S3 and
DynamoDB then run under the tenant role tagged with that user, so IAM limits the
request to the user's own keys and items. The pipeline Lambdas run as a system
role and never call it.
"""
import functools
import hashlib
import os

import boto3
from botocore.config import Config

from agents.shared import state

_session = None


def use_tenant(user_id: str) -> None:
    global _session
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    _session = None
    s3.cache_clear()
    dynamodb.cache_clear()
    state.use_tenant(user_id)  # the session table helpers
    role_arn = os.environ.get("TENANT_ROLE_ARN")
    if not role_arn:
        return
    creds = boto3.client("sts").assume_role(
        RoleArn=role_arn,
        RoleSessionName="u-" + hashlib.sha256(user_id.encode()).hexdigest()[:40],
        Tags=[{"Key": "user_id", "Value": user_id}],
        DurationSeconds=900,
    )["Credentials"]
    _session = boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
    s3.cache_clear()
    dynamodb.cache_clear()


def _current():
    return _session or boto3.Session()


# The documents bucket is encrypted with a customer KMS key, and S3 only accepts presigned
# requests for such objects when they are signed with Signature Version 4. The default left the
# answer upload form on an older signature, which S3 rejected with InvalidArgument (400).
S3_CONFIG = Config(signature_version="s3v4")


@functools.lru_cache(maxsize=None)
def s3():
    return _current().client("s3", config=S3_CONFIG)


@functools.lru_cache(maxsize=None)
def dynamodb():
    return _current().resource("dynamodb")


@functools.lru_cache(maxsize=None)
def transcribe():
    return boto3.client("transcribe")


@functools.lru_cache(maxsize=None)
def polly():
    return boto3.client("polly")
