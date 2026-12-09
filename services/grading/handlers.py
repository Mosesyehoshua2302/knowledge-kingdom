"""Lambda entry points for grading: the API start, and the GradeSession steps."""
import json
import logging

from boto3.dynamodb.conditions import Attr, Key

from agents.shared import state, validate
from provisioning import aws, notify
from provisioning.common import ProvisionError, env, response, user_id_from_event, valid_user_id

from .common import EVENT_FEEDBACK_CHARS, FAILED_MESSAGE, TREND_POINTS, execution_name, now_iso

log = logging.getLogger()
log.setLevel(logging.INFO)


def _guard(fn):
    def wrapper(event, context):
        try:
            return fn(event, context)
        except ProvisionError as exc:
            return response(exc.status, {"error": exc.reason})
        except Exception:
            log.exception("unhandled error")
            return response(500, {"error": "internal error"})

    wrapper.__name__ = fn.__name__
    return wrapper


@_guard
def start_grade(event, context):
    """POST /sessions/{id}/grade. Starts a GradeSession run for the caller's own session and returns 202.
    No body is read. user_id comes from the Cognito claims, session_id from the path.
    """
    user_id = user_id_from_event(event)
    session_id = (event.get("pathParameters") or {}).get("id")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(404, "session not found")
    state.use_tenant(user_id)
    # The key holds user_id, so another user's session reads as empty here.
    if not state.read_session(user_id, session_id):
        raise ProvisionError(404, "session not found")
    graded_at = now_iso()
    aws.stepfunctions().start_execution(
        stateMachineArn=env("GRADE_STATE_MACHINE_ARN"),
        name=execution_name(session_id, graded_at),
        input=json.dumps({"user_id": user_id, "session_id": session_id, "graded_at": graded_at}),
    )
    return response(202, {"session_id": session_id, "status": "grading", "graded_at": graded_at})


@_guard
def list_grades(event, context):
    """GET /sessions/{id}/grades. The caller's stored grades for one session, newest first, and the trend.

    user_id comes from the Cognito claims, session_id from the path. Each grade and the trend have
    the same shape as in the grading_complete event.
    """
    user_id = user_id_from_event(event)
    session_id = (event.get("pathParameters") or {}).get("id")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(404, "session not found")
    state.use_tenant(user_id)
    # Another user's session reads as empty, the same as an unknown one.
    if not state.read_session(user_id, session_id):
        raise ProvisionError(404, "session not found")
    table = state.grading_table()
    items, start = [], None
    while True:
        page = table.query(
            KeyConditionExpression=Key("user_id").eq(user_id),
            FilterExpression=Attr("session_id").eq(session_id),
            ScanIndexForward=False,
            ConsistentRead=True,
            **({"ExclusiveStartKey": start} if start else {}),
        )
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    grades = [_event_grade(json.loads(json.dumps(i, default=_plain))) for i in items]
    return response(200, {"session_id": session_id, "grades": grades, "trend": _trend(table, user_id)})


def _plain(value):
    """DynamoDB numbers arrive as Decimal, which json cannot write."""
    return int(value) if value == int(value) else float(value)


def _scope(event: dict) -> tuple[str, str, str]:
    """Ids and grade time come from the execution input, never from a model."""
    user_id, session_id, graded_at = event.get("user_id"), event.get("session_id"), event.get("graded_at")
    if not valid_user_id(user_id) or not all(isinstance(v, str) and v.strip() for v in (session_id, graded_at)):
        raise ValueError("user_id, session_id and graded_at are required")
    return user_id, session_id, graded_at


def _is_condition_failure(exc: Exception) -> bool:
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def _trend(table, user_id: str) -> list[dict]:
    """The user's latest grades as chart points, oldest first. This run's grade is already stored."""
    items = table.query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        ScanIndexForward=False,
        Limit=TREND_POINTS,
        ConsistentRead=True,
    ).get("Items", [])
    # DynamoDB hands numbers back as Decimal, which json cannot write.
    points = [
        {
            "graded_at": i["graded_at"],
            "session_id": i.get("session_id"),
            "readiness_score": None if i.get("readiness_score") is None else int(i["readiness_score"]),
        }
        for i in items
    ]
    return list(reversed(points))


def _event_grade(item: dict) -> dict:
    """The grade as sent over the socket: stored fields, with long feedback cut."""
    grade = {k: v for k, v in item.items() if k not in ("user_id",)}
    cut = []
    for f in item.get("deferred_feedback") or []:
        entry = {**f, "feedback": f["feedback"][:EVENT_FEEDBACK_CHARS]}
        # Only the payload says so. The stored item and its schema stay as they are.
        if len(f["feedback"]) > EVENT_FEEDBACK_CHARS:
            entry["truncated"] = True
        cut.append(entry)
    grade["deferred_feedback"] = cut
    return grade


def write_grade(event, context=None):
    """Validate the Grading Agent's grade and store it once, then tell the user.
    Event: {user_id, session_id, graded_at, result: {grade}}. graded_at is the key, taken from the
    execution input, so a retried step finds the row and writes nothing. The notification is sent
    either way, because the first try may have stored the grade and died before it was sent.
    """
    user_id, session_id, graded_at = _scope(event)
    result = event.get("result")
    grade = result.get("grade") if isinstance(result, dict) else None
    if not isinstance(grade, dict):
        raise ValueError("result.grade is required")
    grade = validate.validate("grade", grade)
    if grade["session_id"] != session_id:
        raise ValueError("the grade is for a different session")
    table = aws.dynamodb().Table(env("GRADING_TABLE"))
    item = {**grade, "user_id": user_id, "graded_at": graded_at}
    written = True
    try:
        table.put_item(Item=item, ConditionExpression="attribute_not_exists(graded_at)")
    except Exception as exc:
        if not _is_condition_failure(exc):
            raise
        written = False
    notify.push_quietly(
        user_id,
        "grading_complete",
        {
            "session_id": session_id,
            "graded_at": graded_at,
            "status": "complete",
            "grade": _event_grade({k: v for k, v in item.items() if k != "graded_at"}),
            "trend": _trend(table, user_id),
        },
    )
    return {"written": written}


def fail_grade(event, context=None):
    """Tell the user the grade failed. The message is plain on purpose: no error text reaches the browser."""
    user_id, session_id, graded_at = _scope(event)
    notify.push_quietly(
        user_id,
        "grading_complete",
        {"session_id": session_id, "graded_at": graded_at, "status": "failed", "message": FAILED_MESSAGE},
    )
    return {"notified": True}
