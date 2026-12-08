"""DynamoDB access for UserProfile and SessionState. Every function takes user_id first."""
import time

from . import aws
from .common import env


SESSION_HISTORY_INDEX = "user_id-last_active_at-index"
SUMMARY_FIELDS = ("session_id", "job_title", "company", "mode", "last_active_at", "tab_status")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _profiles():
    return aws.dynamodb().Table(env("USER_PROFILE_TABLE"))


def _sessions():
    return aws.dynamodb().Table(env("SESSION_TABLE"))


def _check(user_id: str, *more: str) -> None:
    for value in (user_id, *more):
        if not value or not isinstance(value, str):
            raise ValueError("user_id (and session_id where it applies) are required")


def get_profile(user_id: str) -> dict:
    _check(user_id)
    return _profiles().get_item(Key={"user_id": user_id}).get("Item", {})


def bump_resume_version(user_id: str, identity_provider: str = "") -> int:
    """Atomically add one to `resume_version` and return the new number."""
    _check(user_id)
    stamp = now()
    out = _profiles().update_item(
        Key={"user_id": user_id},
        UpdateExpression=(
            "ADD resume_version :one "
            "SET updated_at = :now, created_at = if_not_exists(created_at, :now), "
            "identity_provider = if_not_exists(identity_provider, :idp)"
        ),
        ExpressionAttributeValues={":one": 1, ":now": stamp, ":idp": identity_provider or "unknown"},
        ReturnValues="UPDATED_NEW",
    )
    return int(out["Attributes"]["resume_version"])


def set_resume_key(user_id: str, key: str) -> None:
    _check(user_id)
    _profiles().update_item(
        Key={"user_id": user_id},
        UpdateExpression="SET resume_s3_key = :k, updated_at = :now",
        ExpressionAttributeValues={":k": key, ":now": now()},
    )


def set_resume_status(user_id: str, version: int, status: str, reason: str = "") -> None:
    """Record `indexing`, `ready` or `failed` for one resume version."""
    _check(user_id)
    names = {"#s": f"index_status_v{version}", "#r": f"index_error_v{version}"}
    values = {":s": status, ":now": now()}
    expr = "SET #s = :s, updated_at = :now"
    if reason:
        expr += ", #r = :r"
        values[":r"] = reason[:500]
    else:
        names.pop("#r")
    _profiles().update_item(
        Key={"user_id": user_id},
        UpdateExpression=expr,
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def mark_resume_ready(user_id: str, version: int) -> None:
    """Set the version ready and, if it is newer, the one new sessions will use."""
    _check(user_id)
    set_resume_status(user_id, version, "ready")
    profiles = _profiles()
    try:
        profiles.update_item(
            Key={"user_id": user_id},
            UpdateExpression="SET indexed_version = :v",
            ConditionExpression="attribute_not_exists(indexed_version) OR indexed_version < :v",
            ExpressionAttributeValues={":v": version},
        )
    except profiles.meta.client.exceptions.ConditionalCheckFailedException:
        pass  # a newer version is already the active one


def put_session(user_id: str, session_id: str, item: dict) -> None:
    _check(user_id, session_id)
    row = {**item, "user_id": user_id, "session_id": session_id}
    _sessions().put_item(Item=row, ConditionExpression="attribute_not_exists(session_id)")


def get_session(user_id: str, session_id: str) -> dict:
    _check(user_id, session_id)
    return _sessions().get_item(Key={"user_id": user_id, "session_id": session_id}).get("Item", {})


def list_sessions(user_id: str) -> list[dict]:
    """The user's sessions, newest first, through the user_id + last_active_at index. Summary fields only."""
    _check(user_id)
    items, start = [], None
    while True:
        kwargs = {
            "IndexName": SESSION_HISTORY_INDEX,
            "KeyConditionExpression": "user_id = :u",
            "ExpressionAttributeValues": {":u": user_id},
            "ScanIndexForward": False,
        }
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = _sessions().query(**kwargs)
        items.extend(page.get("Items", []))
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    return [{k: item[k] for k in SUMMARY_FIELDS if k in item} for item in items]


def set_session_status(user_id: str, session_id: str, status: str, reason: str = "") -> None:
    _check(user_id, session_id)
    values = {":s": status}
    expr = "SET index_status = :s"
    if reason:
        expr += ", index_error = :r"
        values[":r"] = reason[:500]
    _sessions().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression=expr,
        ConditionExpression="attribute_exists(session_id)",
        ExpressionAttributeValues=values,
    )
