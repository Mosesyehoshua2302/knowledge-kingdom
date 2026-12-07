"""AWS clients. Tests replace these through monkeypatch."""
import functools

import boto3


@functools.lru_cache(maxsize=None)
def dynamodb():
    return boto3.resource("dynamodb")


@functools.lru_cache(maxsize=None)
def ws_client(endpoint_url: str):
    return boto3.client("apigatewaymanagementapi", endpoint_url=endpoint_url)


@functools.lru_cache(maxsize=None)
def agentcore():
    return boto3.client("bedrock-agentcore")


@functools.lru_cache(maxsize=None)
def stepfunctions():
    return boto3.client("stepfunctions")
