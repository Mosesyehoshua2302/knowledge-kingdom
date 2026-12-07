"""Re-run provisioning for one failed tab.

This is an internal function, not a route. `tech.md` 2.4 has no retry path, so a
public route such as POST /sessions/{id}/tabs/{tab}/retry needs the product
owner's approval before the frontend uses it. Whatever calls this needs
states:StartExecution on ProvisionSession and PROVISION_STATE_MACHINE_ARN set.
"""
import json
import time

from agents.shared import state

from . import aws
from .common import ProvisionError, env, valid_user_id


def retry_tab(user_id: str, session_id: str, tab: str) -> dict:
    """Start a ProvisionSession execution that builds only `tab`.

    The tab must be `failed` in this user's own session. Retrying Company also
    retries Behavioral when Behavioral failed too, because Behavioral needs the
    company brief. Ready tabs are never rebuilt, and the Profiler is skipped
    when the session already has a gap analysis.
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
    if status.get(tab) != "failed":
        raise ProvisionError(409, "only a failed tab can be retried")
    index_version = int(session.get("index_version", 0))
    if index_version < 1:
        raise ProvisionError(409, "session has no resume index yet")
    tabs = [tab]
    if tab == "company" and status.get("behavioral") == "failed":
        tabs.append("behavioral")
    # Execution names must be unique, and the first run used the session id.
    name = f"{session_id}-retry-{tab}-{int(time.time())}"[:80]
    out = aws.stepfunctions().start_execution(
        stateMachineArn=env("PROVISION_STATE_MACHINE_ARN"),
        name=name,
        input=json.dumps({"user_id": user_id, "session_id": session_id, "index_version": index_version, "tabs": tabs}),
    )
    return {"tabs": tabs, "execution_arn": out.get("executionArn")}
