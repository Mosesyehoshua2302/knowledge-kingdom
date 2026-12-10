"""Search providers for the web_search tool.

Neither provider raises. `search_with_status` returns the results and a short
error reason (or None), which the handler passes straight back to the caller.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from agents.shared.search_types import SearchResult

log = logging.getLogger()

TAVILY_URL = "https://api.tavily.com/search"
SNIPPET_MAX = 500
# The Lambda timeout is 15 s. Stay under it, retry included.
BUDGET_SECONDS = 12.0
RETRYABLE_LIMITS = {429, 432, 433}

# http(url, body, headers, timeout) -> (status, response headers, response body)
HttpFn = Callable[[str, bytes, dict, float], "tuple[int, dict, bytes]"]


def load_domains() -> list[str]:
    path = Path(__file__).with_name("domains.json")
    return [d.strip().lower() for d in json.loads(path.read_text()) if d.strip()]


def covered(url: str, domains: list[str]) -> bool:
    """True when the URL host (and path, if the entry has one) is in the list."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path or "/"
    for entry in domains:
        entry_host, _, entry_path = entry.partition("/")
        if host != entry_host and not host.endswith("." + entry_host):
            continue
        if not entry_path:
            return True
        prefix = "/" + entry_path.strip("/")
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def to_date(value) -> str | None:
    """Tavily's published_date as YYYY-MM-DD. The docs show an RFC 2822 string; ISO is accepted too."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return None


def urllib_http(url: str, body: bytes, headers: dict, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 fixed https URL
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers or {}), err.read()


class NullSearchProvider:
    """No key or no provider configured. Finds nothing."""

    def search(self, query: str) -> list[SearchResult]:
        return []

    def search_with_status(self, query: str, max_results: int = 5):
        return [], "search is not configured"


class TavilySearchProvider:
    def __init__(
        self,
        api_key: str,
        domains: list[str] | None = None,
        http: HttpFn = urllib_http,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        search_depth: str = "basic",
    ):
        self._key = api_key
        self._domains = domains if domains is not None else load_domains()
        self._http = http
        self._sleep = sleep
        self._clock = clock
        self._depth = search_depth

    def search(self, query: str) -> list[SearchResult]:
        return self.search_with_status(query)[0]

    def body(self, query: str, max_results: int) -> dict:
        return {
            "query": query,
            "max_results": max_results,
            "search_depth": self._depth,
            "topic": "general",
            "include_domains": self._domains,
            "include_domains_mode": "restrict",
            "include_published_date": True,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }

    def search_with_status(self, query: str, max_results: int = 5):
        payload = json.dumps(self.body(query, max_results)).encode()
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        deadline = self._clock() + BUDGET_SECONDS
        retried = False
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                return [], "search timed out"
            try:
                status, resp_headers, raw = self._http(TAVILY_URL, payload, headers, remaining)
            except TimeoutError:
                return [], "search timed out"
            except Exception as err:
                # Log the type only. The message can echo request details.
                log.warning("tavily request failed: %s", type(err).__name__)
                if "timed out" in str(err).lower():
                    return [], "search timed out"
                return [], "search unavailable"
            if status == 200:
                return self._map(raw, max_results), None
            log.warning("tavily returned %s", status)
            if status in RETRYABLE_LIMITS and not retried:
                wait = _retry_after(resp_headers)
                if wait is not None and wait < deadline - self._clock():
                    retried = True
                    self._sleep(wait)
                    continue
            return [], _reason(status)

    def _map(self, raw: bytes, max_results: int) -> list[SearchResult]:
        try:
            items = json.loads(raw).get("results") or []
        except (ValueError, AttributeError):
            return []
        kept = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if not isinstance(url, str) or not url.startswith("https://") or not covered(url, self._domains):
                continue
            score = item.get("score")
            kept.append((
                score if isinstance(score, (int, float)) else 0,
                SearchResult(
                    title=str(item.get("title") or ""),
                    url=url,
                    published=to_date(item.get("published_date")),
                    snippet=str(item.get("content") or "")[:SNIPPET_MAX],
                ),
            ))
        kept.sort(key=lambda pair: pair[0], reverse=True)  # stable, so ties keep Tavily's order
        return [r for _, r in kept][:max_results]


def _retry_after(headers: dict) -> float | None:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return max(0.0, float(value))
            except (TypeError, ValueError):
                return None
    return None


def _reason(status: int) -> str:
    if status == 401:
        return "search key was rejected"
    if status in (429, 432, 433):
        return "search rate or plan limit reached"
    if status == 434:
        return "search capacity unavailable"
    if status >= 500:
        return "search service error"
    return f"search request failed ({status})"


_cached_key: str | None = None


def _read_key(secret_arn: str) -> str:
    global _cached_key
    if _cached_key is None:
        import boto3  # in the Lambda runtime

        value = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn).get("SecretString") or ""
        _cached_key = value.strip()
    return _cached_key


def get_provider(read_key: Callable[[str], str] = _read_key):
    """Tavily when the key is set. Null for any other setting, a missing secret or an empty key."""
    arn = os.environ.get("TAVILY_SECRET_ARN", "")
    if os.environ.get("SEARCH_PROVIDER", "tavily") != "tavily" or not arn:
        return NullSearchProvider()
    try:
        key = read_key(arn)
    except Exception as err:
        log.warning("could not read the search secret: %s", type(err).__name__)
        return NullSearchProvider()
    if not key:
        return NullSearchProvider()
    return TavilySearchProvider(key, search_depth=os.environ.get("TAVILY_SEARCH_DEPTH", "basic"))
