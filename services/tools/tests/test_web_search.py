import json
import logging
from types import SimpleNamespace

import pytest

from services.tools.web_search import handler as h
from services.tools.web_search import providers as p

DOMAINS = ["docs.aws.amazon.com", "aws.amazon.com/blogs", "go.dev/doc"]
FAKE_KEY = "tvly-test"


class FakeHttp:
    """Plays back (status, headers, body) tuples and records each request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, json.loads(body), headers, timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok(*results):
    return 200, {}, json.dumps({"results": list(results)}).encode()


def item(url="https://docs.aws.amazon.com/a", **kw):
    base = {"title": "T", "url": url, "content": "body", "score": 0.5, "published_date": None}
    base.update(kw)
    return base


def provider(http, sleeps=None):
    return p.TavilySearchProvider(
        FAKE_KEY, domains=DOMAINS, http=http,
        sleep=(sleeps.append if sleeps is not None else lambda s: None), clock=lambda: 0.0,
    )


def ctx(name="web-search___web_search"):
    return SimpleNamespace(client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": name}))


# request body

def test_request_body_matches_spec_and_carries_no_user_data():
    http = FakeHttp(ok())
    provider(http).search_with_status("kubernetes pod probes", 3)
    url, body, headers, _ = http.calls[0]
    assert url == "https://api.tavily.com/search"
    assert headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert body == {
        "query": "kubernetes pod probes", "max_results": 3, "search_depth": "basic",
        "topic": "general", "include_domains": DOMAINS, "include_domains_mode": "restrict",
        "include_published_date": True, "include_answer": False,
        "include_raw_content": False, "include_images": False,
    }


def test_shipped_domains_file_is_valid():
    domains = p.load_domains()
    assert 0 < len(domains) <= 300
    assert "aws.amazon.com/blogs" in domains
    assert all(d == d.lower() and not d.startswith("http") for d in domains)


# domain filtering

@pytest.mark.parametrize("url,expected", [
    ("https://docs.aws.amazon.com/lambda/x", True),
    ("https://aws.amazon.com/blogs/compute/post", True),
    ("https://aws.amazon.com/blogs", True),
    ("https://aws.amazon.com/pricing", False),
    ("https://aws.amazon.com/blogsy/x", False),
    ("https://docs.aws.amazon.com.example.com/x", False),
    ("https://sub.docs.aws.amazon.com/x", True),
    ("https://go.dev/doc/effective_go", True),
    ("https://go.dev/blog/x", False),
    ("https://example.com/", False),
])
def test_covered(url, expected):
    assert p.covered(url, DOMAINS) is expected


def test_results_outside_domains_or_not_https_or_without_url_are_dropped():
    http = FakeHttp(ok(
        item("https://docs.aws.amazon.com/keep"),
        item("http://docs.aws.amazon.com/plain"),
        item("https://example.com/off"),
        item("https://aws.amazon.com/pricing"),
        item(url=None),
        item(url=""),
    ))
    results, error = provider(http).search_with_status("q")
    assert error is None
    assert [r.url for r in results] == ["https://docs.aws.amazon.com/keep"]


def test_results_are_ordered_by_score_and_capped():
    http = FakeHttp(ok(
        item("https://docs.aws.amazon.com/low", score=0.1),
        item("https://docs.aws.amazon.com/high", score=0.9),
        item("https://docs.aws.amazon.com/mid", score=0.5),
    ))
    results, _ = provider(http).search_with_status("q", 2)
    assert [r.url.rsplit("/", 1)[1] for r in results] == ["high", "mid"]


# dates and snippets

@pytest.mark.parametrize("raw,expected", [
    ("Tue, 11 Mar 2025 17:00:00 GMT", "2025-03-11"),
    ("2025-12-29", "2025-12-29"),
    ("2025-12-29T08:30:00Z", "2025-12-29"),
    (None, None), ("", None), ("last week", None), (20250311, None),
])
def test_published_date_conversion(raw, expected):
    assert p.to_date(raw) == expected


def test_snippet_is_cut_to_500_and_date_is_mapped():
    http = FakeHttp(ok(item(content="x" * 900, published_date="Tue, 11 Mar 2025 17:00:00 GMT")))
    (r,), _ = provider(http).search_with_status("q")
    assert len(r.snippet) == 500
    assert r.published == "2025-03-11"


# errors

@pytest.mark.parametrize("status,reason", [
    (401, "search key was rejected"),
    (429, "search rate or plan limit reached"),
    (432, "search rate or plan limit reached"),
    (433, "search rate or plan limit reached"),
    (434, "search capacity unavailable"),
    (500, "search service error"),
    (503, "search service error"),
    (400, "search request failed (400)"),
    (422, "search request failed (422)"),
])
def test_error_statuses_return_a_reason_and_no_results(status, reason):
    results, error = provider(FakeHttp((status, {}, b"{}"))).search_with_status("q")
    assert results == [] and error == reason


def test_rate_limit_retries_once_after_retry_after():
    sleeps = []
    http = FakeHttp((429, {"Retry-After": "2"}, b"{}"), ok(item()))
    results, error = provider(http, sleeps).search_with_status("q")
    assert error is None and len(results) == 1
    assert sleeps == [2.0] and len(http.calls) == 2


def test_rate_limit_retries_only_once():
    sleeps = []
    http = FakeHttp((429, {"retry-after": "1"}, b"{}"), (429, {"retry-after": "1"}, b"{}"))
    results, error = provider(http, sleeps).search_with_status("q")
    assert results == [] and error == "search rate or plan limit reached"
    assert len(http.calls) == 2 and sleeps == [1.0]


def test_no_retry_when_wait_would_pass_the_timeout():
    sleeps = []
    http = FakeHttp((429, {"Retry-After": "60"}, b"{}"))
    _, error = provider(http, sleeps).search_with_status("q")
    assert error == "search rate or plan limit reached"
    assert sleeps == [] and len(http.calls) == 1


def test_no_retry_without_retry_after():
    http = FakeHttp((432, {}, b"{}"))
    provider(http).search_with_status("q")
    assert len(http.calls) == 1


def test_timeout_and_connection_failure():
    assert provider(FakeHttp(TimeoutError())).search_with_status("q") == ([], "search timed out")
    assert provider(FakeHttp(OSError("boom"))).search_with_status("q") == ([], "search unavailable")


def test_bad_json_from_tavily_gives_no_results():
    assert provider(FakeHttp((200, {}, b"not json"))).search_with_status("q") == ([], None)


def test_key_is_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    provider(FakeHttp((401, {}, b"{}"))).search_with_status("q")
    provider(FakeHttp(OSError(f"Bearer {FAKE_KEY}"))).search_with_status("q")
    assert FAKE_KEY not in caplog.text


# providers

def test_null_provider():
    assert p.NullSearchProvider().search("q") == []
    assert p.NullSearchProvider().search_with_status("q") == ([], "search is not configured")


def test_get_provider_missing_or_empty_key_is_null(monkeypatch):
    monkeypatch.setenv("SEARCH_PROVIDER", "tavily")
    monkeypatch.delenv("TAVILY_SECRET_ARN", raising=False)
    assert isinstance(p.get_provider(), p.NullSearchProvider)
    monkeypatch.setenv("TAVILY_SECRET_ARN", "arn:aws:secretsmanager:us-east-1:111111111111:secret:fake")
    assert isinstance(p.get_provider(lambda arn: ""), p.NullSearchProvider)

    def broken(arn):
        raise RuntimeError("denied")

    assert isinstance(p.get_provider(broken), p.NullSearchProvider)
    assert isinstance(p.get_provider(lambda arn: FAKE_KEY), p.TavilySearchProvider)


def test_get_provider_other_setting_is_null(monkeypatch):
    monkeypatch.setenv("SEARCH_PROVIDER", "null")
    monkeypatch.setenv("TAVILY_SECRET_ARN", "arn:fake")
    assert isinstance(p.get_provider(lambda arn: FAKE_KEY), p.NullSearchProvider)


# handler

class StubProvider:
    def __init__(self, results=(), error=None):
        self.results, self.error, self.calls = list(results), error, []

    def search_with_status(self, query, max_results):
        self.calls.append((query, max_results))
        return self.results, self.error


@pytest.fixture
def stub(monkeypatch):
    s = StubProvider([p.SearchResult("T", "https://docs.aws.amazon.com/a", "2025-03-11", "s")])
    monkeypatch.setattr(h.providers, "get_provider", lambda: s)
    return s


def test_handler_returns_output_shape(stub):
    out = h.handler({"query": " lambda timeouts ", "max_results": 3}, ctx())
    assert out == {"results": [{"title": "T", "url": "https://docs.aws.amazon.com/a",
                                "published": "2025-03-11", "snippet": "s"}], "error": None}
    assert stub.calls == [("lambda timeouts", 3)]


def test_handler_defaults_max_results_to_5(stub):
    h.handler({"query": "q"}, ctx())
    assert stub.calls == [("q", 5)]


@pytest.mark.parametrize("name", ["web-search___web_search", "web_search"])
def test_handler_accepts_prefixed_and_bare_tool_name(stub, name):
    assert h.handler({"query": "q"}, ctx(name))["error"] is None


@pytest.mark.parametrize("context", [ctx("web-search___other"), ctx(None), SimpleNamespace(), None])
def test_handler_rejects_unknown_tool(stub, context):
    assert h.handler({"query": "q"}, context) == {"results": [], "error": "unknown tool"}
    assert stub.calls == []


@pytest.mark.parametrize("event", [
    {}, {"query": ""}, {"query": "   "}, {"query": 5}, {"query": "x" * 201},
    {"query": "q", "max_results": 0}, {"query": "q", "max_results": 6},
    {"query": "q", "max_results": "3"}, {"query": "q", "max_results": True},
    {"query": "q", "max_results": 2.5}, "text", None,
])
def test_handler_rejects_bad_input(stub, event):
    out = h.handler(event, ctx())
    assert out["results"] == [] and out["error"]
    assert stub.calls == []


def test_handler_accepts_200_char_query(stub):
    assert h.handler({"query": "x" * 200}, ctx())["error"] is None


def test_handler_ignores_scope_fields_in_input(stub):
    h.handler({"query": "q", "user_id": "u1", "session_id": "s1"}, ctx())
    assert stub.calls == [("q", 5)]


def test_handler_passes_provider_error_through(monkeypatch):
    monkeypatch.setattr(h.providers, "get_provider", lambda: StubProvider(error="search rate or plan limit reached"))
    assert h.handler({"query": "q"}, ctx()) == {"results": [], "error": "search rate or plan limit reached"}


def test_handler_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("secret " + FAKE_KEY)

    monkeypatch.setattr(h.providers, "get_provider", boom)
    assert h.handler({"query": "q"}, ctx()) == {"results": [], "error": "search unavailable"}


def test_handler_with_missing_key_is_a_clean_error(monkeypatch):
    monkeypatch.delenv("TAVILY_SECRET_ARN", raising=False)
    out = h.handler({"query": "q"}, ctx())
    assert out == {"results": [], "error": "search is not configured"}
