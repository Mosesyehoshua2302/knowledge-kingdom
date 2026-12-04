"""Typed helpers for SessionState. Every function takes user_id (and session_id) first."""
import functools
import os

from . import validate as _validate


def _check(user_id: str, session_id: str) -> None:
    for value in (user_id, session_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("user_id and session_id are required")


@functools.lru_cache(maxsize=None)
def _resource():
    import boto3
    return boto3.resource("dynamodb")


def _table():
    return _resource().Table(os.environ["SESSION_TABLE"])


def read_session(user_id: str, session_id: str) -> dict:
    """Return the session row, or {} when it does not exist for this user."""
    _check(user_id, session_id)
    return _table().get_item(Key={"user_id": user_id, "session_id": session_id}).get("Item", {})


def write_gap_analysis(user_id: str, session_id: str, payload: dict) -> None:
    """Store a valid gap analysis on the user's own session row.

    The key holds both ids and the condition stops the call from creating a
    row, so it can only change a session that already exists for this user.
    The error branch is never written.
    """
    _check(user_id, session_id)
    _validate.validate("gap_analysis", payload)
    if "error" in payload:
        raise _validate.SchemaError("an error result is not a gap analysis and is not written")
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET gap_analysis = :g",
        ConditionExpression="attribute_exists(user_id) AND attribute_exists(session_id)",
        ExpressionAttributeValues={":g": payload},
    )
