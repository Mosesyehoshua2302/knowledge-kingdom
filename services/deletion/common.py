"""Environment, responses and name rules for the profile deletion workflow."""
import hashlib
import json
import os
import re

_USER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

# Top-level folders in the documents bucket that are not a user's. A user id equal to one of
# these would make `{user_id}/` match everyone's files, so it is refused.
RESERVED_ROOTS = ("chunks",)
CHUNK_PREFIX = "chunks/"


class DeletionError(Exception):
    """An error the caller can fix. `status` is the HTTP code to return."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


class ResyncBusy(Exception):
    """Another Knowledge Base sync is running. The state machine retries this one after a wait."""


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"environment variable {name} is not set")
    return value


def response(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def valid_user_id(value) -> bool:
    return isinstance(value, str) and bool(_USER_ID.match(value)) and value not in RESERVED_ROOTS


def require_user_id(value) -> str:
    """The user id from the execution input, checked before any key or prefix is built from it."""
    if not valid_user_id(value):
        raise ValueError("invalid user_id")
    return value


def user_id_from_event(event: dict) -> str:
    """The Cognito `sub` claim set by the API Gateway authorizer."""
    try:
        sub = event["requestContext"]["authorizer"]["claims"]["sub"]
    except (KeyError, TypeError):
        raise DeletionError(401, "missing user identity") from None
    if not valid_user_id(sub):
        raise DeletionError(401, "invalid user identity")
    return sub


_SESSION_ID = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def valid_session_id(value) -> bool:
    # A name made only of dots is refused, so no prefix built from it can look like a parent folder.
    return isinstance(value, str) and bool(_SESSION_ID.match(value)) and value.strip(".") != ""


def require_session_id(value) -> str:
    """The session id from the execution input or the path, checked before any key or prefix is built from it."""
    if not valid_session_id(value):
        raise ValueError("invalid session_id")
    return value


def session_execution_name(user_id: str, session_id: str, attempt: str = "") -> str:
    """Like execution_name, for one session. The hash covers both ids, so neither appears in the name."""
    digest = "sdel-" + hashlib.sha256(f"{user_id}\n{session_id}".encode()).hexdigest()[:48]
    return f"{digest}-{attempt}" if attempt else digest


def execution_name(user_id: str, attempt: str = "") -> str:
    """Stable name from a hash of the user id, so a repeat request finds the same run and no
    execution name or history entry carries the id itself. `attempt` is added only when an
    earlier run for the same user has already finished."""
    digest = "del-" + hashlib.sha256(user_id.encode()).hexdigest()[:48]
    return f"{digest}-{attempt}" if attempt else digest
