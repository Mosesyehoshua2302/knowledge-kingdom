"""One check on model-written text before it is stored: Bedrock ApplyGuardrail.

The guardrail itself (denied topics, content filters, grounding thresholds) is
created by the CDK security stack. The runtime only needs its id and version,
which the stack sets as GUARDRAIL_ID and GUARDRAIL_VERSION. With no id set (a
local run), the check is skipped. Deployed runtimes always have one.

Text is checked as OUTPUT, with the retrieved chunks as the grounding source so
the contextual grounding filter can catch claims the chunks do not support.
A failed call raises, so unchecked text is never treated as allowed.
Nothing here logs the text.
"""
import functools
import os
from dataclasses import dataclass

# ApplyGuardrail limits the size of one request. Longer grounding text is cut.
MAX_GROUNDING_CHARS = 60000
QUERY = "Write interview material that stays within the source."


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    guardrail_id: str


@functools.lru_cache(maxsize=None)
def _client():
    import boto3

    return boto3.client("bedrock-runtime")


def guardrail_id() -> str:
    return os.environ.get("GUARDRAIL_ID", "").strip()


def apply(text: str, grounding_chunks, client=None) -> Verdict:
    """Check `text` against the guardrail. `grounding_chunks` is a list of source strings."""
    gid = guardrail_id()
    if not gid or not str(text).strip():
        return Verdict(True, gid)
    source = "\n\n".join(str(c) for c in (grounding_chunks or []))[:MAX_GROUNDING_CHARS]
    content = [{"text": {"text": str(text), "qualifiers": ["guard_content"]}}]
    if source.strip():
        # Only with a source: the contextual grounding check needs both a source and a query.
        content = [
            {"text": {"text": source, "qualifiers": ["grounding_source"]}},
            {"text": {"text": QUERY, "qualifiers": ["query"]}},
            *content,
        ]
    out = (client or _client()).apply_guardrail(
        guardrailIdentifier=gid,
        guardrailVersion=os.environ.get("GUARDRAIL_VERSION", "DRAFT"),
        source="OUTPUT",
        content=content,
    )
    return Verdict(out.get("action") != "GUARDRAIL_INTERVENED", gid)
