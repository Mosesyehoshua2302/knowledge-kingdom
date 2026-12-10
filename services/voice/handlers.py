"""Lambda entry points for the voice loop.

API handlers (tenant role per request): submit_answer, request_hint, list_cards, delete_audio.
EvaluateAnswer steps (system role): parse_upload, start_transcription, check_transcription,
fetch_transcript, load_card, apply_result, notify_result, fail_attempt. The agent call itself
reuses the `invoke_agent` function from the provisioning stack.
"""
import hashlib
import json
import logging
import uuid

from agents.shared import scoring, state
from provisioning import notify

from . import aws, audio, common, store, tts, views
from .common import MAX_BYTES, MAX_SECONDS, MEDIA, VoiceError, env, response

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_POLLS = 120  # with a 5 second wait, ten minutes
_ATTEMPT_ID = common._ID


def _guard(fn):
    def wrapper(event, context):
        try:
            return fn(event, context)
        except VoiceError as exc:
            return response(exc.status, {"error": exc.reason})
        except Exception:
            log.exception("unhandled error")
            return response(500, {"error": "internal error"})

    wrapper.__name__ = fn.__name__
    return wrapper


def _own_card(user_id: str, session_id: str, card_id: str) -> tuple[dict, int, dict]:
    """The caller's session and card. Another user's ids read as empty, so they get a 404."""
    session = state.read_session(user_id, session_id)
    if not session:
        raise VoiceError(404, "session not found")
    found = store.find_card(session, card_id)
    if not found:
        raise VoiceError(404, "card not found")
    return session, found[0], found[1]


# POST /sessions/{id}/cards/{card_id}/answer
def _check_upload_request(body: dict) -> tuple[str, int, int]:
    content_type = body.get("content_type")
    if content_type not in MEDIA:
        raise VoiceError(415, "content_type must be audio/webm or audio/wav")
    size, seconds = body.get("size_bytes"), body.get("duration_seconds")
    for value in (size, seconds):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise VoiceError(400, "size_bytes and duration_seconds are required and must be positive")
    if size > MAX_BYTES:
        raise VoiceError(413, "recording is larger than 10 MB")
    if seconds > MAX_SECONDS:
        raise VoiceError(413, "recording is longer than 3 minutes")
    return content_type, int(size), seconds


def _upload_form(key: str, content_type: str) -> dict:
    tagging = (
        f"<Tagging><TagSet><Tag><Key>{common.AUDIO_TAG_KEY}</Key><Value>{common.AUDIO_TAG_VALUE}</Value></Tag></TagSet></Tagging>"
    )
    post = aws.s3().generate_presigned_post(
        Bucket=env("DOCS_BUCKET"),
        Key=key,
        Fields={"Content-Type": content_type, "tagging": tagging},
        Conditions=[{"Content-Type": content_type}, {"tagging": tagging}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=common.UPLOAD_EXPIRES_SECONDS,
    )
    return {"method": "POST", "url": post["url"], "fields": post["fields"], "expires_in": common.UPLOAD_EXPIRES_SECONDS}


@_guard
def submit_answer(event, context):
    """Validate the request and return a presigned S3 POST form for the recording.

    Body: {content_type, size_bytes, duration_seconds, attempt_id?}. The client posts the
    file to the returned form; the S3 upload event then starts EvaluateAnswer. A repeated
    request with the same `attempt_id` gets a new form for the same attempt.
    """
    user_id = common.user_id_from_event(event)
    session_id, card_id = common.path_ids(event, "id", "card_id")
    body = common.parse_json_body(event)
    content_type, _size, _seconds = _check_upload_request(body)
    wanted = body.get("attempt_id")
    if wanted is not None and not (isinstance(wanted, str) and _ATTEMPT_ID.match(wanted)):
        raise VoiceError(400, "attempt_id is not valid")
    aws.use_tenant(user_id)
    session, _i, card = _own_card(user_id, session_id, card_id)
    if common.tab_submitted(session, common.card_tab(card)):
        raise VoiceError(409, "this tab is submitted, so it takes no new answers")
    if store.has_follow_up(session, card_id):
        raise VoiceError(409, "answer the follow-up card instead")
    attempts = session.get("attempts") or {}
    media_format, ext = MEDIA[content_type]
    if wanted and wanted in attempts:
        known = attempts[wanted]
        if known.get("card_id") != card_id or known.get("status") != "awaiting_upload":
            raise VoiceError(409, "this attempt was already submitted")
        attempt_id, content_type = wanted, known["content_type"]
        key = known["audio_key"]
    else:
        if len(attempts) >= common.MAX_ATTEMPTS_PER_SESSION:
            raise VoiceError(409, "too many recordings in this session")
        attempt_id = wanted or uuid.uuid4().hex
        key = common.audio_key(user_id, session_id, card_id, attempt_id, ext)
        created = store.create_attempt(
            user_id,
            session_id,
            attempt_id,
            {
                "card_id": card_id,
                "status": "awaiting_upload",
                "content_type": content_type,
                "media_format": media_format,
                "audio_key": key,
            },
        )
        if not created:
            raise VoiceError(409, "this attempt was already submitted")
    limits = {"max_bytes": MAX_BYTES, "max_seconds": MAX_SECONDS}
    return response(201, views.answer_ticket(attempt_id, _upload_form(key, content_type), limits))


# POST /sessions/{id}/cards/{card_id}/hint
@_guard
def request_hint(event, context):
    user_id = common.user_id_from_event(event)
    session_id, card_id = common.path_ids(event, "id", "card_id")
    aws.use_tenant(user_id)
    session, _i, card = _own_card(user_id, session_id, card_id)
    if common.tab_submitted(session, common.card_tab(card)):
        raise VoiceError(409, "this tab is submitted, so it takes no hints")
    if session.get("mode", "learning") != "learning":
        raise VoiceError(409, "hints are not available in Grill mode")
    if card.get("status") not in store.OPEN_CARD:
        raise VoiceError(409, "this card is already answered")
    if not store.mark_hint_used(user_id, session_id, card_id):
        raise VoiceError(409, "hints are not available right now")
    return response(200, views.hint_view(card))


# POST /sessions/{id}/tabs/{tab}/submit
@_guard
def submit_tab(event, context):
    """Lock a tab and return its score. No body: the user, session and tab come from the token and the path.
    Needs at least one answered card (409 otherwise). The score is computed here from the stored evaluations
    with the grading weights, so no model is called. A repeat request returns the same result.
    """
    user_id = common.user_id_from_event(event)
    (session_id,) = common.path_ids(event, "id")
    tab = (event.get("pathParameters") or {}).get("tab")
    if tab not in state.TABS:
        raise VoiceError(404, "tab not found")
    aws.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        raise VoiceError(404, "session not found")
    ids = {c["card_id"] for c in session.get("flashcards") or [] if common.card_tab(c) == tab}
    mine = [c for c in scoring.answered_cards(session) if c["card_id"] in ids]
    if not mine:
        raise VoiceError(409, "answer at least one card before you submit this tab")
    if not common.tab_submitted(session, tab):
        if not store.mark_tab_submitted(user_id, session_id, tab):
            raise VoiceError(409, "this tab is not ready to submit")
        session = state.read_session(user_id, session_id)
        if not session:
            raise VoiceError(404, "session not found")
    score = scoring.compute_scores(mine)["domain_scores"].get(tab)
    return response(200, views.submit_view(session, tab, score, len(mine), len(ids) - len(mine)))
# GET /sessions/{id}/tabs/{tab}/cards
@_guard
def list_cards(event, context):
    """Cards of one tab through the response builder. `?include_audio=true` adds a Polly URL for each prompt."""
    user_id = common.user_id_from_event(event)
    (session_id,) = common.path_ids(event, "id")
    tab = (event.get("pathParameters") or {}).get("tab")
    if tab not in state.TABS:
        raise VoiceError(404, "tab not found")
    aws.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        raise VoiceError(404, "session not found")
    cards = views.cards_view(session, tab)
    wants_audio = str((event.get("queryStringParameters") or {}).get("include_audio", "")).lower() == "true"
    if wants_audio:
        stored = {c["card_id"]: c for c in session.get("flashcards") or []}
        for view in cards:
            try:
                view["prompt_audio_url"] = tts.prompt_audio_url(user_id, session_id, stored[view["card_id"]])
            except Exception:
                log.warning("no prompt audio for %s", view["card_id"], exc_info=True)
                view["prompt_audio_url"] = None
    body = {
        "session_id": session_id,
        "tab": tab,
        "mode": session.get("mode", "learning"),
        "tab_status": (session.get("tab_status") or {}).get(tab),
        "difficulty": (session.get("difficulty") or {}).get(tab),
        "streak": int((session.get("streak") or {}).get(tab, 0)),
        "progress": views.progress_view(session, tab),
        # Set when a newer resume index finished while the user was offline. The client offers a refresh.
        "pending_index_version": int(pending) if (pending := session.get("pending_index_version")) else None,
        "cards": cards,
    }
    return response(200, body)


# Delete recordings on request. No route yet: DELETE /profile (spec 09) and session delete call this.
def delete_audio(event, context=None):
    """Event: {user_id, session_id?}. Runs under the tenant role for that user."""
    user_id, session_id = event.get("user_id"), event.get("session_id")
    aws.use_tenant(user_id)
    return {"removed": audio.delete_audio(user_id, session_id)}


# EvaluateAnswer steps
def _scope(event: dict) -> tuple[str, str, str]:
    user_id, session_id, attempt_id = event.get("user_id"), event.get("session_id"), event.get("attempt_id")
    if not (isinstance(user_id, str) and user_id.strip() and common.valid_id(session_id) and common.valid_id(attempt_id)):
        raise ValueError("user_id, session_id and attempt_id are required")
    return user_id, session_id, attempt_id


def _fail(user_id: str, session_id: str, attempt_id: str, status: str, reason: str) -> bool:
    """Record a failed attempt and tell the user. The card keeps its status, so the user can record again."""
    changed = store.update_attempt(
        user_id, session_id, attempt_id, {"status": status, "reason": reason}, only_from=("awaiting_upload", "processing", "transcribed")
    )
    if changed:
        attempt = {**store.get_attempt(user_id, session_id, attempt_id), "attempt_id": attempt_id}
        notify.push_quietly(user_id, "evaluation_failed", views.failure_event(session_id, attempt, reason))
    return changed


def parse_upload(event, context=None):
    """First step. Event: the EventBridge 'Object Created' event. Returns the execution context, or {skip: true}."""
    detail = event.get("detail") or {}
    key = (detail.get("object") or {}).get("key", "")
    parsed = common.parse_audio_key(key)
    skip = {"skip": True}
    if not parsed or (detail.get("bucket") or {}).get("name") != env("DOCS_BUCKET"):
        return skip
    u, s, c, a = parsed["user_id"], parsed["session_id"], parsed["card_id"], parsed["attempt_id"]
    attempt = store.get_attempt(u, s, a) if s and a else {}
    if not attempt or attempt.get("card_id") != c or attempt.get("audio_key") != key:
        return skip  # not an upload we asked for
    if not store.claim_attempt(u, s, a):
        return skip  # a repeated event for an attempt already running
    store.mark_card_in_progress(u, s, c)
    if int((detail.get("object") or {}).get("size", 0)) > MAX_BYTES:
        _fail(u, s, a, "failed_transcription", "too_large")
        return skip
    return {"skip": False, "user_id": u, "session_id": s, "card_id": c, "attempt_id": a,
            "media_format": attempt["media_format"], "audio_key": key}


def _job_name(user_id: str, attempt_id: str) -> str:
    # Job names are account-wide, so the user is part of the name.
    return f"ic-{hashlib.sha256(user_id.encode()).hexdigest()[:16]}-{attempt_id}"[:200]


def start_transcription(event, context=None):
    u, s, a = _scope(event)
    c = event["card_id"]
    client = aws.transcribe()
    try:
        client.start_transcription_job(
            TranscriptionJobName=_job_name(u, a),
            LanguageCode="en-US",
            MediaFormat=event["media_format"],
            Media={"MediaFileUri": f"s3://{env('DOCS_BUCKET')}/{event['audio_key']}"},
            OutputBucketName=env("DOCS_BUCKET"),
            OutputKey=common.transcript_key(u, s, c, a),
            OutputEncryptionKMSKeyId=env("KMS_KEY_ARN"),
        )
    except client.exceptions.ConflictException:
        pass  # a retried step: the job is already running
    return {"name": _job_name(u, a), "polls": 0, "done": False, "failed": False, "reason": None}


def check_transcription(event, context=None):
    _scope(event)
    job = event["job"]
    polls = int(job.get("polls", 0)) + 1
    status = aws.transcribe().get_transcription_job(TranscriptionJobName=job["name"])["TranscriptionJob"]["TranscriptionJobStatus"]
    done, failed = status == "COMPLETED", status == "FAILED"
    if not done and not failed and polls >= MAX_POLLS:
        failed = True
    return {**job, "polls": polls, "done": done, "failed": failed, "reason": "transcription_failed" if failed else None}


def _spoken_seconds(data: dict) -> float:
    ends = [float(i["end_time"]) for i in (data.get("results") or {}).get("items", []) if i.get("end_time")]
    return max(ends, default=0.0)


def fetch_transcript(event, context=None):
    """Read the Transcribe output, keep the text on the attempt and delete the output file."""
    u, s, a = _scope(event)
    c = event["card_id"]
    existing = store.get_attempt(u, s, a).get("transcript")
    if existing:
        return {"ok": True, "text": existing}
    key, client = common.transcript_key(u, s, c, a), aws.s3()
    data = json.loads(client.get_object(Bucket=env("DOCS_BUCKET"), Key=key)["Body"].read())
    client.delete_object(Bucket=env("DOCS_BUCKET"), Key=key)  # raw speech does not stay in S3
    transcripts = (data.get("results") or {}).get("transcripts") or [{}]
    text = str(transcripts[0].get("transcript", "")).strip()
    if not text:
        return {"ok": False, "reason": "empty_transcript"}
    if _spoken_seconds(data) > MAX_SECONDS + common.SECONDS_TOLERANCE:
        return {"ok": False, "reason": "too_long"}
    text = text[: common.MAX_TRANSCRIPT_CHARS]
    store.update_attempt(u, s, a, {"status": "transcribed", "transcript": text}, only_from=("processing",))
    return {"ok": True, "text": text}


def load_card(event, context=None):
    u, s, a = _scope(event)
    attempt = store.get_attempt(u, s, a)
    found = store.find_card(state.read_session(u, s), attempt.get("card_id", ""))
    if not found:
        raise LookupError("card not found")
    agent = common.OWNER.get(found[1].get("card_type"))
    if not agent:
        raise ValueError("card has an unknown card_type")
    return {"card": {k: v for k, v in found[1].items() if k != "tab"}, "agent": agent}


def apply_result(event, context=None):
    u, s, a = _scope(event)
    result = event.get("result")
    if not isinstance(result, dict):
        raise ValueError("result is required")
    return store.apply_result(u, s, a, result, str(event.get("agent")))


def notify_result(event, context=None):
    """Send `evaluation_ready`. What goes out is decided by the response builder from the stored record."""
    u, s, a = _scope(event)
    session = state.read_session(u, s)
    attempt = {**(session.get("attempts") or {}).get(a, {}), "attempt_id": a}
    mode = session.get("mode", "learning")
    payload = views.evaluation_event(mode, s, attempt)
    if payload["status"] == "evaluated":
        evaluation = attempt["evaluation"]
        pairs = [("feedback_audio_url", lambda: tts.feedback_audio_url(u, s, attempt["card_id"], evaluation["feedback"], mode))]
        follow = evaluation.get("follow_up_card")
        if follow:
            pairs.append(("prompt_audio_url", lambda: tts.prompt_audio_url(u, s, follow)))
        for name, make in pairs:
            try:
                url = make()
            except Exception:
                log.warning("could not make %s", name, exc_info=True)
                continue
            if name == "feedback_audio_url":
                payload[name] = url
            elif payload.get("follow_up_card"):
                payload["follow_up_card"][name] = url
    return {"sent": notify.push_quietly(u, "evaluation_ready", payload)}


def fail_attempt(event, context=None):
    """Event: {user_id, session_id, attempt_id, stage, state}. `state` is the execution state at the failure."""
    u, s, a = _scope(event)
    stage, where = event.get("stage"), event.get("state") or {}
    if stage == "transcription":
        reason = next(
            (r for r in ((where.get("transcript") or {}).get("reason"), (where.get("job") or {}).get("reason")) if r in views.REASONS),
            "transcription_failed",
        )
        return {"failed": _fail(u, s, a, "failed_transcription", reason)}
    if stage != "evaluation":
        raise ValueError("stage must be transcription or evaluation")
    error = (where.get("error") or {}).get("Error")
    reason = "specialist_unavailable" if error == "AgentNotDeployed" else "evaluation_failed"
    return {"failed": _fail(u, s, a, "failed_evaluation", reason)}
