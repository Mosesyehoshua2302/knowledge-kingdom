"""Limits, key layout, errors and request parsing for the voice answer loop."""
import json
import os
import re

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 180
# The client states the length up front. Transcribe reports the real one, which
# can run a little over because of encoder padding.
SECONDS_TOLERANCE = 5
MAX_TRANSCRIPT_CHARS = 10000
MAX_ATTEMPTS_PER_SESSION = 150
UPLOAD_EXPIRES_SECONDS = 300
URL_EXPIRES_SECONDS = 900

# content type -> (Transcribe MediaFormat, file extension)
MEDIA = {
    "audio/webm": ("webm", "webm"),
    "audio/wav": ("wav", "wav"),
}

# Same name and value as the storage stack. A test compares them.
AUDIO_TAG_KEY = "retention"
AUDIO_TAG_VALUE = "audio-30d"

# card_type -> agent that owns the card (and so evaluates the answer).
OWNER = {
    "technical": "technical",
    "behavioral": "behavioral",
    "experience": "experience_auditor",
    "company": "company_researcher",
}

DEFAULT_VOICE = "Joanna"
# tab_status of a tab the user has submitted. It takes no new answers or hints after that.
SUBMITTED = "submitted"
def card_tab(card: dict) -> str:
    return card.get("tab") or card.get("card_type")
def tab_submitted(session: dict, tab: str) -> bool:
    """Pure check on a session row the caller already read for its own user."""
    return (session.get("tab_status") or {}).get(tab) == SUBMITTED

_USER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_VOICE = re.compile(r"^[A-Za-z]{2,24}$")


class VoiceError(Exception):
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
    """The Cognito `sub` claim set by the API Gateway authorizer. Never read from the body."""
    try:
        sub = event["requestContext"]["authorizer"]["claims"]["sub"]
    except (KeyError, TypeError):
        raise VoiceError(401, "missing user identity") from None
    if not isinstance(sub, str) or not _USER_ID.match(sub):
        raise VoiceError(401, "invalid user identity")
    return sub


def path_ids(event: dict, *names: str) -> tuple[str, ...]:
    """Path parameters, or a 404 when one is missing or not a plain id."""
    params = event.get("pathParameters") or {}
    values = tuple(params.get(n) for n in names)
    if not all(isinstance(v, str) and _ID.match(v) for v in values):
        raise VoiceError(404, "not found")
    return values


def parse_json_body(event: dict) -> dict:
    raw = event.get("body")
    if not raw:
        raise VoiceError(400, "request body is empty")
    try:
        body = json.loads(raw)
    except ValueError:
        raise VoiceError(400, "request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise VoiceError(400, "request body must be a JSON object")
    return body


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def safe_voice(value) -> str:
    """A Polly voice name from the user's preferences, or the default."""
    return value if isinstance(value, str) and _VOICE.match(value) else DEFAULT_VOICE


# Key layout. Every key starts with the user id.
def audio_prefix(user_id: str, session_id: str | None = None, card_id: str | None = None) -> str:
    parts = [user_id, "audio"] + [p for p in (session_id, card_id) if p]
    return "/".join(parts) + "/"


def audio_key(user_id: str, session_id: str, card_id: str, attempt_id: str, ext: str) -> str:
    return f"{audio_prefix(user_id, session_id, card_id)}{attempt_id}.{ext}"


def transcript_key(user_id: str, session_id: str, card_id: str, attempt_id: str) -> str:
    return f"{user_id}/transcripts/{session_id}/{card_id}/{attempt_id}.json"


def tts_key(user_id: str, session_id: str, card_id: str, kind: str = "prompt") -> str:
    """Card prompt audio is `{user_id}/tts/{session_id}/{card_id}.mp3`. Feedback audio sits beside it."""
    suffix = "" if kind == "prompt" else f"-{kind}"
    return f"{user_id}/tts/{session_id}/{card_id}{suffix}.mp3"


_AUDIO_KEY = re.compile(
    r"^(?P<user_id>[^/]+)/audio/(?P<session_id>[^/]+)/(?P<card_id>[^/]+)/(?P<attempt_id>[A-Za-z0-9_-]+)\.(?P<ext>[a-z0-9]+)$"
)


def parse_audio_key(key: str) -> dict | None:
    """Describe an uploaded audio key, or return None for any other key."""
    m = _AUDIO_KEY.match(key or "")
    if not m or not _USER_ID.match(m["user_id"]) or not valid_id(m["session_id"]) or not valid_id(m["card_id"]):
        return None
    return m.groupdict()
