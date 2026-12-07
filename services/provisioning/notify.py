"""Push events to one user's open WebSocket connections."""
import json
import logging

from boto3.dynamodb.conditions import Key

from . import aws
from .common import env

log = logging.getLogger(__name__)


def push(user_id: str, event_type: str, payload: dict | None = None) -> int:
    """Send `{type, ...payload}` to every open socket of `user_id`. Returns how many were reached.

    Connections are looked up by `user_id`, so another user's socket is never
    a target. A socket that is gone is deleted. Any other send error is logged
    and skipped, so one bad socket does not stop the rest.
    """
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    table = aws.dynamodb().Table(env("CONNECTIONS_TABLE"))
    items = table.query(IndexName="user_id-index", KeyConditionExpression=Key("user_id").eq(user_id)).get("Items", [])
    message = json.dumps({"type": event_type, **(payload or {})}).encode()
    client = aws.ws_client(env("WS_ENDPOINT"))
    sent = 0
    for item in items:
        connection_id = item["connection_id"]
        try:
            client.post_to_connection(ConnectionId=connection_id, Data=message)
            sent += 1
        except client.exceptions.GoneException:
            table.delete_item(Key={"connection_id": connection_id})
        except Exception:
            log.warning("could not notify connection %s", connection_id, exc_info=True)
    return sent


def push_quietly(user_id: str, event_type: str, payload: dict | None = None) -> int:
    """Like `push`, but a notification problem never fails the caller. The state write already happened."""
    try:
        return push(user_id, event_type, payload)
    except Exception:
        log.warning("notification %s failed", event_type, exc_info=True)
        return 0
