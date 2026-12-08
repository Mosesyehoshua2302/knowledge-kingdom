"""Push events to a user's open WebSocket connections."""
import json
import logging

from boto3.dynamodb.conditions import Key

from . import aws
from .common import env

log = logging.getLogger(__name__)


def push(user_id: str, event_type: str, payload: dict | None = None) -> int:
    """Send `{type, ...payload}` to every open socket of the user. Returns how many were reached."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    table = aws.dynamodb().Table(env("CONNECTIONS_TABLE"))
    endpoint = env("WS_ENDPOINT")
    items = table.query(IndexName="user_id-index", KeyConditionExpression=Key("user_id").eq(user_id)).get("Items", [])
    message = json.dumps({"type": event_type, **(payload or {})}).encode()
    client = aws.ws_client(endpoint)
    sent = 0
    for item in items:
        connection_id = item["connection_id"]
        try:
            client.post_to_connection(ConnectionId=connection_id, Data=message)
            sent += 1
        except client.exceptions.GoneException:
            table.delete_item(Key={"connection_id": connection_id})
        except Exception:  # a dead socket must not fail indexing
            log.warning("could not notify connection %s", connection_id, exc_info=True)
    return sent
