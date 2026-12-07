"""Audio retention. Objects expire after 30 days through the bucket lifecycle (tag `retention=audio-30d`).
This is the sooner, on-request delete: a user's recordings, and any leftover Transcribe output.
"""
from . import aws, common
from .common import env


def delete_audio(user_id: str, session_id: str | None = None) -> int:
    """Delete one session's recordings, or all of the user's when `session_id` is None. Returns the object count.

    Call `aws.use_tenant(user_id)` first so IAM limits this to the user's own keys.
    Session history keeps its transcripts and evaluations; only the audio goes.
    """
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    if session_id is not None and not common.valid_id(session_id):
        raise ValueError("bad session_id")
    prefixes = [common.audio_prefix(user_id, session_id)]
    prefixes.append(f"{user_id}/transcripts/" + (f"{session_id}/" if session_id else ""))
    client, bucket, removed = aws.s3(), env("DOCS_BUCKET"), 0
    for prefix in prefixes:
        token = None
        while True:
            kwargs = {"Bucket": bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            page = client.list_objects_v2(**kwargs)
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                client.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
                removed += len(keys)
            token = page.get("NextContinuationToken")
            if not token:
                break
    return removed
