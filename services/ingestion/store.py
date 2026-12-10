"""DynamoDB access for UserProfile and SessionState. Every function takes user_id first."""
import time

from . import aws
from .common import env


SESSION_HISTORY_INDEX = "user_id-last_active_at-index"
SUMMARY_FIELDS = ("session_id", "job_title", "company", "title", "mode", "last_active_at", "tab_status", "pending_index_version")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _profiles():
    return aws.dynamodb().Table(env("USER_PROFILE_TABLE"))


def _sessions():
    return aws.dynamodb().Table(env("SESSION_TABLE"))


def _check(user_id: str, *more: str) -> None:
    for value in (user_id, *more):
        if not isinstance(value, str) or not value.strip():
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
    row = _sessions().get_item(Key={"user_id": user_id, "session_id": session_id}).get("Item", {})
    return {} if row.get("deleting") else row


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
    out = []
    for item in items:
        if item.get("deleting"):
            continue
        row = {k: item[k] for k in SUMMARY_FIELDS if k in item}
        if "pending_index_version" in row:
            row["pending_index_version"] = int(row["pending_index_version"])
        out.append(row)
    return out


def sessions_waiting_for_provisioning(user_id: str) -> list[dict]:
    """The user's sessions whose JD index is ready and that have no tab started yet. Queries user_id only."""
    _check(user_id)
    sessions, start, out = _sessions(), None, []
    while True:
        kwargs = {
            "IndexName": SESSION_HISTORY_INDEX,
            "KeyConditionExpression": "user_id = :u",
            "ExpressionAttributeValues": {":u": user_id},
        }
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = sessions.query(**kwargs)
        out.extend(i for i in page.get("Items", []) if i.get("index_status") == "ready" and not i.get("tab_status") and not i.get("deleting"))
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def set_index_version_if_unset(user_id: str, session_id: str, version: int) -> int:
    """Give a session with no resume index (index_version below 1) this version. Returns the version it now has.

    A session that already has one is never moved.
    """
    _check(user_id, session_id)
    sessions = _sessions()
    try:
        sessions.update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET index_version = :v",
            ConditionExpression="attribute_exists(session_id) AND attribute_not_exists(deleting) AND (attribute_not_exists(index_version) OR index_version < :one)",
            ExpressionAttributeValues={":v": version, ":one": 1},
        )
        return version
    except sessions.meta.client.exceptions.ConditionalCheckFailedException:
        return int(get_session(user_id, session_id).get("index_version", 0))


class NoNewerIndex(Exception):
    """The session already uses the newest ready resume index."""


def set_pending_index_version(user_id: str, version: int) -> int:
    """Flag the user's sessions on an older index so the next open offers a refresh. Returns how many."""
    _check(user_id)
    sessions = _sessions()
    items, start = [], None
    while True:
        kwargs = {
            "IndexName": SESSION_HISTORY_INDEX,
            "KeyConditionExpression": "user_id = :u",
            "ExpressionAttributeValues": {":u": user_id},
        }
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = sessions.query(**kwargs)
        items.extend(page.get("Items", []))
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    marked = 0
    for item in items:
        if int(item.get("index_version", 0)) >= version:
            continue
        try:
            sessions.update_item(
                Key={"user_id": user_id, "session_id": item["session_id"]},
                UpdateExpression="SET pending_index_version = :v",
                ConditionExpression=(
                    "attribute_exists(session_id) AND attribute_not_exists(deleting) AND index_version < :v "
                    "AND (attribute_not_exists(pending_index_version) OR pending_index_version < :v)"
                ),
                ExpressionAttributeValues={":v": version},
            )
            marked += 1
        except sessions.meta.client.exceptions.ConditionalCheckFailedException:
            pass  # refreshed or already flagged in the meantime
    return marked


def refresh_index_version(user_id: str, session_id: str) -> int:
    """Move the session to the newest ready resume version and clear the pending flag.

    Raises NoNewerIndex when that version is not ready or is not newer than the
    session's. Only index_version and pending_index_version change, so cards
    already generated stay as they are.
    """
    _check(user_id, session_id)
    profile = get_profile(user_id)
    newest = int(profile.get("indexed_version", 0))
    if newest < 1 or profile.get(f"index_status_v{newest}") != "ready":
        raise NoNewerIndex()
    sessions = _sessions()
    try:
        sessions.update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET index_version = :v REMOVE pending_index_version",
            ConditionExpression="attribute_exists(session_id) AND attribute_not_exists(deleting) AND index_version < :v",
            ExpressionAttributeValues={":v": newest},
        )
    except sessions.meta.client.exceptions.ConditionalCheckFailedException:
        raise NoNewerIndex() from None
    return newest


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
        ConditionExpression="attribute_exists(session_id) AND attribute_not_exists(deleting)",
        ExpressionAttributeValues=values,
    )
