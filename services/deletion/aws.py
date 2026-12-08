"""AWS clients. Tests replace these through monkeypatch.

Unlike the API handlers, the deletion workers never call `use_tenant`. They run as a
system role for the user named in the execution input, and every key, prefix and
query below is built from that one user id.
"""
import functools

import boto3


@functools.lru_cache(maxsize=None)
def s3():
    return boto3.client("s3")


@functools.lru_cache(maxsize=None)
def dynamodb():
    return boto3.resource("dynamodb")


@functools.lru_cache(maxsize=None)
def bedrock_agent():
    return boto3.client("bedrock-agent")


@functools.lru_cache(maxsize=None)
def stepfunctions():
    return boto3.client("stepfunctions")
