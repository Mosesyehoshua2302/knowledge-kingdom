"""Re-run provisioning for one failed or stalled tab.

`handlers.retry_tab_route` serves POST /sessions/{id}/tabs/{tab}/retry with this. It
needs states:StartExecution and states:DescribeExecution on ProvisionSession and
PROVISION_STATE_MACHINE_ARN set.
"""
import json
import time
from datetime import datetime, timezone

from agents.shared import state

from . import aws
from .common import ProvisionError, env, valid_user_id

# A tab that is still `provisioning` (or has no status) and has not moved for this long is
# stalled. An agent step can run for up to about 5.5 minutes (330 s task timeout) without
# a progress write, so this stays above that. Keep it in step with STALL_SECONDS in the frontend.
STALL_SECONDS = 360


def _age_seconds(stamp) -> float:
    """Seconds since an ISO UTC timestamp. A missing or unreadable stamp counts as very old."""
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return float("inf")
    return (datetime.now(timezone.utc) - then).total_seconds()


def _execution_arn(state_machine_arn: str, session_id: str) -> str:
    """ARN of the first run for a session. It is named after the session id and nothing else."""
    head, _, name = state_machine_arn.rpartition(":stateMachine:")
    return f"{head}:execution:{name}:{session_id}"


def _first_run_is_running(session_id: str) -> bool:
    sfn = aws.stepfunctions()
    try:
        out = sfn.describe_execution(executionArn=_execution_arn(env("PROVISION_STATE_MACHINE_ARN"), session_id))
    except sfn.exceptions.ExecutionDoesNotExist:
        return False
    return out.get("status") == "RUNNING"


def is_stalled(session: dict, tab: str, status: dict) -> bool:
    """True when `tab` is waiting on a run that is not making progress.

    The tab has no status or is `provisioning`, the session's JD index is ready, the
    last update (progress, or the session's own last activity when there is none) is
    older than STALL_SECONDS, and the session's own first execution is not running.
    Only that one execution name is checked, and the session was already read for this user.
    """
    if status.get(tab) not in (None, "provisioning"):
        return False
    if session.get("index_status") != "ready":
        return False
    progress = (session.get("tab_progress") or {}).get(tab) or {}
    if _age_seconds(progress.get("updated_at") or session.get("last_active_at")) < STALL_SECONDS:
        return False
    return not _first_run_is_running(session["session_id"])


def retry_tab(user_id: str, session_id: str, tab: str) -> dict:
    """Start a ProvisionSession execution that builds only `tab`.

    The tab must be `failed`, or stalled (see is_stalled), in this user's own
    session. Retrying Company also retries Behavioral when Behavioral is failed or
    stalled too, because Behavioral needs the company brief. Ready tabs are never
    rebuilt, and the Profiler is skipped when the session already has a gap analysis.
    """
    if not valid_user_id(user_id) or not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(400, "user_id and session_id are required")
    if tab not in state.TABS:
        raise ProvisionError(400, "unknown tab")
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        raise ProvisionError(404, "session not found")
    status = session.get("tab_status") or {}
    if status.get(tab) != "failed" and not is_stalled(session, tab, status):
        raise ProvisionError(409, "only a failed or stalled tab can be retried")
    index_version = int(session.get("index_version", 0))
    if index_version < 1:
        raise ProvisionError(409, "session has no resume index yet")
    tabs = [tab]
    if tab == "company" and (status.get("behavioral") == "failed" or is_stalled(session, "behavioral", status)):
        tabs.append("behavioral")
    # Execution names must be unique, and the first run used the session id.
    name = f"{session_id}-retry-{tab}-{int(time.time())}"[:80]
    out = aws.stepfunctions().start_execution(
        stateMachineArn=env("PROVISION_STATE_MACHINE_ARN"),
        name=name,
        input=json.dumps({"user_id": user_id, "session_id": session_id, "index_version": index_version, "tabs": tabs}),
    )
    return {"tabs": tabs, "execution_arn": out.get("executionArn")}
