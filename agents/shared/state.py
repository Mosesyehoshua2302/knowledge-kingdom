"""Typed helpers for SessionState. Every function takes user_id (and session_id) first."""
import functools
import hashlib
import os
import time
from . import validate as _validate

TABS = ("technical", "behavioral", "experience", "company")
TAB_STATUSES = ("provisioning", "ready", "in_progress", "complete", "failed")
MODES = ("learning", "grill")

_session = None


def _check(user_id: str, session_id: str) -> None:
    for value in (user_id, session_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("user_id and session_id are required")


def use_tenant(user_id: str) -> None:
    """Switch DynamoDB access to credentials scoped to `user_id`.

    When TENANT_ROLE_ARN is set, this assumes that role with a `user_id`
    session tag so IAM limits the calls to this user's rows. When it is unset
    (local runs and tests) nothing changes.
    """
    global _session
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    _session = None
    _resource.cache_clear()
    role_arn = os.environ.get("TENANT_ROLE_ARN")
    if not role_arn:
        return
    import boto3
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


@functools.lru_cache(maxsize=None)
def _resource():
    import boto3
    return (_session or boto3.Session()).resource("dynamodb")


def _table():
    return _resource().Table(os.environ["SESSION_TABLE"])


def table():
    """The SessionState table, under the current tenant credentials. For services that need their own conditional writes."""
    return _table()


def grading_table():
    """The GradingHistory table (env GRADING_TABLE), under the current tenant credentials."""
    return _resource().Table(os.environ["GRADING_TABLE"])


def read_session(user_id: str, session_id: str) -> dict:
    """Return the session row, or {} when it does not exist for this user."""
    _check(user_id, session_id)
    return _table().get_item(Key={"user_id": user_id, "session_id": session_id}).get("Item", {})


def read_recent_grades(user_id: str, limit: int = 5) -> list[dict]:
    """The user's latest grades, newest first. Queries GradingHistory (env GRADING_TABLE) on user_id only."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    from boto3.dynamodb.conditions import Key

    out = _resource().Table(os.environ["GRADING_TABLE"]).query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        ScanIndexForward=False,
        Limit=limit,
    )
    return out.get("Items", [])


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


_ROW_EXISTS = "attribute_exists(user_id) AND attribute_exists(session_id)"


def _is_condition_failure(exc: Exception) -> bool:
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def _check_tab(tab: str) -> None:
    if tab not in TABS:
        raise ValueError(f"unknown tab: {tab!r}")


def read_topic_coverage(user_id: str, session_id: str) -> dict:
    """Return topic_coverage for this session, or {} when none is recorded."""
    return read_session(user_id, session_id).get("topic_coverage", {})


def set_tab_status(user_id: str, session_id: str, tab: str, status: str) -> None:
    """Set one tab's status on an existing session row."""
    _check(user_id, session_id)
    _check_tab(tab)
    if status not in TAB_STATUSES:
        raise ValueError(f"unknown tab status: {status!r}")
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET tab_status.#t = :s",
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeNames={"#t": tab},
        ExpressionAttributeValues={":s": status},
    )


def begin_tab(user_id: str, session_id: str, tab: str) -> bool:
    """Mark a tab `provisioning` unless it already has cards or is in use.

    A tab that is missing, `provisioning` or `failed` is (re)started. A tab that is
    `ready`, `in_progress` or `complete` is left alone. Returns True when the tab
    should be built, so re-running provisioning never rebuilds a finished tab.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET tab_status.#t = :p",
            ConditionExpression=_ROW_EXISTS + " AND (attribute_not_exists(tab_status.#t) OR tab_status.#t IN (:p, :f))",
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues={":p": "provisioning", ":f": "failed"},
        )
    except Exception as exc:
        if _is_condition_failure(exc) and read_session(user_id, session_id):
            return False
        raise
    return True


def fail_tab(user_id: str, session_id: str, tab: str) -> bool:
    """Mark a `provisioning` (or unset) tab `failed`. A tab that is ready or further on keeps its status.

    Returns True when the status changed.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET tab_status.#t = :f",
            ConditionExpression=_ROW_EXISTS + " AND (attribute_not_exists(tab_status.#t) OR tab_status.#t = :p)",
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues={":p": "provisioning", ":f": "failed"},
        )
    except Exception as exc:
        if _is_condition_failure(exc) and read_session(user_id, session_id):
            return False
        raise
    return True


def write_tab(user_id: str, session_id: str, tab: str, cards: list, extra: dict | None = None) -> bool:
    """Append a tab's cards and mark the tab ready, in one update.

    Cards are validated first and tagged with `tab`. Returns False, writing
    nothing, when the tab is already ready, so a retried step cannot add the
    cards twice. A tab marked failed can still be written. `extra` may carry
    only `company_brief`. The session row must already exist, and its
    tab_status map must too (create_session writes an empty one).
    """
    _check(user_id, session_id)
    _check_tab(tab)
    _validate.validate("cards", {"cards": cards})
    extra = extra or {}
    if set(extra) - {"company_brief"}:
        raise ValueError("extra may only contain company_brief")
    tagged = [{**card, "tab": tab} for card in cards]
    update = "SET flashcards = list_append(if_not_exists(flashcards, :empty), :cards), tab_status.#t = :ready"
    values = {":empty": [], ":cards": tagged, ":ready": "ready"}
    if "company_brief" in extra:
        update += ", company_brief = :brief"
        values[":brief"] = extra["company_brief"]
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression=update,
            ConditionExpression=_ROW_EXISTS + " AND (attribute_not_exists(tab_status.#t) OR tab_status.#t <> :ready)",
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues=values,
        )
    except Exception as exc:
        # Already ready is a quiet no-op. A missing row still raises.
        if _is_condition_failure(exc) and read_session(user_id, session_id):
            return False
        raise
    return True


def set_mode(user_id: str, session_id: str, mode: str) -> None:
    """Change the session mode. Cards and tab status are left alone."""
    _check(user_id, session_id)
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode!r}")
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET #m = :m, last_active_at = :now",
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeNames={"#m": "mode"},
        ExpressionAttributeValues={":m": mode, ":now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
    )
