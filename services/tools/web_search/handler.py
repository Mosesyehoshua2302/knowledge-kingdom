"""Lambda entry point for the gateway's web_search tool."""
import logging
import os

from . import providers

log = logging.getLogger()
log.setLevel(logging.INFO)

TOOL_NAME = "web_search"
QUERY_MAX = 200
DELIMITER = "___"


def _tool_name(context) -> str | None:
    """The gateway sends `<target>___<tool>` in the client context. Strip the target prefix."""
    try:
        full = context.client_context.custom["bedrockAgentCoreToolName"]
    except (AttributeError, KeyError, TypeError):
        return None
    if not isinstance(full, str):
        return None
    return full.split(DELIMITER, 1)[1] if DELIMITER in full else full


def _fail(reason: str) -> dict:
    return {"results": [], "error": reason}


def handler(event, context):
    try:
        if _tool_name(context) != TOOL_NAME:
            return _fail("unknown tool")
        event = event if isinstance(event, dict) else {}
        query = event.get("query")
        if not isinstance(query, str) or not query.strip() or len(query.strip()) > QUERY_MAX:
            return _fail(f"query must be 1 to {QUERY_MAX} characters")
        cap = int(os.environ.get("MAX_RESULTS", "5"))
        wanted = event.get("max_results", 5)
        if isinstance(wanted, bool) or not isinstance(wanted, int) or not 1 <= wanted <= 5:
            return _fail("max_results must be 1 to 5")
        results, error = providers.get_provider().search_with_status(query.strip(), min(wanted, cap))
        return {
            "results": [
                {"title": r.title, "url": r.url, "published": r.published, "snippet": r.snippet}
                for r in results
            ],
            "error": error,
        }
    except Exception as err:
        log.error("web_search failed: %s", type(err).__name__)
        return _fail("search unavailable")
