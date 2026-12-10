"""Spec 08 task 3: prompt text, brief rules, search seam, entrypoint and fixture runs for the Company Researcher."""
import copy
import inspect
import json
import logging
import re
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from agents.company_researcher import agent
from agents.company_researcher.search import NullSearchProvider, SearchResult, search_web
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval, state
from agents.shared.jd_tools import JDTools
from agents.shared.validate import SchemaError, validate
from fixtures import guardrail as guardrail_stub
from fixtures.builders import read
from ingestion.split import split_jd

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
USER, SESSION = "user-a", "s1"
TODAY = "2026-01-15"
UNKNOWN = {"text": None, "status": "unknown", "source": None, "date": None}
URL = "https://news.example.com/northwind-opens-lab"


def golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


@pytest.fixture
def kb(monkeypatch):
    chunks = (
        split_jd(USER, SESSION, 1, read("jd_backend.txt"))
        + split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))
        + split_jd(USER, "s2", 1, read("jd_labeled.txt"))
    )
    stub = StubKnowledgeBase(chunks)
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    return stub


@pytest.fixture
def session(monkeypatch, kb):
    for k, v in {
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "SESSION_TABLE": "SessionState",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    monkeypatch.setattr(agent, "_today", lambda: TODAY)
    state._resource.cache_clear()
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(
            TableName="SessionState",
            KeySchema=[{"AttributeName": "user_id", "KeyType": "HASH"}, {"AttributeName": "session_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "user_id", "AttributeType": "S"}, {"AttributeName": "session_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.put_item(Item={"user_id": USER, "session_id": SESSION, "index_version": 1, "mode": "learning", "tab_status": {}})
        yield table
    state._resource.cache_clear()


def brief_output():
    return copy.deepcopy(golden("cards")["brief_output"])


def cards_output():
    return golden("cards")["model_output"]


def generate(model, provider=None, brief=None):
    event = {"user_id": USER, "session_id": SESSION, "tab": "company", "brief": brief or golden("cards")["brief"]}
    return agent.handler(event, model=model, provider=provider)


class FakeSearch:
    def __init__(self, results):
        self.results = results
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return self.results


# Prompt, search seam
def test_prompt_matches_steering_file():
    text = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    expected = re.search(r"```text\n(.*?)\n```", text.split("### 3.7 Company Researcher", 1)[1], re.S).group(1)
    assert (ROOT / "agents/company_researcher/prompt.txt").read_text().rstrip("\n") == expected
    assert agent.CompanyResearcher(None).system_prompt.startswith(expected + "\n\n")


def test_null_provider_finds_nothing():
    assert NullSearchProvider().search("anything") == []
    assert search_web(NullSearchProvider(), "anything") == []


def test_failing_provider_counts_as_no_results():
    class Broken:
        def search(self, query):
            raise RuntimeError("down")

    assert search_web(Broken(), "q") == []


def test_agent_reads_no_provider_setting_from_the_environment():
    source = (ROOT / "agents/company_researcher/agent.py").read_text() + (ROOT / "agents/company_researcher/search.py").read_text()
    assert "os.environ" not in source and "getenv" not in source


def test_search_tool_takes_only_a_query():
    assert list(inspect.signature(NullSearchProvider.search).parameters) == ["self", "query"]
    assert list(inspect.signature(JDTools.retrieve_jd).parameters) == ["self", "query"]


# Schema
def test_golden_brief_is_valid():
    validate("company_brief", brief_output())


def test_unknown_and_sourced_facts_are_valid():
    brief = brief_output()
    brief["recent_news"] = [UNKNOWN, {"text": "Opened a lab.", "status": "sourced", "source": URL, "date": "2025-11-03"}]
    validate("company_brief", brief)


@pytest.mark.parametrize(
    "change",
    [
        lambda b: b.update(recent_news=[]),
        lambda b: b.update(extra="x"),
        lambda b: b.pop("mission"),
        lambda b: b["recent_news"].append({"text": "x", "status": "sourced", "source": "", "date": "2025-01-01"}),
        lambda b: b["recent_news"].append({"text": "x", "status": "sourced", "source": URL, "date": "03/11/2025"}),
        lambda b: b["recent_news"].append({"text": "x", "status": "sourced", "source": URL, "date": None}),
        lambda b: b["recent_news"].append({"text": "x", "status": "unknown", "source": None, "date": None}),
        lambda b: b["recent_news"].append({"text": None, "status": "sourced", "source": URL, "date": "2025-01-01"}),
        lambda b: b["recent_news"].append({"text": "x", "status": "maybe", "source": URL, "date": "2025-01-01"}),
        lambda b: b["recent_news"].append({"text": None, "status": "unknown", "source": URL, "date": None}),
    ],
)
def test_malformed_briefs_are_rejected(change):
    brief = brief_output()
    change(brief)
    with pytest.raises(SchemaError):
        validate("company_brief", brief)


# Generation
def test_null_provider_leaves_every_news_item_unknown(session):
    model = StubModel(json.dumps(brief_output()), json.dumps(cards_output()))
    out = generate(model)
    assert out["company_brief"]["recent_news"] == [UNKNOWN]
    validate("company_brief", out["company_brief"])


def test_invented_news_with_a_made_up_source_becomes_unknown(session):
    brief = brief_output()
    brief["recent_news"] = [{"text": "Raised a huge round.", "status": "sourced", "source": "https://made.up/news", "date": "2025-10-01"}]
    out = generate(StubModel(json.dumps(brief), json.dumps(cards_output())))
    assert out["company_brief"]["recent_news"] == [UNKNOWN]
    assert "huge round" not in json.dumps(out)


def test_news_cited_to_the_jd_is_not_news(session):
    brief = brief_output()
    brief["recent_news"] = [{"text": "Builds scheduling software.", "status": "sourced", "source": "jd:s1:about:1", "date": "2025-10-01"}]
    out = generate(StubModel(json.dumps(brief), json.dumps(cards_output())))
    assert out["company_brief"]["recent_news"] == [UNKNOWN]


def test_unknown_facts_lose_any_text_the_model_wrote(session):
    brief = brief_output()
    brief["recent_news"] = [{"text": "Something I made up", "status": "unknown", "source": "jd:s1:about:1", "date": "2025-01-01"}]
    out = generate(StubModel(json.dumps(brief), json.dumps(cards_output())))
    assert out["company_brief"]["recent_news"] == [UNKNOWN]


def test_jd_facts_are_stamped_with_the_day_the_brief_was_written(session):
    out = generate(StubModel(json.dumps(brief_output()), json.dumps(cards_output())))
    brief = out["company_brief"]
    assert brief["mission"]["date"] == TODAY
    assert brief["mission"]["source"] == "jd:s1:about:1"
    assert brief["products"][0]["date"] == TODAY
    assert brief["likely_themes"][0]["date"] == TODAY


def test_a_returned_search_result_keeps_its_news_item(session):
    brief = brief_output()
    news = {"text": "Opened a lab.", "status": "sourced", "source": URL, "date": "2025-11-03"}
    brief["recent_news"] = [news]
    search = FakeSearch([SearchResult("Lab", URL, "2025-11-03", "Northwind opens a lab")])
    model = StubModel(json.dumps(brief), json.dumps(cards_output()))
    out = generate(model, provider=search)
    assert out["company_brief"]["recent_news"] == [news]
    assert URL in model.calls[0][1]
    assert search.queries and all("Northwind Health" in q for q in search.queries)


def test_a_sourced_fact_with_an_unknown_source_is_retried_then_rejected(session):
    brief = brief_output()
    brief["mission"] = {"text": "Cure everything.", "status": "sourced", "source": "https://made.up", "date": "2025-01-01"}
    bad = json.dumps(brief)
    model = StubModel(bad, bad)
    out = generate(model)
    assert "rejected twice" in out["error"]
    assert len(model.calls) == 2
    assert "rejected for these reasons" in model.calls[1][1]


def test_a_bad_brief_fixed_by_the_retry_goes_on(session):
    brief = brief_output()
    brief["mission"] = {"text": "Cure everything.", "status": "sourced", "source": "https://made.up", "date": "2025-01-01"}
    model = StubModel(json.dumps(brief), json.dumps(brief_output()), json.dumps(cards_output()))
    out = generate(model)
    assert len(out["cards"]) == 8
    assert len(model.calls) == 3


def test_a_brief_that_fails_the_schema_stops_before_any_cards(session):
    brief = brief_output()
    brief["recent_news"] = []
    model = StubModel(json.dumps(brief), json.dumps(brief))
    out = generate(model)
    assert "error" in out and "cards" not in out
    assert len(model.calls) == 2


def test_brief_is_written_before_cards(session):
    model = StubModel(json.dumps(brief_output()), json.dumps(cards_output()))
    generate(model)
    assert len(model.calls) == 2
    assert model.calls[0][0] == agent.PROMPT  # the brief call carries the 3.7 prompt alone
    assert "GENERATING CARDS" in model.calls[1][0]
    assert "COMPANY_BRIEF" not in model.calls[0][1]
    assert "Help clinics schedule patients." in model.calls[1][1]


def test_cards_are_valid_company_cards(session):
    out = generate(StubModel(json.dumps(brief_output()), json.dumps(cards_output())))
    validate("cards", {"cards": out["cards"]})
    validate("company_brief", out["company_brief"])
    cards = out["cards"]
    assert 8 <= len(cards) <= 12
    assert {c["card_type"] for c in cards} == {"company"}
    assert [c["card_id"] for c in cards] == [f"co-{n:04d}" for n in range(1, len(cards) + 1)]
    for c in cards:
        assert len(c["prompt_content"].split()) < 40
        assert c["context_pointer"].startswith("jd:s1:")


def test_generation_writes_nothing(session):
    generate(StubModel(json.dumps(brief_output()), json.dumps(cards_output())))
    row = state.read_session(USER, SESSION)
    assert "flashcards" not in row and "company_brief" not in row


def test_bad_cards_are_rejected_after_one_retry(session):
    cards = cards_output()
    cards["cards"][0]["context_pointer"] = "jd:s1:requirements:99"
    bad = json.dumps(cards)
    model = StubModel(json.dumps(brief_output()), bad, bad)
    out = generate(model)
    assert "context_pointer" in out["error"]
    assert len(model.calls) == 3


def test_empty_jd_is_an_error(session, monkeypatch):
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase([]))
    assert "job description not found" in generate(StubModel())["error"]


# Entrypoint and scope
def test_handler_needs_ids_a_known_action_and_its_own_tab(session):
    assert "error" in agent.handler({"session_id": SESSION}, model=StubModel())
    assert "unknown action" in agent.handler({"user_id": USER, "session_id": SESSION, "action": "grade"}, model=StubModel())["error"]
    out = agent.handler({"user_id": USER, "session_id": SESSION, "tab": "technical", "brief": {}}, model=StubModel())
    assert "only builds the company tab" in out["error"]
    assert agent.handler({"user_id": USER, "session_id": SESSION}, model=StubModel()) == {"error": "brief is required"}
    assert agent.handler({"user_id": USER, "session_id": SESSION, "action": "evaluate"}, model=StubModel()) == {"error": "card is required"}


def test_another_users_session_is_not_found(session):
    assert agent.handler({"user_id": "user-b", "session_id": SESSION, "brief": {}}, model=StubModel()) == {"error": "session not found"}


def test_scope_comes_from_the_invocation_only(session):
    seen = []

    def retriever(user_id, version, query, **kw):
        seen.append((user_id, version, kw["session_id"], kw["source_type"]))
        return retrieval.retrieve(user_id, version, query, **kw)

    brief = {**golden("cards")["brief"], "user_id": "user-b", "session_id": "s2"}
    model = StubModel(json.dumps(brief_output()), json.dumps(cards_output()))
    agent.handler({"user_id": USER, "session_id": SESSION, "brief": brief}, model=model, retriever=retriever)
    assert seen and set(seen) == {(USER, 1, SESSION, "jd")}
    other = {c.text for c in split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))} - {
        c.text for c in split_jd(USER, SESSION, 1, read("jd_backend.txt"))
    }
    assert not any(t in model.calls[0][1] for t in other)


# Evaluation
@pytest.mark.parametrize("quality", ["strong", "weak"])
def test_answer_quality_gives_the_expected_outcome(session, quality):
    fixture = golden("answers")
    case = fixture["cases"][quality]
    model = StubModel(json.dumps(case["model_output"]))
    result = agent.handler(
        {"user_id": USER, "session_id": SESSION, "action": "evaluate", "card": fixture["card"], "transcript": case["transcript"]},
        model=model,
    )
    validate("evaluation_result", result)
    assert result["outcome"] == case["expected"]
    assert case["transcript"] in model.calls[0][1]


# Guardrail (spec 09 task 6)


def test_guardrail_checks_every_card_against_this_users_chunks(session, monkeypatch):
    stub = guardrail_stub.install(monkeypatch)
    out = generate(StubModel(json.dumps(brief_output()), json.dumps(cards_output())))
    assert len(stub.calls) == len(out["cards"])
    other = {c.text for c in split_jd("user-b", SESSION, 1, read("jd_labeled.txt"))} - {
        c.text for c in split_jd(USER, SESSION, 1, read("jd_backend.txt"))
    }
    assert not any(t in g for t in other for g in stub.grounding())


def test_guardrail_block_regenerates_the_cards_once(session, monkeypatch):
    guardrail_stub.install(monkeypatch, block=[1])
    model = StubModel(json.dumps(brief_output()), json.dumps(cards_output()), json.dumps(cards_output()))
    out = generate(model)
    assert out["cards"] and len(model.calls) == 3


def test_guardrail_block_twice_fails_the_tab_without_logging_text(session, monkeypatch, caplog):
    guardrail_stub.install(monkeypatch, block=[1, 2])
    caplog.set_level(logging.DEBUG, logger="agents")
    out = generate(StubModel(json.dumps(brief_output()), json.dumps(cards_output()), json.dumps(cards_output())))
    assert "blocked" in out["error"]
    assert guardrail_stub.GUARDRAIL_ID in caplog.text and "co-0001" in caplog.text
    assert cards_output()["cards"][0]["prompt_content"] not in caplog.text


def test_bracketed_jd_source_is_accepted():
    # Sonnet 4.6 copies the square brackets the chunk ids are shown in. That failed every brief in prod.
    cid = "jd:s1:about:0"
    fact = {"text": "Builds payment software.", "status": "sourced", "source": f"[{cid}]", "date": "2020-01-01"}
    brief = {"mission": fact, "values": [fact], "products": [], "recent_news": [], "likely_themes": []}
    out, errors = agent.enforce_sources(brief, {cid}, set(), "2026-01-01")
    assert errors == []
    assert out["mission"]["source"] == cid and out["values"][0]["source"] == cid


def test_bracketed_made_up_source_is_still_rejected():
    fact = {"text": "Has 10,000 staff.", "status": "sourced", "source": "[jd:s1:about:99]", "date": "2020-01-01"}
    brief = {"mission": fact, "values": [], "products": [], "recent_news": [], "likely_themes": []}
    _, errors = agent.enforce_sources(brief, {"jd:s1:about:0"}, set(), "2026-01-01")
    assert errors and "jd:s1:about:99" in errors[0]
