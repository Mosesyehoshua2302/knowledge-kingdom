"""Typed helpers for SessionState. Every function takes user_id (and session_id) first."""
import functools
import hashlib
import os
import time
from . import open_cards as _open
from . import validate as _validate

TABS = ("technical", "behavioral", "experience", "company")
TAB_STATUSES = ("awaiting_focus", "provisioning", "ready", "in_progress", "complete", "submitted", "failed")
MODES = ("learning", "grill")
START_STEP = "Getting started"
MAX_PROGRESS = 99  # 100% is only ever shown once the tab is ready
# Set on a session row the moment its deletion starts. Every writer below refuses a row that has it,
# and read_session reports such a row as missing, so a session being deleted is never written to or served.
DELETING = "deleting"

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


_ROW_EXISTS = f"attribute_exists(user_id) AND attribute_exists(session_id) AND attribute_not_exists({DELETING})"


def _is_condition_failure(exc: Exception) -> bool:
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def read_session(user_id: str, session_id: str) -> dict:
    """Return the session row, or {} when it does not exist for this user or is being deleted."""
    row = read_session_any(user_id, session_id)
    return {} if row.get(DELETING) else row


def read_session_any(user_id: str, session_id: str) -> dict:
    """The session row even when it is being deleted. Only the deletion route needs this."""
    _check(user_id, session_id)
    return _table().get_item(Key={"user_id": user_id, "session_id": session_id}).get("Item", {})


def mark_deleting(user_id: str, session_id: str) -> bool:
    """Flag the user's own session as being deleted. False when there is no such session.
    Safe to repeat. The condition stops the call from creating a row, and last_active_at is left alone.
    """
    _check(user_id, session_id)
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET #d = if_not_exists(#d, :now)",
            ConditionExpression="attribute_exists(user_id) AND attribute_exists(session_id)",
            ExpressionAttributeNames={"#d": DELETING},
            ExpressionAttributeValues={":now": _now()},
        )
    except Exception as exc:
        if _is_condition_failure(exc):
            return False
        raise
    return True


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
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeValues={":g": payload},
    )


def _check_tab(tab: str) -> None:
    if tab not in TABS:
        raise ValueError(f"unknown tab: {tab!r}")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _is_missing_map(exc: Exception) -> bool:
    """DynamoDB's answer to SET a.b when the map `a` does not exist."""
    error = getattr(exc, "response", {}).get("Error", {})
    return error.get("Code") == "ValidationException" and "document path" in error.get("Message", "")


def _update_with_progress(**kwargs) -> None:
    """update_item for an expression that sets `tab_progress.<tab>`.

    Sessions made before progress existed have no `tab_progress` map, and DynamoDB
    cannot set a key inside a missing map. On that error the map is created (only
    when absent, only on an existing row) and the update runs once more.
    """
    try:
        _table().update_item(**kwargs)
    except Exception as exc:
        if not _is_missing_map(exc):
            raise
        _table().update_item(
            Key=kwargs["Key"],
            UpdateExpression="SET tab_progress = if_not_exists(tab_progress, :e)",
            ConditionExpression=_ROW_EXISTS,
            ExpressionAttributeValues={":e": {}},
        )
        _table().update_item(**kwargs)


def read_topic_coverage(user_id: str, session_id: str) -> dict:
    """Return topic_coverage for this session, or {} when none is recorded."""
    return read_session(user_id, session_id).get("topic_coverage", {})


def read_backup_cards(user_id: str, session_id: str, tab: str) -> list:
    """Reserve cards stored with a tab (Technical validation uses them). [] when there are none."""
    _check_tab(tab)
    return [c for c in read_session(user_id, session_id).get("backup_cards", []) if c.get("tab") == tab]
def write_focus_topics(user_id: str, session_id: str, topics: dict) -> None:
    """Store the pickable topics on the user's own session row, once.

    `if_not_exists` keeps the topics (and so their ids) from the first run when the step reruns, and the
    call never touches `focus`, so a saved pick survives a rerun. The row must exist and not be deleting.
    """
    _check(user_id, session_id)
    _validate.validate("focus_topics", topics)
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET focus_topics = if_not_exists(focus_topics, :t)",
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeValues={":t": topics},
    )


FOCUS_TABS = ("technical", "behavioral", "experience")
FOCUS_DEFAULT_COUNT, FOCUS_MIN_COUNT, FOCUS_MAX_COUNT = 10, 4, 24
# What `use_defaults` stores: no topics and the default count, for each tab the user can pick for. Copy before changing.
DEFAULT_FOCUS = {tab: {"topic_ids": [], "count": FOCUS_DEFAULT_COUNT} for tab in FOCUS_TABS}
def set_focus(user_id: str, session_id: str, focus: dict) -> None:
    """Save the user's pick (`focus{tab: {topic_ids, count}}`) and stamp `focus_chosen_at`.
    The whole map is replaced, so the caller passes every tab. The row must exist and not be deleting.
    The pick is written before the build is released, so the build reads it from the row.
    """
    _check(user_id, session_id)
    if set(focus) != set(FOCUS_TABS):
        raise ValueError("focus must cover technical, behavioral and experience")
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET focus = :f, focus_chosen_at = :now, last_active_at = :now",
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeValues={":f": focus, ":now": _now()},
    )
def store_focus_token(user_id: str, session_id: str, token: str) -> None:
    """Keep the Step Functions task token the build is waiting on. Internal: no response ever carries it."""
    _check(user_id, session_id)
    if not isinstance(token, str) or not token.strip():
        raise ValueError("token is required")
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET focus_task_token = :t",
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeValues={":t": token},
    )
def read_focus_token(user_id: str, session_id: str) -> str | None:
    """The stored task token, or None."""
    return read_session(user_id, session_id).get("focus_task_token") or None
def clear_focus_token(user_id: str, session_id: str, token: str | None = None) -> bool:
    """Remove the task token. With `token` only that value is removed, so a newer token is never wiped.
    Returns True when a token was removed. A missing or deleting row is a quiet False.
    """
    _check(user_id, session_id)
    kwargs = {}
    condition = _ROW_EXISTS + " AND attribute_exists(focus_task_token)"
    if token is not None:
        condition += " AND focus_task_token = :t"
        kwargs["ExpressionAttributeValues"] = {":t": token}
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="REMOVE focus_task_token",
            ConditionExpression=condition,
            **kwargs,
        )
    except Exception as exc:
        if _is_condition_failure(exc):
            return False
        raise
    return True
def mark_awaiting_focus(user_id: str, session_id: str, tabs: list) -> list:
    """Move the given tabs from `provisioning` to `awaiting_focus`. Returns the tabs that are now awaiting.
    A tab already awaiting stays so (a retried step is harmless). A tab in any other status is left alone.
    """
    _check(user_id, session_id)
    awaiting = []
    for tab in tabs:
        _check_tab(tab)
        try:
            _table().update_item(
                Key={"user_id": user_id, "session_id": session_id},
                UpdateExpression="SET tab_status.#t = :a",
                ConditionExpression=_ROW_EXISTS + " AND tab_status.#t IN (:p, :a)",
                ExpressionAttributeNames={"#t": tab},
                ExpressionAttributeValues={":p": "provisioning", ":a": "awaiting_focus"},
            )
            awaiting.append(tab)
        except Exception as exc:
            if not _is_condition_failure(exc):
                raise
    return awaiting
def release_focus(user_id: str, session_id: str, plan: dict) -> dict:
    """Start the tabs that were waiting for the pick and return the plan for the build that follows.
    A planned tab that is `awaiting_focus` goes back to `provisioning` (its percent is kept, its
    `updated_at` is renewed so the wait is not read as a stall). A planned tab that is still
    `provisioning` stays planned. Any other planned tab (for example `failed` after the wait expired)
    drops out of the plan. A session that is gone or deleting plans nothing.
    """
    _check(user_id, session_id)
    session = read_session(user_id, session_id)
    status = session.get("tab_status") or {}
    progress = session.get("tab_progress") or {}
    out = dict(plan)
    for tab in FOCUS_TABS:
        if not plan.get(tab):
            continue
        current = status.get(tab)
        if current == "awaiting_focus":
            have = progress.get(tab) or {}
            value = {"percent": have.get("percent", 0), "step": have.get("step", START_STEP), "updated_at": _now()}
            try:
                _update_with_progress(
                    Key={"user_id": user_id, "session_id": session_id},
                    UpdateExpression="SET tab_status.#t = :p, tab_progress.#t = :v REMOVE focus_task_token",
                    ConditionExpression=_ROW_EXISTS + " AND tab_status.#t = :a",
                    ExpressionAttributeNames={"#t": tab},
                    ExpressionAttributeValues={":p": "provisioning", ":a": "awaiting_focus", ":v": value},
                )
            except Exception as exc:
                if not _is_condition_failure(exc):
                    raise
                out[tab] = False
        elif current != "provisioning":
            out[tab] = False
    if session:
        clear_focus_token(user_id, session_id)
    return out
def expire_focus(user_id: str, session_id: str) -> list:
    """The wait ended with no pick: every `awaiting_focus` tab becomes `failed` and the token is dropped.
    Returns the tabs that were failed. The retry route works on them as it does on any failed tab.
    """
    _check(user_id, session_id)
    failed = []
    for tab in FOCUS_TABS:
        try:
            _table().update_item(
                Key={"user_id": user_id, "session_id": session_id},
                UpdateExpression="SET tab_status.#t = :f",
                ConditionExpression=_ROW_EXISTS + " AND tab_status.#t = :a",
                ExpressionAttributeNames={"#t": tab},
                ExpressionAttributeValues={":a": "awaiting_focus", ":f": "failed"},
            )
            failed.append(tab)
        except Exception as exc:
            if not _is_condition_failure(exc):
                raise
    clear_focus_token(user_id, session_id)
    return failed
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
    A started tab begins again at 0% in `tab_progress`, which also stamps `updated_at`.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    try:
        _update_with_progress(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET tab_status.#t = :p, tab_progress.#t = :start",
            ConditionExpression=_ROW_EXISTS + " AND (attribute_not_exists(tab_status.#t) OR tab_status.#t IN (:p, :f))",
            ExpressionAttributeNames={"#t": tab},
            ExpressionAttributeValues={
                ":p": "provisioning",
                ":f": "failed",
                ":start": {"percent": 0, "step": START_STEP, "updated_at": _now()},
            },
        )
    except Exception as exc:
        if _is_condition_failure(exc) and read_session_any(user_id, session_id):
            return False
        raise
    return True


REBUILD_TRIES = 3


def begin_rebuild(user_id: str, session_id: str, tab: str) -> bool:
    """Start a one-tab rebuild after a focus or count change. Returns True when the tab should be built.
    A `ready` or `in_progress` tab drops its open cards (see open_cards.is_open) and, for Technical, its reserve cards.
    Answered cards and their attempts stay. The tab goes to `provisioning` at 0%. The write is conditional on the
    card list read, so an answer given in between makes it read again (up to REBUILD_TRIES times). A tab that is
    already `provisioning` is left as it is and built (this step ran twice). Any other status returns False.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    for _ in range(REBUILD_TRIES):
        session = read_session(user_id, session_id)
        if not session:
            return False
        current = (session.get("tab_status") or {}).get(tab)
        if current == "provisioning":
            return True
        if current not in ("ready", "in_progress"):
            return False
        old = session.get("flashcards") or []
        applied = _open.applied_card_ids(session)
        kept = [c for c in old if not (c.get("tab") == tab and _open.is_open(c, applied))]
        update = "SET flashcards = :new, tab_status.#t = :p, tab_progress.#t = :start"
        values = {
            ":new": kept,
            ":old": old,
            ":p": "provisioning",
            ":start": {"percent": 0, "step": START_STEP, "updated_at": _now()},
            ":ready": "ready",
            ":prog": "in_progress",
        }
        condition = _ROW_EXISTS + " AND flashcards = :old AND tab_status.#t IN (:ready, :prog)"
        backups = session.get("backup_cards")
        if backups:
            update += ", backup_cards = :backups"
            condition += " AND backup_cards = :oldbackups"
            values[":backups"] = [c for c in backups if c.get("tab") != tab]
            values[":oldbackups"] = backups
        try:
            _update_with_progress(
                Key={"user_id": user_id, "session_id": session_id},
                UpdateExpression=update,
                ConditionExpression=condition,
                ExpressionAttributeNames={"#t": tab},
                ExpressionAttributeValues=values,
            )
        except Exception as exc:
            if _is_condition_failure(exc):
                continue
            raise
        return True
    return False


def set_progress(user_id: str, session_id: str, tab: str, percent: int, step: str) -> bool:
    """Record how far one tab has got: `tab_progress.<tab> = {percent, step, updated_at}`.

    Only a tab that is `provisioning` (or unset) is touched, so a ready tab is never
    overwritten. The percent can only go up: an equal or lower value is skipped, which
    also makes a retried step harmless. It is capped at 99 because 100 means ready.
    Returns True when the value was written.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
        raise ValueError("percent must be a whole number from 0 to 100")
    if not isinstance(step, str) or not step.strip():
        raise ValueError("step is required")
    percent = min(percent, MAX_PROGRESS)
    try:
        _update_with_progress(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET tab_progress.#t = :v",
            ConditionExpression=(
                _ROW_EXISTS
                + " AND (attribute_not_exists(tab_status.#t) OR tab_status.#t = :p)"
                + " AND (attribute_not_exists(tab_progress.#t.#pct) OR tab_progress.#t.#pct < :pct)"
            ),
            ExpressionAttributeNames={"#t": tab, "#pct": "percent"},
            ExpressionAttributeValues={
                ":p": "provisioning",
                ":pct": percent,
                ":v": {"percent": percent, "step": step.strip()[:80], "updated_at": _now()},
            },
        )
    except Exception as exc:
        if _is_condition_failure(exc) and read_session_any(user_id, session_id):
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
        if _is_condition_failure(exc) and read_session_any(user_id, session_id):
            return False
        raise
    return True


def write_tab(
    user_id: str, session_id: str, tab: str, cards: list, extra: dict | None = None, backups: list | None = None
) -> bool:
    """Append a tab's cards and mark the tab ready, in one update.

    Cards are validated first and tagged with `tab`. Returns False, writing
    nothing, when the tab is already ready, so a retried step cannot add the
    cards twice. A tab marked failed can still be written. `extra` may carry
    only `company_brief`. The session row must already exist, and its
    tab_status map must too (create_session writes an empty one).
    `backups` are reserve cards for Technical validation. They are checked like cards,
    tagged with `tab` and kept under `backup_cards` on the row, which the client never sees.
    """
    _check(user_id, session_id)
    _check_tab(tab)
    _validate.validate("cards", {"cards": cards})
    if backups:
        _validate.validate("cards", {"cards": backups})
    extra = extra or {}
    if set(extra) - {"company_brief"}:
        raise ValueError("extra may only contain company_brief")
    tagged = [{**card, "tab": tab} for card in cards]
    update = "SET flashcards = list_append(if_not_exists(flashcards, :empty), :cards), tab_status.#t = :ready"
    values = {":empty": [], ":cards": tagged, ":ready": "ready"}
    if "company_brief" in extra:
        update += ", company_brief = :brief"
        values[":brief"] = extra["company_brief"]
    if backups:
        update += ", backup_cards = list_append(if_not_exists(backup_cards, :empty), :backups)"
        values[":backups"] = [{**card, "tab": tab} for card in backups]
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
        if _is_condition_failure(exc) and read_session_any(user_id, session_id):
            return False
        raise
    return True


def replace_open_cards(user_id: str, session_id: str, replacements: list, validation_log: dict | None = None) -> bool:
    """Swap in new versions of cards that are still untouched, in one conditional update.
    `replacements` is a list of (index, card) pairs, where the index is the card's place in
    `flashcards` as last read. Every pair is guarded by the card id, the Technical tab, status
    `not_started` and no hint used, so a card the user started in the meantime makes the whole
    write fail (returns False and writes nothing) and the caller reads again. `validation_log`
    replaces the whole `validation_log` map.
    """
    _check(user_id, session_id)
    if not replacements and validation_log is None:
        return True
    sets, conditions = [], [_ROW_EXISTS]
    names, values = {}, {}
    if replacements:
        names = {"#st": "status", "#tab": "tab", "#cid": "card_id", "#hu": "hint_used"}
        values = {":ns": "not_started", ":tech": "technical", ":false": False}
    for n, (index, card) in enumerate(replacements):
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("index must be a whole number")
        ref = f"flashcards[{index}]"
        sets.append(f"{ref} = :c{n}")
        conditions.append(
            f"({ref}.#cid = :id{n} AND {ref}.#tab = :tech AND {ref}.#st = :ns"
            f" AND (attribute_not_exists({ref}.#hu) OR {ref}.#hu = :false))"
        )
        values[f":c{n}"] = card
        values[f":id{n}"] = card["card_id"]
    if validation_log is not None:
        sets.append("validation_log = :log")
        values[":log"] = validation_log
    try:
        _table().update_item(
            Key={"user_id": user_id, "session_id": session_id},
            UpdateExpression="SET " + ", ".join(sets),
            ConditionExpression=" AND ".join(conditions),
            **({"ExpressionAttributeNames": names} if names else {}),
            ExpressionAttributeValues=values,
        )
    except Exception as exc:
        if _is_condition_failure(exc) and read_session_any(user_id, session_id):
            return False
        raise
    return True
def update_session(user_id: str, session_id: str, mode: str | None = None, title: str | None = None) -> None:
    """Change the mode and/or the title in one update, and move last_active_at.
    Cards, grades and tab status are left alone. The row must exist and not be deleting.
    """
    _check(user_id, session_id)
    if mode is None and title is None:
        raise ValueError("mode or title is required")
    sets, names, values = ["last_active_at = :now"], {}, {":now": _now()}
    if mode is not None:
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode!r}")
        sets.append("#m = :m")
        names["#m"] = "mode"
        values[":m"] = mode
    if title is not None:
        sets.append("#ti = :ti")
        names["#ti"] = "title"
        values[":ti"] = _validate.clean_title(title)
    kwargs = {"ExpressionAttributeNames": names} if names else {}
    _table().update_item(
        Key={"user_id": user_id, "session_id": session_id},
        UpdateExpression="SET " + ", ".join(sets),
        ConditionExpression=_ROW_EXISTS,
        ExpressionAttributeValues=values,
        **kwargs,
    )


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
