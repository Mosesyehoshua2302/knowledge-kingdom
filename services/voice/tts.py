"""Polly text-to-speech with a per-card cache in S3.

Card prompt audio is cached at `{user_id}/tts/{session_id}/{card_id}.mp3`, feedback
audio at `{user_id}/tts/{session_id}/{card_id}-feedback.mp3`. Only one attempt per
card is ever applied, so one feedback file per card is enough. The voice comes from
`UserProfile.preferences.voice` (default Joanna). Neural engine, en-US only.
"""
from botocore.exceptions import ClientError

from . import aws
from .common import URL_EXPIRES_SECONDS, env, safe_voice, tts_key

MAX_CHARS = 2900  # Polly accepts 3000 billed characters per call
_MISSING = ("404", "NoSuchKey", "NotFound")


def voice_for(user_id: str) -> str:
    profile = aws.dynamodb().Table(env("USER_PROFILE_TABLE")).get_item(Key={"user_id": user_id}).get("Item", {})
    return safe_voice((profile.get("preferences") or {}).get("voice"))


def _cached(key: str) -> bool:
    try:
        aws.s3().head_object(Bucket=env("DOCS_BUCKET"), Key=key)
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in _MISSING:
            return False
        raise


def _speak(user_id: str, key: str, text: str) -> str:
    """Return a short-lived URL for the audio at `key`, synthesizing it first when it is not cached."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text is required")
    bucket = env("DOCS_BUCKET")
    if not _cached(key):
        out = aws.polly().synthesize_speech(
            Text=text.strip()[:MAX_CHARS], OutputFormat="mp3", VoiceId=voice_for(user_id), Engine="neural", LanguageCode="en-US"
        )
        aws.s3().put_object(Bucket=bucket, Key=key, Body=out["AudioStream"].read(), ContentType="audio/mpeg")
    return aws.s3().generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=URL_EXPIRES_SECONDS)


def prompt_audio_url(user_id: str, session_id: str, card: dict) -> str:
    return _speak(user_id, tts_key(user_id, session_id, card["card_id"]), card["prompt_content"])


def feedback_audio_url(user_id: str, session_id: str, card_id: str, text: str, mode: str) -> str:
    """Spoken feedback. Refused outside Learning mode, as a second guard behind the response builder."""
    if mode != "learning":
        raise PermissionError("feedback audio is only available in Learning mode")
    return _speak(user_id, tts_key(user_id, session_id, card_id, "feedback"), text)
