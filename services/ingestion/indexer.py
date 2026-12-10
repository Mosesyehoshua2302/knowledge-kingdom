"""Write chunk files, run the Knowledge Base ingestion job, record the outcome."""
import json
import logging
import os
import time

from . import aws, notify, retention, store
from .common import JD_VERSION, IngestionError, chunk_key, chunk_root, env, parse_upload_key
from .extract import extract_text
from .split import Chunk, split_jd, split_resume

log = logging.getLogger(__name__)
POLL_SECONDS = 5
SAFETY_MS = 30_000


class Retry(Exception):
    """A temporary problem. The message goes back to the queue."""


def write_chunks(user_id: str, chunks: list[Chunk]) -> int:
    """Write each chunk as `.txt` plus a `.metadata.json` sidecar (Bedrock's format)."""
    if not user_id:
        raise ValueError("user_id is required")
    s3 = aws.s3()
    bucket = env("DOCS_BUCKET")
    for c in chunks:
        if c.metadata.get("user_id") != user_id:
            raise ValueError("chunk metadata user_id does not match")
        key = chunk_key(user_id, c.chunk_id)
        s3.put_object(Bucket=bucket, Key=key, Body=c.text.encode("utf-8"), ContentType="text/plain")
        sidecar = json.dumps({"metadataAttributes": c.metadata}).encode()
        s3.put_object(Bucket=bucket, Key=f"{key}.metadata.json", Body=sidecar, ContentType="application/json")
    return len(chunks)


def _start_job(remaining_ms) -> str:
    agent = aws.bedrock_agent()
    while True:
        try:
            out = agent.start_ingestion_job(knowledgeBaseId=env("KNOWLEDGE_BASE_ID"), dataSourceId=env("DATA_SOURCE_ID"))
            return out["ingestionJob"]["ingestionJobId"]
        except agent.exceptions.ConflictException:
            # Another job is running. Wait and start our own so our chunks are included.
            if remaining_ms() < SAFETY_MS + POLL_SECONDS * 1000:
                raise Retry("a previous ingestion job is still running") from None
            time.sleep(POLL_SECONDS)


def run_ingestion(remaining_ms) -> tuple[bool, str]:
    """Start a job and wait. Returns (ok, reason)."""
    job_id = _start_job(remaining_ms)
    agent = aws.bedrock_agent()
    while True:
        job = agent.get_ingestion_job(
            knowledgeBaseId=env("KNOWLEDGE_BASE_ID"), dataSourceId=env("DATA_SOURCE_ID"), ingestionJobId=job_id
        )["ingestionJob"]
        status = job["status"]
        if status == "COMPLETE":
            failed = int(job.get("statistics", {}).get("numberOfDocumentsFailed", 0))
            return (failed == 0, f"{failed} chunk files failed to index" if failed else "")
        if status in ("FAILED", "STOPPED"):
            return False, "; ".join(job.get("failureReasons", [])) or f"ingestion job {status.lower()}"
        if remaining_ms() < SAFETY_MS:
            raise Retry("ingestion job is taking too long")
        time.sleep(POLL_SECONDS)


def finish(user_id: str, target: dict, ok: bool, reason: str = "") -> None:
    """Ingestion-complete handling: set the status, notify, and start retention (Req 4, 5, 8)."""
    if target["kind"] == "resume":
        v = target["version"]
        if ok:
            store.mark_resume_ready(user_id, v)
            # Before the refresh flag, so a session that had no index yet is not offered a "refresh" to this same version.
            _start_waiting_sessions(user_id, v)
            # Recorded even when someone is online, so a declined refresh is offered again at the next open (Req 5).
            _remember_refresh(user_id, v)
            notify.push(user_id, "reindex_ready", {"version": v})
            _start_cleanup(user_id)
        else:
            store.set_resume_status(user_id, v, "failed", reason)
            notify.push(user_id, "index_failed", {"source_type": "resume", "version": v})
    else:
        sid = target["session_id"]
        try:
            if ok:
                store.set_session_status(user_id, sid, "ready")
                _start_provisioning(user_id, sid)
            else:
                store.set_session_status(user_id, sid, "failed", reason)
                notify.push(user_id, "index_failed", {"source_type": "jd", "session_id": sid})
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
            # The session was deleted while it was being indexed. Nothing to record, and no orphan files stay.
            _drop_session_chunks(user_id, sid)


def _remember_refresh(user_id: str, version: int) -> None:
    """Flag the user's older sessions so the refresh is offered when they open. Never fails indexing."""
    try:
        store.set_pending_index_version(user_id, version)
    except Exception:
        log.exception("could not record the pending index version")


def _start_provisioning(user_id: str, session_id: str) -> None:
    """Start the ProvisionSession state machine for a session whose JD is indexed.

    Skipped when the machine is not configured or the session has no resume
    index yet (index_version 0). In that case provisioning starts when the resume
    finishes (see _start_waiting_sessions). The execution is named after the session, so
    a duplicate start is rejected by Step Functions. Nothing here may fail indexing.
    """
    if not os.environ.get("PROVISION_STATE_MACHINE_ARN"):
        return
    try:
        session = store.get_session(user_id, session_id)
        index_version = int(session.get("index_version", 0))
        if index_version < 1:
            log.info("session %s has no resume index yet, not provisioning", session_id)
            return
        _start_execution(user_id, session_id, index_version)
    except Exception:
        log.exception("could not start provisioning for session %s", session_id)


def _start_execution(user_id: str, session_id: str, index_version: int) -> None:
    sfn = aws.stepfunctions()
    try:
        sfn.start_execution(
            stateMachineArn=os.environ["PROVISION_STATE_MACHINE_ARN"],
            name=session_id,
            input=json.dumps({"user_id": user_id, "session_id": session_id, "index_version": index_version}),
        )
    except sfn.exceptions.ExecutionAlreadyExists:
        log.info("provisioning already started for session %s", session_id)


def _start_waiting_sessions(user_id: str, version: int) -> None:
    """A resume version just finished: start provisioning for this user's sessions that were waiting.

    A waiting session has a ready JD index and no tab started. One that had no resume
    index (index_version below 1) takes this version; one that already has an index keeps
    it. Only this user's sessions are read. Nothing here may fail indexing.
    """
    if not os.environ.get("PROVISION_STATE_MACHINE_ARN"):
        return
    try:
        waiting = store.sessions_waiting_for_provisioning(user_id)
    except Exception:
        log.exception("could not list sessions waiting for provisioning")
        return
    for session in waiting:
        session_id = session["session_id"]
        try:
            index_version = int(session.get("index_version", 0))
            if index_version < 1:
                index_version = store.set_index_version_if_unset(user_id, session_id, version)
            _start_execution(user_id, session_id, index_version)
        except Exception:
            log.exception("could not start provisioning for session %s", session_id)


def _start_cleanup(user_id: str) -> None:
    aws.lambda_client().invoke(
        FunctionName=env("CLEANUP_FUNCTION"),
        InvocationType="Event",
        Payload=json.dumps({"user_id": user_id}).encode(),
    )


def _drop_session_chunks(user_id: str, session_id: str) -> None:
    """Remove a session's chunk files and start a sync so the Knowledge Base drops their vectors."""
    s3, bucket, prefix = aws.s3(), env("DOCS_BUCKET"), chunk_root(user_id, "jd", session_id)
    while True:
        keys = [{"Key": o["Key"]} for o in s3.list_objects_v2(Bucket=bucket, Prefix=prefix).get("Contents", [])]
        if not keys:
            break
        s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
    try:
        aws.bedrock_agent().start_ingestion_job(knowledgeBaseId=env("KNOWLEDGE_BASE_ID"), dataSourceId=env("DATA_SOURCE_ID"))
    except Exception:
        log.info("could not start a sync after dropping chunks of a deleted session")


def process_object(key: str, remaining_ms, last_attempt: bool = False) -> str:
    """Index one uploaded document. Returns what happened, for logs and tests."""
    target = parse_upload_key(key)
    if target is None:
        return "ignored"
    user_id = target["user_id"]
    try:
        body = aws.s3().get_object(Bucket=env("DOCS_BUCKET"), Key=key)["Body"].read()
        text = extract_text(key.rsplit("/", 1)[-1], body)
        if target["kind"] == "resume":
            store.set_resume_status(user_id, target["version"], "indexing")
            chunks = split_resume(user_id, target["version"], text)
        else:
            session = store.get_session(user_id, target["session_id"])
            if not session:
                return "ignored"
            chunks = split_jd(user_id, target["session_id"], JD_VERSION, text)
        if not chunks:
            raise IngestionError(422, "no sections found to index")
        write_chunks(user_id, chunks)
        if target["kind"] == "jd" and not store.get_session(user_id, target["session_id"]):
            # The session was deleted while its JD was being split. Take the chunk files back so none are orphaned.
            _drop_session_chunks(user_id, target["session_id"])
            return "ignored"
        ok, reason = run_ingestion(remaining_ms)
    except Retry as exc:
        if not last_attempt:
            raise
        finish(user_id, target, False, str(exc))
        return "failed"
    except IngestionError as exc:
        finish(user_id, target, False, exc.reason)
        return "failed"
    except Exception as exc:
        log.exception("indexing failed")
        if not last_attempt:
            raise
        finish(user_id, target, False, type(exc).__name__)
        return "failed"
    finish(user_id, target, ok, reason)
    return "ready" if ok else "failed"


def cleanup(user_id: str) -> list[int]:
    """Delete old resume versions, then re-sync so their vectors are removed."""
    removed = retention.enforce(user_id)
    if removed:
        agent = aws.bedrock_agent()
        try:
            agent.start_ingestion_job(knowledgeBaseId=env("KNOWLEDGE_BASE_ID"), dataSourceId=env("DATA_SOURCE_ID"))
        except agent.exceptions.ConflictException:
            # Lambda retries async invokes twice. Any later ingestion job also
            # removes the deleted chunks, since each job syncs the whole source.
            raise Retry("an ingestion job is running") from None
    return removed
