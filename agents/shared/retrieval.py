"""The one way agents read resume and JD chunks from the Knowledge Base.

The metadata filter is always built here from `user_id` and `version`, so an
agent cannot run an unscoped query. Agents never call `Retrieve` directly.
"""
import functools
import os

MAX_TOP_K = 50
SOURCE_TYPES = ("resume", "jd")


@functools.lru_cache(maxsize=None)
def _client():
    import boto3

    return boto3.client("bedrock-agent-runtime")


def build_filter(user_id: str, version: int, session_id: str | None = None, source_type: str | None = None, chunk_id: str | None = None
) -> dict:
    """Metadata filter for one user's chunks at one version."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id is required")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("version is required and must be a positive integer")
    if source_type is not None and source_type not in SOURCE_TYPES:
        raise ValueError(f"source_type must be one of {SOURCE_TYPES}")
    if source_type == "jd" and not session_id:
        raise ValueError("session_id is required for JD chunks")
    if session_id is not None and (not isinstance(session_id, str) or not session_id.strip()):
        raise ValueError("session_id must be a non-empty string")
    if chunk_id is not None and (not isinstance(chunk_id, str) or not chunk_id.strip()):
        raise ValueError("chunk_id must be a non-empty string")
    clauses = [
        {"equals": {"key": "user_id", "value": user_id}},
        {"equals": {"key": "version", "value": version}},
    ]
    if session_id:
        clauses.append({"equals": {"key": "session_id", "value": session_id}})
    if source_type:
        clauses.append({"equals": {"key": "source_type", "value": source_type}})
    if chunk_id:
        clauses.append({"equals": {"key": "chunk_id", "value": chunk_id}})
    return {"andAll": clauses}


def retrieve(
    user_id: str,
    version: int,
    query: str,
    session_id: str | None = None,
    source_type: str | None = None,
    top_k: int = 8,
    chunk_id: str | None = None,
) -> list[dict]:
    """Return up to `top_k` chunks as `{chunk_id, text, score, metadata}`.

    JD chunks are version 1 (a session has one JD). Passing `session_id`
    limits results to that session's JD chunks, since resume chunks have none.
    """
    flt = build_filter(user_id, version, session_id, source_type, chunk_id)
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query is required")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= MAX_TOP_K:
        raise ValueError(f"top_k must be between 1 and {MAX_TOP_K}")
    out = _client().retrieve(
        knowledgeBaseId=os.environ["KNOWLEDGE_BASE_ID"],
        retrievalQuery={"text": query},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": top_k, "filter": flt}},
    )
    results = []
    for r in out.get("retrievalResults", []):
        meta = r.get("metadata", {})
        # Second check in case the filter is ever misapplied upstream.
        if meta.get("user_id") != user_id or meta.get("version") != version:
            continue
        results.append(
            {
                "chunk_id": meta.get("chunk_id"),
                "text": r.get("content", {}).get("text", ""),
                "score": r.get("score"),
                "metadata": meta,
            }
        )
    return results


def retrieve_chunk(
    user_id: str, version: int, chunk_id: str, session_id: str | None = None, source_type: str | None = None
) -> list[dict]:
    """Fetch one chunk by id, with the same user and version filter as every other read.
    The chunk id is also the query text, because Retrieve needs one; the metadata filter does the match.
    """
    return retrieve(user_id, version, chunk_id, session_id=session_id, source_type=source_type, top_k=1, chunk_id=chunk_id)
