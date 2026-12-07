"""Environment, responses and request parsing shared by the provisioning handlers."""
import json
import os
import re

_USER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class ProvisionError(Exception):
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


def valid_user_id(value) -> bool:
    return isinstance(value, str) and bool(_USER_ID.match(value))


def user_id_from_event(event: dict) -> str:
    """The Cognito `sub` claim set by the API Gateway authorizer."""
    try:
        sub = event["requestContext"]["authorizer"]["claims"]["sub"]
    except (KeyError, TypeError):
        raise ProvisionError(401, "missing user identity") from None
    if not valid_user_id(sub):
        raise ProvisionError(401, "invalid user identity")
    return sub


def parse_json_body(event: dict) -> dict:
    raw = event.get("body")
    if not raw:
        raise ProvisionError(400, "request body is empty")
    try:
        body = json.loads(raw)
    except ValueError:
        raise ProvisionError(400, "request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise ProvisionError(400, "request body must be a JSON object")
    return body
