"""Delete a user's data (DELETE /profile).

`start_deletion` is the API entry. It takes the user id from the Cognito claims only and starts
the DeleteProfile state machine. The other handlers are its steps. Each one is safe to run
again: it lists what is left for that one user and removes it, so a retry or a second run
finds nothing and does nothing.

What goes: SessionState, GradingHistory and UserProfile rows, every file under `{user_id}/`
(resumes, JDs, audio, transcripts, spoken prompts), the user's chunk files, their Knowledge
Base vectors (through a re-sync), and open WebSocket rows.

What stays: the Cognito user. v1 does not delete the sign-in account. The person can sign in
again and start fresh, and removing the account is a separate decision for the identity pool.

The completion record holds counts and a time, never the user id or any profile data.
"""
import json
import logging
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key

from voice import audio

from . import aws
from .common import CHUNK_PREFIX, DeletionError, ResyncBusy, env, execution_name, require_user_id, response, user_id_from_event

log = logging.getLogger()
log.setLevel(logging.INFO)


def _guard(fn):
    def wrapper(event, context):
        try:
            return fn(event, context)
        except DeletionError as exc:
            return response(exc.status, {"error": exc.reason})
        except Exception:
            log.exception("unhandled error")
            return response(500, {"error": "internal error"})

    wrapper.__name__ = fn.__name__
    return wrapper


def _is(exc: Exception, name: str) -> bool:
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == name or type(exc).__name__ == name


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@_guard
def start_deletion(event, context):
    """DELETE /profile. Returns 202 while the data is removed in the background.

    No body is read. A second request while a run is going returns the same 202.
    """
    user_id = user_id_from_event(event)
    arn = env("DELETE_STATE_MACHINE_ARN")
    sm = aws.stepfunctions()
    payload = json.dumps({"user_id": user_id})
    try:
        sm.start_execution(stateMachineArn=arn, name=execution_name(user_id), input=payload)
    except Exception as exc:
        if not _is(exc, "ExecutionAlreadyExists"):
            raise
        run_arn = arn.replace(":stateMachine:", ":execution:") + ":" + execution_name(user_id)
        if sm.describe_execution(executionArn=run_arn)["status"] != "RUNNING":
            # An earlier deletion finished and the person has since signed in and added data again.
            stamp = _now().replace(":", "").replace("-", "")
            try:
                sm.start_execution(stateMachineArn=arn, name=execution_name(user_id, stamp), input=payload)
            except Exception as again:
                if not _is(again, "ExecutionAlreadyExists"):
                    raise
    return response(202, {"status": "deleting"})


# State machine steps. Each takes {"user_id": ...} and returns counts only.


def _query_keys(table, user_id: str, key_names: list[str], index: str | None = None) -> list[dict]:
    kwargs = {
        "KeyConditionExpression": Key("user_id").eq(user_id),
        "ProjectionExpression": ", ".join(f"#k{i}" for i in range(len(key_names))),
        "ExpressionAttributeNames": {f"#k{i}": n for i, n in enumerate(key_names)},
    }
    if index:
        kwargs["IndexName"] = index
    else:
        kwargs["ConsistentRead"] = True
    items, start = [], None
    while True:
        page = table.query(**kwargs, **({"ExclusiveStartKey": start} if start else {}))
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _delete_rows(table_name: str, user_id: str, key_names: list[str], index: str | None = None) -> int:
    table = aws.dynamodb().Table(table_name)
    keys = [{k: item[k] for k in key_names} for item in _query_keys(table, user_id, key_names, index)]
    for key in keys:
        table.delete_item(Key=key)
    return len(keys)


def stop_executions(event, context=None):
    """Stop the user's running provisioning, grading and answer runs, so nothing writes the rows back."""
    user_id = require_user_id(event.get("user_id"))
    sm, stopped = aws.stepfunctions(), 0
    for machine in env("WORKFLOW_ARNS").split(","):
        token = None
        while True:
            page = sm.list_executions(
                stateMachineArn=machine, statusFilter="RUNNING", **({"nextToken": token} if token else {})
            )
            for run in page.get("executions", []):
                described = sm.describe_execution(executionArn=run["executionArn"])
                try:
                    owner = json.loads(described.get("input") or "{}").get("user_id")
                except ValueError:
                    owner = None
                if owner == user_id:
                    sm.stop_execution(
                        executionArn=run["executionArn"], error="ProfileDeleted", cause="The user deleted their data"
                    )
                    stopped += 1
            token = page.get("nextToken")
            if not token:
                break
    return {"stopped": stopped}


def delete_rows(event, context=None):
    """SessionState, GradingHistory and UserProfile rows for the user."""
    user_id = require_user_id(event.get("user_id"))
    sessions = _delete_rows(env("SESSION_TABLE"), user_id, ["user_id", "session_id"])
    grades = _delete_rows(env("GRADING_TABLE"), user_id, ["user_id", "graded_at"])
    old = aws.dynamodb().Table(env("USER_PROFILE_TABLE")).delete_item(Key={"user_id": user_id}, ReturnValues="ALL_OLD")
    return {"sessions": sessions, "grades": grades, "profile": int("Attributes" in old)}


def _delete_prefix(prefix: str) -> int:
    client, bucket, removed = aws.s3(), env("DOCS_BUCKET"), 0
    while True:
        page = client.list_objects_v2(Bucket=bucket, Prefix=prefix)
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if not keys:
            return removed
        out = client.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
        if out.get("Errors"):
            # Raising lets the state machine retry, rather than listing the same keys forever.
            raise RuntimeError(f"could not delete {len(out['Errors'])} objects")
        removed += len(keys)


def delete_files(event, context=None):
    """Every object under `{user_id}/`: resumes, JDs, audio, transcripts and spoken prompts."""
    user_id = require_user_id(event.get("user_id"))
    removed = audio.delete_audio(user_id)
    return {"files": removed + _delete_prefix(f"{user_id}/")}


def delete_vectors(event, context=None):
    """Delete the user's chunk files, then start a sync so the Knowledge Base drops their vectors.

    If another sync is running, raise ResyncBusy. The state machine waits and retries, because
    a sync that started before the files went would still hold the old vectors.
    """
    user_id = require_user_id(event.get("user_id"))
    removed = _delete_prefix(f"{CHUNK_PREFIX}{user_id}/")
    try:
        aws.bedrock_agent().start_ingestion_job(knowledgeBaseId=env("KNOWLEDGE_BASE_ID"), dataSourceId=env("DATA_SOURCE_ID"))
    except Exception as exc:
        if _is(exc, "ConflictException"):
            raise ResyncBusy("a sync is already running") from None
        raise
    return {"chunks": removed}


def delete_connections(event, context=None):
    """The user's open WebSocket rows."""
    user_id = require_user_id(event.get("user_id"))
    return {"connections": _delete_rows(env("CONNECTIONS_TABLE"), user_id, ["connection_id"], index="user_id-index")}


def record_completion(event, context=None):
    """Log that a deletion finished. The input is counts from earlier steps, never the user id."""
    record = {"event": "profile_deleted", "status": "complete", "completed_at": _now(), "counts": event.get("counts", {})}
    log.info(json.dumps(record))
    return record


def record_failure(event, context=None):
    """Log that a deletion failed, with no user data. The run can be started again."""
    record = {"event": "profile_deleted", "status": "failed", "failed_at": _now()}
    log.error(json.dumps(record))
    return record
