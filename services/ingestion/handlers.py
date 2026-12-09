"""Lambda entry points: two API handlers, the queue-driven indexer, and cleanup."""
import json
import logging
import uuid

from . import aws, indexer, store
from .common import (
    IngestionError,
    decode_file,
    env,
    jd_key,
    parse_json_body,
    resume_key,
    response,
    safe_filename,
    session_id_from_path,
    user_id_from_event,
)
from .extract import extract_text
from .split import read_jd_header

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_RECEIVES = 5
_MAX_TEXT = 200_000
_MAX_FIELD = 200


def _put(key: str, data: bytes, content_type: str) -> None:
    aws.s3().put_object(Bucket=env("DOCS_BUCKET"), Key=key, Body=data, ContentType=content_type)


def _guard(fn):
    def wrapper(event, context):
        try:
            return fn(event, context)
        except IngestionError as exc:
            return response(exc.status, {"error": exc.reason})
        except Exception:
            log.exception("unhandled error")
            return response(500, {"error": "internal error"})

    wrapper.__name__ = fn.__name__
    return wrapper


def _identity_provider(event: dict) -> str:
    """Federated Cognito usernames look like `google_1234`; native users have no prefix."""
    username = str(event["requestContext"]["authorizer"]["claims"].get("cognito:username", ""))
    return username.split("_", 1)[0].lower() if "_" in username else "cognito"


@_guard
def resume_upload(event, context):
    """POST /profile/resume. Body: {filename, content_base64}."""
    user_id = user_id_from_event(event)
    aws.use_tenant(user_id)
    filename, data = decode_file(parse_json_body(event))
    extract_text(filename, data)  # rejects bad files before anything is written (Req 6)
    version = store.bump_resume_version(user_id, _identity_provider(event))
    key = resume_key(user_id, version, filename)
    _put(key, data, "application/octet-stream")
    store.set_resume_key(user_id, key)
    store.set_resume_status(user_id, version, "indexing")
    return response(202, {"resume_version": version, "status": "indexing"})


def _clip(value) -> str:
    return value.strip()[:_MAX_FIELD] if isinstance(value, str) else ""


@_guard
def create_session(event, context):
    """POST /sessions. Body: {jd_text} or {filename, content_base64}, optional job_title and company."""
    user_id = user_id_from_event(event)
    aws.use_tenant(user_id)
    body = parse_json_body(event)
    if body.get("jd_text") is not None:
        text = body["jd_text"]
        if not isinstance(text, str) or not text.strip():
            raise IngestionError(422, "jd_text is empty")
        if len(text) > _MAX_TEXT:
            raise IngestionError(413, "jd_text is too long")
        filename, data = "jd.txt", text.encode("utf-8")
    else:
        filename, data = decode_file(body)
    text = extract_text(filename, data)
    title, company = read_jd_header(text)
    title = _clip(body.get("job_title")) or title
    company = _clip(body.get("company")) or company

    profile = store.get_profile(user_id)
    session_id = uuid.uuid4().hex
    key = jd_key(user_id, session_id, safe_filename(filename))
    store.put_session(
        user_id,
        session_id,
        {
            "job_title": title,
            "company": company,
            "jd_s3_key": key,
            "index_version": int(profile.get("indexed_version", 0)),
            "index_status": "indexing",
            "mode": profile.get("preferences", {}).get("default_mode", "learning"),
            "tab_status": {},
            "last_active_at": store.now(),
        },
    )
    _put(key, data, "application/octet-stream")
    return response(202, {"session_id": session_id, "job_title": title, "company": company, "status": "indexing"})


@_guard
def list_sessions(event, context):
    """GET /sessions. The caller's sessions, newest first. The user comes from the token only."""
    user_id = user_id_from_event(event)
    aws.use_tenant(user_id)
    return response(200, {"sessions": store.list_sessions(user_id)})


@_guard
def index_refresh(event, context):
    """POST /sessions/{id}/index-refresh. No body: the user comes from the token and the session from the path."""
    user_id = user_id_from_event(event)
    session_id = session_id_from_path(event)
    aws.use_tenant(user_id)
    if not store.get_session(user_id, session_id):
        raise IngestionError(404, "session not found")
    try:
        version = store.refresh_index_version(user_id, session_id)
    except store.NoNewerIndex:
        raise IngestionError(409, "There's no newer resume index to switch to yet.") from None
    return response(200, {"session_id": session_id, "index_version": version})


def index_document(event, context):
    """SQS consumer. Each record body is an EventBridge 'Object Created' event for the documents bucket."""
    for record in event.get("Records", []):
        detail = json.loads(record["body"]).get("detail") or {}
        key = (detail.get("object") or {}).get("key", "")
        if (detail.get("bucket") or {}).get("name") != env("DOCS_BUCKET"):
            log.info("indexed object: ignored")
            continue
        received = int(record.get("attributes", {}).get("ApproximateReceiveCount", "1"))
        result = indexer.process_object(
            key, context.get_remaining_time_in_millis, last_attempt=received >= MAX_RECEIVES
        )
        log.info("indexed object: %s", result)
    return {"ok": True}


def cleanup(event, context):
    user_id = event.get("user_id")
    if not user_id:
        raise ValueError("user_id is required")
    return {"removed": indexer.cleanup(user_id)}
