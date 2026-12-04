"""Keep the two newest resume versions per user (Req 5)."""
import logging

from . import aws
from .common import chunk_root, env

log = logging.getLogger(__name__)
KEEP = 2


def list_versions(user_id: str) -> list[int]:
    """Resume versions that have objects in S3, from the `{user_id}/resume/v{n}/` prefixes."""
    if not user_id:
        raise ValueError("user_id is required")
    prefix = f"{user_id}/resume/"
    versions = []
    paginator = aws.s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=env("DOCS_BUCKET"), Prefix=prefix, Delimiter="/"):
        for cp in page.get("CommonPrefixes", []):
            name = cp["Prefix"][len(prefix):].strip("/")
            if name.startswith("v") and name[1:].isdigit():
                versions.append(int(name[1:]))
    return sorted(versions)


def versions_to_delete(versions: list[int], keep: int = KEEP) -> list[int]:
    """Everything but the `keep` newest versions."""
    ordered = sorted(set(versions))
    return ordered[:-keep] if len(ordered) > keep else []


def _delete_prefix(prefix: str) -> int:
    s3 = aws.s3()
    bucket = env("DOCS_BUCKET")
    removed = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:
            s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
            removed += len(keys)
    return removed


def enforce(user_id: str) -> list[int]:
    """Delete old versions' files and chunk files. Returns the versions removed.

    Runs only after a version indexes successfully, so the newest good version
    is always one of the two kept. Sessions pinned to a deleted version lose
    their resume chunks; spec 09's refresh prompt moves them forward.

    Only the user's own prefixes are touched. The caller re-syncs the data
    source afterwards so the vectors for the deleted chunks go too.
    """
    doomed = versions_to_delete(list_versions(user_id))
    for v in doomed:
        _delete_prefix(f"{user_id}/resume/v{v}/")
        _delete_prefix(chunk_root(user_id, "resume", v))
        log.info("deleted resume version %s for a user", v)
    return doomed
