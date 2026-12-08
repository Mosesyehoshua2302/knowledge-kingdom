"""Shared constants, errors and key layout for the ingestion service."""
import base64
import binascii
import json
import os
import re

MAX_BYTES = 4 * 1024 * 1024
ALLOWED_EXTENSIONS = (".pdf", ".docx", ".txt")

# Chunk files live outside the per-user prefixes so the Knowledge Base data
# source can include just this prefix and never read audio or raw uploads.
CHUNK_PREFIX = "chunks/"

# A session has one JD, so JD chunks are always version 1. A session's
# `index_version` refers to the resume index only.
JD_VERSION = 1

_USER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")


class IngestionError(Exception):
    """An error the caller can fix. `status` is the HTTP code to return."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"environment variable {name} is not set")
    return value


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def user_id_from_event(event: dict) -> str:
    """The Cognito `sub` claim set by the API Gateway authorizer."""
    try:
        sub = event["requestContext"]["authorizer"]["claims"]["sub"]
    except (KeyError, TypeError):
        raise IngestionError(401, "missing user identity") from None
    if not isinstance(sub, str) or not _USER_ID.match(sub):
        raise IngestionError(401, "invalid user identity")
    return sub


def session_id_from_path(event: dict) -> str:
    """The `{id}` path parameter, or a 404 when it is missing or not a plain id."""
    value = (event.get("pathParameters") or {}).get("id")
    if not isinstance(value, str) or not _ID.match(value):
        raise IngestionError(404, "session not found")
    return value


def parse_json_body(event: dict) -> dict:
    raw = event.get("body")
    if not raw:
        raise IngestionError(400, "request body is empty")
    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            raise IngestionError(400, "request body is not valid") from None
    try:
        body = json.loads(raw)
    except ValueError:
        raise IngestionError(400, "request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise IngestionError(400, "request body must be a JSON object")
    return body


def decode_file(body: dict) -> tuple[str, bytes]:
    """Read `filename` and `content_base64` from a request body and check the size."""
    filename = body.get("filename")
    content = body.get("content_base64")
    if not isinstance(filename, str) or not isinstance(content, str):
        raise IngestionError(400, "filename and content_base64 are required")
    # base64 is 4 chars per 3 bytes, so reject early without decoding a huge string.
    if len(content) > (MAX_BYTES * 4) // 3 + 8:
        raise IngestionError(413, "file is larger than 4 MB")
    try:
        data = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError):
        raise IngestionError(400, "content_base64 is not valid base64") from None
    if len(data) > MAX_BYTES:
        raise IngestionError(413, "file is larger than 4 MB")
    return safe_filename(filename), data


def safe_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = _SAFE_NAME.sub("_", base).strip(".")
    return base or "upload"


def resume_key(user_id: str, version: int, filename: str) -> str:
    return f"{user_id}/resume/v{version}/{filename}"


def jd_key(user_id: str, session_id: str, filename: str) -> str:
    return f"{user_id}/jd/{session_id}/{filename}"


def chunk_root(user_id: str, source_type: str, ref) -> str:
    """Folder for one resume version (`ref` = version) or one session's JD (`ref` = session_id).

    Chunk keys sit under `chunks/`, which the upload event rule leaves out, and
    `parse_upload_key` refuses them too, so the indexer never indexes its own output.
    """
    if source_type == "resume":
        return f"{CHUNK_PREFIX}{user_id}/resume-v{ref}/"
    return f"{CHUNK_PREFIX}{user_id}/jd-{ref}/"


def chunk_key(user_id: str, chunk_id: str) -> str:
    """Object key for a chunk, derived from its id (the context_pointer)."""
    kind, ref, rest = chunk_id.split(":", 2)
    ref = ref.removeprefix("v") if kind == "resume" else ref
    return chunk_root(user_id, kind, ref) + rest.replace(":", "/") + ".txt"


_RESUME_KEY = re.compile(r"^(?P<user>[^/]+)/resume/v(?P<version>\d+)/[^/]+$")
_JD_KEY = re.compile(r"^(?P<user>[^/]+)/jd/(?P<session>[^/]+)/[^/]+$")


def parse_upload_key(key: str) -> dict | None:
    """Describe an uploaded document key, or return None for any other key.

    Only `{user_id}/resume/v{n}/{file}` and `{user_id}/jd/{session_id}/{file}`
    count. The event rule is broad on purpose (see infra/stacks/ingestion.py),
    so this is the real filter: chunks, audio, transcripts and Polly files all
    come back as None.
    """
    key = key if isinstance(key, str) else ""
    m = _RESUME_KEY.match(key)
    if m and _valid_user(m["user"]):
        return {"kind": "resume", "user_id": m["user"], "version": int(m["version"])}
    m = _JD_KEY.match(key)
    if m and _valid_user(m["user"]) and _ID.match(m["session"]):
        return {"kind": "jd", "user_id": m["user"], "session_id": m["session"]}
    return None


def _valid_user(user_id: str) -> bool:
    return bool(_USER_ID.match(user_id)) and user_id != CHUNK_PREFIX.rstrip("/")
