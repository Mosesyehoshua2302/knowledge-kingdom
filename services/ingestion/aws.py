"""AWS clients. Tests replace these through monkeypatch.

The API handlers call `use_tenant(user_id)` first. When `TENANT_ROLE_ARN` is
set, that assumes the tenant role with a `user_id` session tag, so IAM limits
the request to that user's keys and items. The indexer and cleanup functions
run as system roles and never call it.
"""
import functools
import hashlib
import os

import boto3

_session = None


def use_tenant(user_id: str) -> None:
    """Switch S3 and DynamoDB clients to credentials scoped to `user_id`."""
    global _session
    if not user_id:
        raise ValueError("user_id is required")
    # Drop the previous request's credentials before anything can fail.
    _session = None
    s3.cache_clear()
    dynamodb.cache_clear()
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


@functools.lru_cache(maxsize=None)
def s3():
    return _current().client("s3")


@functools.lru_cache(maxsize=None)
def dynamodb():
    return _current().resource("dynamodb")


@functools.lru_cache(maxsize=None)
def bedrock_agent():
    return boto3.client("bedrock-agent")


@functools.lru_cache(maxsize=None)
def lambda_client():
    return boto3.client("lambda")


@functools.lru_cache(maxsize=None)
def stepfunctions():
    return boto3.client("stepfunctions")


@functools.lru_cache(maxsize=None)
def ws_client(endpoint_url: str):
    return boto3.client("apigatewaymanagementapi", endpoint_url=endpoint_url)
