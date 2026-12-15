"""Lambda entry points for the ProvisionSession state machine, the mode change and WebSocket."""
import copy
import hashlib
import json
import logging
import time

import jwt

from agents.shared import open_cards, postchecks, state, validate
from agents.shared.specialist import MAX_CARD_ID, card_count, focus_labels
from agents.shared.topics import build_focus_topics

from . import aws, notify, progress, retry
from .common import ProvisionError, env, parse_json_body, response, user_id_from_event, valid_user_id

log = logging.getLogger()
log.setLevel(logging.INFO)

# API Gateway closes a WebSocket after 2 hours. The row expires an hour later.
CONNECTION_TTL_SECONDS = 3 * 3600


class AgentNotDeployed(Exception):
    """No runtime ARN is configured for this agent."""


class AgentError(Exception):
    """The agent ran and returned an `{"error": ...}` result."""


def _scope(event: dict) -> tuple[str, str]:
    """user_id and session_id come from the state-machine input, never from a model."""
    user_id, session_id = event.get("user_id"), event.get("session_id")
    if not valid_user_id(user_id) or not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("user_id and session_id are required")
    return user_id, session_id


def _runtime_arn(agent: str) -> str:
    arns = json.loads(env("AGENT_RUNTIME_ARNS"))
    arn = arns.get(agent) if isinstance(arns, dict) else None
    if not arn:
        raise AgentNotDeployed(f"no runtime is deployed for agent {agent!r}")
    return arn


def _read_result(out: dict):
    body = out["response"]
    raw = body.read() if hasattr(body, "read") else body
    result = json.loads(raw)
    if isinstance(result, str):  # the runtime entrypoint returns json.dumps(...)
        result = json.loads(result)
    return result


CONFLICT_RETRY_DELAYS = (1, 2, 4)  # seconds between tries when AgentCore says the session is busy


def runtime_session_id(user_id: str, session_id: str, agent: str, payload: dict) -> str:
    """One AgentCore session per user, session, agent and piece of work.

    AgentCore runs one request at a time per runtime session and rejects a second with
    RetryableConflictException. The state machine calls the Router for four tabs at once, and
    two answers can be evaluated at once, so the tab, the action and the card id are part of
    the key. The value is a hash (AgentCore needs 33+ characters), and the user id is in it,
    so a session is never shared between users.
    """
    card = payload.get("card") if isinstance(payload.get("card"), dict) else {}
    parts = [
        user_id,
        session_id,
        agent,
        str(payload.get("action") or ""),
        str(payload.get("tab") or ""),
        str(card.get("card_id") or ""),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class _NeverRaised(Exception):
    pass


def _invoke_with_conflict_retry(arn: str, runtime_session: str, payload: dict):
    client = aws.agentcore()
    busy = getattr(getattr(client, "exceptions", None), "RetryableConflictException", _NeverRaised)
    for delay in (*CONFLICT_RETRY_DELAYS, None):
        try:
            return client.invoke_agent_runtime(
                agentRuntimeArn=arn,
                runtimeSessionId=runtime_session,
                contentType="application/json",
                accept="application/json",
                payload=json.dumps(payload).encode(),
            )
        except busy:
            if delay is None:
                raise
            log.info("agent runtime session busy, retrying in %ss", delay)
            time.sleep(delay)


def invoke_agent(event, context=None):
    """Call one agent runtime. Event: {agent, payload}. The payload must hold user_id and session_id."""
    agent = event.get("agent")
    payload = event.get("payload")
    if not isinstance(agent, str) or not isinstance(payload, dict):
        raise ValueError("agent and payload are required")
    user_id, session_id = _scope(payload)
    arn = _runtime_arn(agent)
    out = _invoke_with_conflict_retry(arn, runtime_session_id(user_id, session_id, agent, payload), payload)
    result = _read_result(out)
    if not isinstance(result, dict):
        raise AgentError(f"{agent} returned something other than a JSON object")
    if "error" in result:
        raise AgentError(f"{agent}: {result['error']}")
    return result


def mark_tab(event, context=None):
    """Set tab status to provisioning or failed. Event: {user_id, session_id, status, tab} or `tabs` list.

    A tab that is already ready (or in use) keeps its status: `provisioning` skips it
    and `failed` leaves it alone. Only tabs that really changed are reported and notified.
    """
    user_id, session_id = _scope(event)
    status = event.get("status")
    if status not in ("provisioning", "failed"):
        raise ValueError("status must be provisioning or failed")
    tabs = event.get("tabs") or [event.get("tab")]
    changed = []
    for tab in tabs:
        if status == "provisioning":
            did = state.begin_tab(user_id, session_id, tab)
        else:
            did = state.fail_tab(user_id, session_id, tab)
            if did:
                notify.push_quietly(user_id, "tab_failed", {"session_id": session_id, "tab": tab})
        if did:
            changed.append(tab)
    return {"tabs": list(tabs), "status": status, "changed": changed}


def plan_tabs(event, context=None):
    """First step of ProvisionSession. Decide which tabs to build, so a re-run adds no cards.

    Event: {user_id, session_id, input: <execution input>}. The execution input may carry
    `tabs` (a single-tab retry); without it every tab is considered. A tab that is ready is
    skipped. The Profiler runs only when some tab needs building and no gap analysis exists.
    With `rebuild: true` (a focus or count change on a built tab, spec 10) the requested tabs go through
    `state.begin_rebuild`, which keeps the answered cards and drops the rest.
    Returns {"profile": bool, "technical": bool, "behavioral": bool, "experience": bool, "company": bool}.
    """
    user_id, session_id = _scope(event)
    requested = (event.get("input") or {}).get("tabs") or list(state.TABS)
    if not isinstance(requested, list) or not set(requested) <= set(state.TABS):
        raise ValueError("tabs must be a list of known tabs")
    begin = state.begin_rebuild if (event.get("input") or {}).get("rebuild") is True else state.begin_tab
    plan = {tab: begin(user_id, session_id, tab) if tab in requested else False for tab in state.TABS}
    session = state.read_session(user_id, session_id)
    plan["profile"] = any(plan.values()) and not session.get("gap_analysis")
    for tab in state.TABS:
        if plan[tab]:
            notify.push_quietly(user_id, "tab_progress", _progress_event(session_id, tab, 0, state.START_STEP))
    return plan


MAX_BATCH = 12
MAX_AVOID = 60  # earlier questions sent along, so a 24 card tab stays well under the 256 KB state limit
MAX_TEXT = 300
MAX_ANGLES = 24


def batch_sizes(count: int) -> list[int]:
    """Balanced batch sizes of at most MAX_BATCH: 13 gives 7+6, 20 gives 10+10, 24 gives 12+12."""
    n = -(-count // MAX_BATCH)
    base, extra = divmod(count, n)
    return [base + 1 if i < extra else base for i in range(n)]


def _next_batch(sizes: list[int], index: int, offset: int, cards: list, brief: dict) -> dict:
    prompts = [str(c.get("prompt_content") or "")[:MAX_TEXT] for c in cards][-MAX_AVOID:]
    labels = [lab for lab in focus_labels(brief) if any(postchecks.covered_overlap(p, [lab]) for p in prompts)]
    return {
        "index": index,
        "size": sizes[index],
        "offset": offset,
        "avoid_questions": prompts,
        "covered_angles": labels[:MAX_ANGLES],
        "last": index == len(sizes) - 1,
    }


def plan_batches(event, context=None):
    """Start of a tab's build loop. Event: {brief}. Splits the brief's card_count into balanced batches of at most 12.

    Returns the `batch_state` the loop carries: {sizes, total, index, offset, cards, backups, more, batch}.
    A brief without card_count (a session from before spec 10) is one batch with `batch: null`, so the specialist
    keeps its 8 to 12 cards. Nothing here reads or writes the session row.
    """
    brief = event.get("brief")
    if not isinstance(brief, dict):
        raise ValueError("brief is required")
    count = card_count(brief)
    if count is None:
        return {"sizes": [], "total": 1, "index": 0, "offset": 0, "cards": [], "backups": [], "more": True, "batch": None}
    sizes = batch_sizes(count)
    start = brief.get("card_id_start") or 0  # a rebuild continues the ids after the answered cards it kept
    if isinstance(start, bool) or not isinstance(start, int) or not 0 <= start <= MAX_CARD_ID:
        raise ValueError("card_id_start must be a whole number")
    return {
        "sizes": sizes,
        "total": len(sizes),
        "index": 0,
        "offset": start,
        "cards": [],
        "backups": [],
        "more": True,
        "batch": _next_batch(sizes, 0, start, [], brief),
    }


def accumulate_batch(event, context=None):
    """After each batch. Event: {brief, batch_state, result}. Adds the batch's cards (and reserve cards) to the
    state, then sets up the next batch with the questions so far and the focus topics they already touch.
    `more` is false after the last batch. A batch that does not return its cards is an error, so the tab fails.
    """
    brief, st, result = event.get("brief"), event.get("batch_state"), event.get("result")
    if not isinstance(brief, dict) or not isinstance(st, dict) or not isinstance(result, dict):
        raise ValueError("brief, batch_state and result are required")
    cards, backups = result.get("cards"), result.get("backup_cards") or []
    if not isinstance(cards, list) or not cards or not all(isinstance(c, dict) for c in cards):
        raise ValueError("the batch returned no cards")
    if not isinstance(backups, list):
        raise ValueError("backup_cards must be a list")
    all_cards = [*st["cards"], *cards]
    ids = [c.get("card_id") for c in all_cards]
    if len(set(ids)) != len(ids):
        raise ValueError("a batch repeated a card id")
    sizes, index = st["sizes"], st["index"] + 1
    out = {
        "sizes": sizes,
        "total": st["total"],
        "index": index,
        "offset": st["offset"] + len(cards),
        "cards": all_cards,
        "backups": [*st["backups"], *backups],
        "more": index < len(sizes),
        "batch": None,
    }
    if out["more"]:
        out["batch"] = _next_batch(sizes, index, out["offset"], all_cards, brief)
    return out


def build_topics(event, context=None):
    """Build the topics the user can pick from the stored gap analysis. Event: {user_id, session_id}.

    Pure code, no model. A rerun keeps the topics (and ids) already stored and never touches a saved
    `focus`. `focus_ready` is sent later, once the build is waiting for the pick.
    """
    user_id, session_id = _scope(event)
    session = state.read_session(user_id, session_id)
    if not session:
        raise ValueError("session not found")
    topics = build_focus_topics(session.get("gap_analysis") or {}, session_id, session.get("index_version"))
    state.write_focus_topics(user_id, session_id, topics)
    return {"topics": {tab: len(items) for tab, items in topics.items()}}


def mark_awaiting_focus(event, context=None):
    """Step before WaitForFocus. Event: {user_id, session_id, plan}. Returns {"wait": bool, "tabs": [...]}.
    The planned Technical, Behavioral and Experience tabs move to `awaiting_focus`. There is no wait when none of
    them is planned or when a pick is already saved (`focus_chosen_at`: a retry, a rebuild, or Use defaults
    pressed early), so a retry keeps the saved focus and count.
    """
    user_id, session_id = _scope(event)
    plan = event.get("plan") if isinstance(event.get("plan"), dict) else {}
    tabs = [tab for tab in state.FOCUS_TABS if plan.get(tab) is True]
    session = state.read_session(user_id, session_id)
    if not tabs or not session or session.get("focus_chosen_at"):
        return {"wait": False, "tabs": []}
    awaiting = state.mark_awaiting_focus(user_id, session_id, tabs)
    return {"wait": bool(awaiting), "tabs": awaiting}


def store_focus_token(event, context=None):
    """The Lambda behind WaitForFocus. Event: {user_id, session_id, token}. Keeps the task token on the row
    (internal, never sent to a client) and tells the user the topics are ready to pick from.
    The pick itself never travels in the token: the PATCH route saves it on the row first.
    """
    user_id, session_id = _scope(event)
    state.store_focus_token(user_id, session_id, event.get("token"))
    notify.push_quietly(user_id, "focus_ready", {"session_id": session_id})
    return {"stored": True}


def release_focus(event, context=None):
    """After the Company stage. Event: {user_id, session_id, plan}. Returns the plan for the three focus tabs:
    tabs that were waiting are started, and a tab that is no longer waiting or building (the wait expired) drops out.
    """
    user_id, session_id = _scope(event)
    plan = event.get("plan")
    if not isinstance(plan, dict):
        raise ValueError("plan is required")
    return state.release_focus(user_id, session_id, plan)


def expire_focus(event, context=None):
    """The 7 day wait ended with no pick. The waiting tabs become `failed` and the retry route can restart them."""
    user_id, session_id = _scope(event)
    failed = state.expire_focus(user_id, session_id)
    for tab in failed:
        notify.push_quietly(user_id, "tab_failed", {"session_id": session_id, "tab": tab})
    return {"failed": failed}


def _progress_event(session_id: str, tab: str, percent: int, step: str) -> dict:
    return {"session_id": session_id, "tab": tab, "percent": percent, "step": step}


def report_progress(event, context=None):
    """Record that a stage finished and tell the user. Event: {user_id, session_id, stage, tab | tabs, plan?}.
    With `plan` (the PlanTabs result) only the tabs being built are reported. Progress is
    only a display aid, so a problem here is logged and never fails the execution.
    """
    try:
        user_id, session_id = _scope(event)
        stage = event.get("stage")
        tabs = event.get("tabs") or [event.get("tab")]
        plan = event.get("plan") if isinstance(event.get("plan"), dict) else None
        written = []
        # Behavioral still runs when Company failed, but then there is no brief to report.
        if stage == "briefed" and not state.read_session(user_id, session_id).get("company_brief"):
            return {"stage": stage, "written": written}
        if stage == progress.VALIDATING:
            return _report_validating(user_id, session_id, tabs, written)
        for tab in tabs:
            if plan is not None and not plan.get(tab):
                continue
            if stage == progress.BATCH:
                percent, step = progress.batch_value(event.get("done"), event.get("total"))
            else:
                percent, step = progress.stage_value(stage, tab, plan)
            if state.set_progress(user_id, session_id, tab, percent, step):
                written.append(tab)
                notify.push_quietly(user_id, "tab_progress", _progress_event(session_id, tab, percent, step))
        return {"stage": stage, "written": written}
    except Exception:
        log.exception("could not record progress")
        return {"stage": event.get("stage"), "written": [], "error": True}


def _report_validating(user_id: str, session_id: str, tabs: list, written: list) -> dict:
    """Tell the client a ready tab is being checked. Nothing is stored: the tab is ready, so its percent stays 100."""
    status = (state.read_session(user_id, session_id).get("tab_status") or {})
    for tab in tabs:
        if status.get(tab) != "ready":
            continue
        percent, step = progress.stage_value(progress.VALIDATING, tab)
        written.append(tab)
        notify.push_quietly(user_id, "tab_progress", _progress_event(session_id, tab, percent, step))
    return {"stage": progress.VALIDATING, "written": written}


def write_tab(event, context=None):
    """Validate and store a specialist's cards, then notify. Event: {user_id, session_id, tab, result}."""
    user_id, session_id = _scope(event)
    tab = event.get("tab")
    result = event.get("result")
    if not isinstance(result, dict):
        raise ValueError("result is required")
    extra = None
    if "company_brief" in result:
        if tab != "company" or not isinstance(result["company_brief"], dict):
            raise ValueError("only the company tab may carry a company_brief object")
        try:
            validate.validate("company_brief", result["company_brief"])
        except validate.SchemaError as exc:
            raise ValueError(f"company_brief rejected: {exc}") from None
        extra = {"company_brief": result["company_brief"]}
    backups = result.get("backup_cards")
    if backups is not None and (tab != "technical" or not isinstance(backups, list)):
        raise ValueError("only the technical tab may carry a backup_cards list")
    written = state.write_tab(user_id, session_id, tab, result.get("cards"), extra, backups)
    # A retried step finds the tab already ready, writes nothing and stays quiet.
    if written:
        notify.push_quietly(user_id, "tab_progress", _progress_event(session_id, tab, progress.READY_PERCENT, progress.READY_STEP))
        notify.push_quietly(user_id, "tab_ready", {"session_id": session_id, "tab": tab})
    return {"tab": tab, "written": written}


VALIDATION_TAB = "technical"
APPLY_TRIES = 3


def _marked_unverified(session: dict) -> list:
    """(index, card) for every untouched Technical card that has no validation verdict yet."""
    out = []
    for index, card in enumerate(session.get("flashcards") or []):
        if card.get("tab") == VALIDATION_TAB and card.get("status") == "not_started" and "validation" not in card:
            out.append((index, {**card, "validation": "unverified"}))
    return out


def _merged(session: dict, result: dict) -> tuple[list, dict | None, dict]:
    """Changes to write for a validation result: [(index, card)], the new log map and the merge summary."""
    from agents.technical import validation

    merged = validation.apply_validation(session, result)
    before = session.get("flashcards") or []
    changes = []
    for index, card in enumerate(merged["flashcards"]):
        if card != before[index]:
            changes.append((index, card))
    # Schema check before the write, like every other card write. `tab` is added by the store, not the model.
    if changes:
        validate.validate("cards", {"cards": [{k: v for k, v in c.items() if k != "tab"} for _, c in changes]})
    return changes, merged["validation_log"], merged


def apply_validation(event, context=None):
    """Last step of the Technical validation. Event: {user_id, session_id, result} or {user_id, session_id, unverified: true}.
    `result` is what the validate action returned. Only cards still `not_started` are replaced, ids and order stay,
    and the write is conditional on each of those cards, so an answer given in the meantime wins. If a card was
    started between the read and the write the merge is redone, up to three times.
    With `unverified` (ValidateTechnical or this step failed) the untouched cards are only marked `validation: unverified`.
    The tab stays ready either way.
    """
    user_id, session_id = _scope(event)
    result = event.get("result")
    unverified = bool(event.get("unverified"))
    if not unverified and not (isinstance(result, dict) and isinstance(result.get("cards"), list)):
        return {"tab": VALIDATION_TAB, "applied": [], "skipped": [], "reason": "nothing to apply"}
    for _ in range(APPLY_TRIES):
        session = state.read_session(user_id, session_id)
        if not session:
            return {"tab": VALIDATION_TAB, "applied": [], "skipped": [], "reason": "session not found"}
        if unverified:
            changes, log_map, summary = _marked_unverified(session), None, {"applied": [], "skipped": []}
        else:
            changes, log_map, summary = _merged(session, result)
        if state.replace_open_cards(user_id, session_id, changes, log_map):
            break
    else:
        log.warning("validation not applied: cards changed during every try")
        return {"tab": VALIDATION_TAB, "applied": [], "skipped": [], "reason": "cards changed"}
    changed_ids = [c["card_id"] for _, c in changes]
    if log_map is not None:
        entries = (log_map.get(VALIDATION_TAB) or [])
        # One structured line. Entries hold card text and sources, never a transcript or resume text.
        log.info(json.dumps({"event": "technical_validation", "session_id": session_id, "entries": entries, "summary": (result.get("metadata") or {}).get("validation")}, default=str))
    if changed_ids and not unverified:
        notify.push_quietly(user_id, "tab_progress", _progress_event(session_id, VALIDATION_TAB, progress.READY_PERCENT, progress.READY_STEP))
        notify.push_quietly(user_id, "tab_ready", {"session_id": session_id, "tab": VALIDATION_TAB})
    return {"tab": VALIDATION_TAB, "applied": summary["applied"], "skipped": summary["skipped"], "changed": changed_ids}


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


_TOKEN_GONE = {"TaskDoesNotExist", "InvalidToken", "TaskTimedOut"}


def _error_code(exc: Exception) -> str:
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")


def _clean_focus(raw) -> dict:
    """Shape check for the `focus` body field. Returns {tab: {topic_ids, count}}. Topic ids are checked later."""
    if not isinstance(raw, dict) or not raw:
        raise ProvisionError(400, "focus must be an object with at least one tab")
    out = {}
    for tab, pick in raw.items():
        if tab not in state.FOCUS_TABS:
            raise ProvisionError(400, "focus tabs are technical, behavioral and experience")
        if not isinstance(pick, dict):
            raise ProvisionError(400, f"focus.{tab} must be an object")
        ids, count = pick.get("topic_ids"), pick.get("count")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
            raise ProvisionError(400, f"focus.{tab}.topic_ids must be a list of distinct topic ids")
        if isinstance(count, bool) or not isinstance(count, int) or not state.FOCUS_MIN_COUNT <= count <= state.FOCUS_MAX_COUNT:
            raise ProvisionError(
                400, f"focus.{tab}.count must be a whole number from {state.FOCUS_MIN_COUNT} to {state.FOCUS_MAX_COUNT}"
            )
        out[tab] = {"topic_ids": list(ids), "count": count}
    return out


def _release_build(user_id: str, session_id: str, token: str) -> None:
    """Hand the saved pick to the waiting build. A token that was already used or has expired is not an error:
    the pick is on the row and the next build reads it."""
    try:
        aws.stepfunctions().send_task_success(taskToken=token, output=json.dumps({}))
    except Exception as exc:
        if _error_code(exc) not in _TOKEN_GONE:
            raise
        state.clear_focus_token(user_id, session_id, token)


def _tabs_to_rebuild(session: dict, focus: dict) -> list:
    """Tabs whose pick changed (a missing saved pick counts as the defaults) and that need a one-tab build.
    A submitted, complete or still building tab with a changed pick is a 409 and nothing is saved. A failed tab only
    saves the pick, and the retry builds it. A built tab whose answered cards already reach the count starts nothing.
    """
    saved = session.get("focus") or {}
    status = session.get("tab_status") or {}
    flagged = []
    for tab in state.FOCUS_TABS:
        old = saved.get(tab) or state.DEFAULT_FOCUS[tab]
        if _same_pick(old, focus[tab]):
            continue
        current = status.get(tab)
        if current == "failed":
            continue
        if current not in ("ready", "in_progress"):
            raise ProvisionError(409, f"the {tab} tab cannot be changed while it is {current or 'not built'}")
        flagged.append(tab)
    return [t for t in flagged if focus[t]["count"] - open_cards.answered_count(session, t) > 0]


def _same_pick(old: dict, new: dict) -> bool:
    return int(old.get("count", 0)) == int(new["count"]) and list(old.get("topic_ids") or []) == list(new["topic_ids"])


def _start_rebuilds(user_id: str, session_id: str, session: dict, tabs: list) -> list:
    """Start one ProvisionSession run per tab, named {session_id}-focus-{tab}-{epoch}. A name that already exists
    (two changes in the same second) is a 409."""
    started = []
    for tab in tabs:
        name = f"{session_id}-focus-{tab}-{int(time.time())}"[:80]
        try:
            aws.stepfunctions().start_execution(
                stateMachineArn=env("PROVISION_STATE_MACHINE_ARN"),
                name=name,
                input=json.dumps(
                    {
                        "user_id": user_id,
                        "session_id": session_id,
                        "index_version": int(session.get("index_version", 0)),
                        "tabs": [tab],
                        "rebuild": True,
                    }
                ),
            )
        except Exception as exc:
            if _error_code(exc) == "ExecutionAlreadyExists":
                raise ProvisionError(409, "this tab is already being rebuilt") from exc
            raise
        started.append(tab)
    return started


@_guard
def patch_session(event, context):
    """PATCH /sessions/{id}. Body: {mode?, title?, focus?, use_defaults?}, at least one. Own session only.
    While the build waits (`awaiting_focus`), a valid `focus` or `use_defaults` saves the pick on the row and then
    releases the task token. Otherwise it only saves. Unknown body keys are ignored.
    """
    user_id = user_id_from_event(event)
    session_id = (event.get("pathParameters") or {}).get("id")
    body = parse_json_body(event)
    mode, title = body.get("mode"), body.get("title")
    has_focus, has_defaults = "focus" in body, "use_defaults" in body
    if mode is None and title is None and not has_focus and not has_defaults:
        raise ProvisionError(400, "send a mode, a title, a focus or use_defaults")
    if mode is not None and (not isinstance(mode, str) or mode not in state.MODES):
        raise ProvisionError(400, "mode must be learning or grill")
    if title is not None:
        try:
            title = validate.clean_title(title)
        except ValueError as exc:
            raise ProvisionError(400, str(exc)) from None
    if has_defaults and body["use_defaults"] is not True:
        raise ProvisionError(400, "use_defaults must be true")
    if has_defaults and has_focus:
        raise ProvisionError(400, "use_defaults cannot be combined with focus")
    picked = _clean_focus(body["focus"]) if has_focus else None
    if not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(404, "session not found")
    state.use_tenant(user_id)
    # The key holds user_id, so another user's session reads as empty here.
    session = state.read_session(user_id, session_id)
    if not session:
        raise ProvisionError(404, "session not found")
    focus = None
    token = None
    if picked is not None:
        known = {t: {x["topic_id"] for x in (session.get("focus_topics") or {}).get(t, [])} for t in state.FOCUS_TABS}
        for tab, pick in picked.items():
            if not set(pick["topic_ids"]) <= known[tab]:
                raise ProvisionError(400, f"focus.{tab} has a topic that is not in this session")
        # Tabs the user did not send keep their saved pick, or the defaults.
        saved = session.get("focus") or {}
        focus = {t: picked.get(t) or saved.get(t) or copy.deepcopy(state.DEFAULT_FOCUS)[t] for t in state.FOCUS_TABS}
    elif has_defaults:
        focus = copy.deepcopy(state.DEFAULT_FOCUS)
    rebuild, releasing = [], False
    if focus is not None:
        status = session.get("tab_status") or {}
        if any(status.get(t) == "awaiting_focus" for t in state.FOCUS_TABS):
            token = session.get("focus_task_token")
            if not token:
                raise ProvisionError(409, "the topics are still loading, try again in a moment")
            releasing = True
        else:
            rebuild = _tabs_to_rebuild(session, focus)
    try:
        if mode is not None or title is not None:
            state.update_session(user_id, session_id, mode=mode, title=title)
        if focus is not None:
            state.set_focus(user_id, session_id, focus)
    except Exception as exc:
        # Deletion started between the read and the write.
        if _error_code(exc) == "ConditionalCheckFailedException":
            raise ProvisionError(404, "session not found") from None
        raise
    if token:
        _release_build(user_id, session_id, token)
    try:
        started = _start_rebuilds(user_id, session_id, session, rebuild) if rebuild else []
    except Exception as exc:
        # Put the old pick back so the same request can be sent again. A duplicate name means another request won.
        if not isinstance(exc, ProvisionError):
            before = session.get("focus") or {}
            state.set_focus(user_id, session_id, {t: before.get(t) or copy.deepcopy(state.DEFAULT_FOCUS)[t] for t in state.FOCUS_TABS})
        raise
    out = {"session_id": session_id}
    if focus is not None and not releasing:
        out["rebuilding"] = started
    if mode is not None:
        out["mode"] = mode
    if title is not None:
        out["title"] = title
    return response(200, out)


@_guard
def get_focus(event, context):
    """GET /sessions/{id}/focus. The topics to pick from, the saved pick and the count limits.
    `status` is awaiting_focus only when the build is really waiting and can be released. Sources and the
    task token never leave the backend.
    """
    user_id = user_id_from_event(event)
    session_id = (event.get("pathParameters") or {}).get("id")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(404, "session not found")
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        raise ProvisionError(404, "session not found")
    status = session.get("tab_status") or {}
    waiting = any(status.get(t) == "awaiting_focus" for t in state.FOCUS_TABS) and bool(session.get("focus_task_token"))
    # A pick that was sent wins: the build is on its way even if the release step has not run yet.
    if session.get("focus_chosen_at"):
        label = "chosen"
    elif waiting:
        label = "awaiting_focus"
    else:
        label = "not_ready"
    stored, saved = session.get("focus_topics") or {}, session.get("focus") or {}
    keep = ("topic_id", "label", "kind", "critical")
    topics = {t: [{k: item.get(k) for k in keep} for item in stored.get(t, [])] for t in state.FOCUS_TABS}
    selected = {t: list((saved.get(t) or {}).get("topic_ids") or []) for t in state.FOCUS_TABS}
    counts = {t: int((saved.get(t) or {}).get("count") or state.FOCUS_DEFAULT_COUNT) for t in state.FOCUS_TABS}
    return response(
        200,
        {
            "status": label,
            "topics": topics,
            "selected": selected,
            "counts": counts,
            "defaults": {"count": state.FOCUS_DEFAULT_COUNT, "min": state.FOCUS_MIN_COUNT, "max": state.FOCUS_MAX_COUNT},
        },
    )


@_guard
def retry_tab_route(event, context):
    """POST /sessions/{id}/tabs/{tab}/retry. Rebuilds one failed or stalled tab of the caller's own session.

    No body is read. The user comes from the verified token and the session and tab from the path.
    """
    user_id = user_id_from_event(event)
    path = event.get("pathParameters") or {}
    session_id = path.get("id")
    tab = path.get("tab")
    if tab not in state.TABS:
        raise ProvisionError(404, "unknown tab")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ProvisionError(404, "session not found")
    try:
        out = retry.retry_tab(user_id, session_id, tab)
    except Exception as exc:
        # Two retries in the same second share an execution name. The second one is a conflict, not a 500.
        if getattr(exc, "response", {}).get("Error", {}).get("Code") != "ExecutionAlreadyExists":
            raise
        raise ProvisionError(409, "only a failed or stalled tab can be retried") from exc
    return response(202, {"session_id": session_id, "tabs": out["tabs"], "status": "provisioning"})


def ws_connect(event, context=None):
    """WebSocket $connect. The authorizer has already put user_id in the request context."""
    request = event.get("requestContext") or {}
    user_id = (request.get("authorizer") or {}).get("user_id")
    connection_id = request.get("connectionId")
    if not valid_user_id(user_id) or not connection_id:
        return {"statusCode": 401}
    aws.dynamodb().Table(env("CONNECTIONS_TABLE")).put_item(
        Item={"connection_id": connection_id, "user_id": user_id, "ttl": int(time.time()) + CONNECTION_TTL_SECONDS}
    )
    return {"statusCode": 200}


def ws_disconnect(event, context=None):
    connection_id = (event.get("requestContext") or {}).get("connectionId")
    if connection_id:
        aws.dynamodb().Table(env("CONNECTIONS_TABLE")).delete_item(Key={"connection_id": connection_id})
    return {"statusCode": 200}


_jwks = None


def _jwks_client():
    global _jwks
    if _jwks is None:
        _jwks = jwt.PyJWKClient(_issuer() + "/.well-known/jwks.json")
    return _jwks


def _issuer() -> str:
    return f"https://cognito-idp.{env('COGNITO_REGION')}.amazonaws.com/{env('COGNITO_USER_POOL_ID')}"


def _signing_key(token: str):
    """Public key for the token's `kid`, from the user pool's JWKS (the client caches it)."""
    return _jwks_client().get_signing_key_from_jwt(token).key


def _claims(token: str) -> dict:
    claims = jwt.decode(
        token,
        _signing_key(token),
        algorithms=["RS256"],
        issuer=_issuer(),
        options={"require": ["exp", "iss", "sub"], "verify_aud": False},
    )
    # Access tokens carry client_id, ID tokens carry aud. Either must be our app client.
    client_id = env("COGNITO_APP_CLIENT_ID")
    use = claims.get("token_use")
    if use == "access":
        ok = claims.get("client_id") == client_id
    elif use == "id":
        ok = claims.get("aud") == client_id
    else:
        ok = False
    if not ok:
        raise jwt.InvalidTokenError("token was not issued for this app client")
    return claims


def ws_authorize(event, context=None):
    """REQUEST authorizer for $connect. Reads the Cognito token from the `token` query parameter."""
    token = (event.get("queryStringParameters") or {}).get("token")
    try:
        if not token:
            raise jwt.InvalidTokenError("no token")
        sub = _claims(token)["sub"]
        if not valid_user_id(sub):
            raise jwt.InvalidTokenError("bad subject")
    except jwt.PyJWTError:
        # API Gateway turns this exact message into a 401.
        raise Exception("Unauthorized") from None
    return {
        "principalId": sub,
        "policyDocument": {
            "Version": "2012-10-17",
            "Statement": [{"Action": "execute-api:Invoke", "Effect": "Allow", "Resource": event["methodArn"]}],
        },
        "context": {"user_id": sub},
    }
