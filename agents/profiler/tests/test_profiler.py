"""Tasks 3, 4, 5 and 7: tools scope, prompt text, retry path and golden fixtures."""
import copy
import inspect
import json
import re
from pathlib import Path

import pytest

from agents.profiler import agent
from agents.profiler.agent import run_profiler
from agents.profiler.local import GOLDEN, SESSION_ID, USER_ID, StubKnowledgeBase, StubModel, chunks_for, load_case
from agents.profiler.tools import Context, ProfilerTools
from agents.shared import retrieval
from agents.shared.validate import validate
from ingestion.split import split_jd, split_resume
from fixtures.builders import read

ROOT = Path(__file__).resolve().parents[3]
CASES = sorted(p.stem for p in GOLDEN.glob("*.json"))
CTX = Context(USER_ID, SESSION_ID, 1)


@pytest.fixture
def kb(monkeypatch):
    """Knowledge base holding user-a's data plus another user's and a stale version."""
    case = load_case("backend")
    chunks = (
        chunks_for(case)
        + split_resume("other-user", 1, read("resume_no_headings.txt"))
        + split_jd("other-user", SESSION_ID, 1, read("jd_no_company.txt"))
        + split_resume(USER_ID, 2, read("resume_no_headings.txt"))
    )
    stub = StubKnowledgeBase(chunks)
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    return stub


@pytest.fixture
def written():
    return []


def run(model, written, ctx=CTX):
    return run_profiler(ctx, model, write=lambda *a: written.append(a))


def test_prompt_matches_steering_file():
    steering = (ROOT / ".kiro/steering/agent-prompts.md").read_text()
    section = steering.split("### 3.1 Profiler", 1)[1]
    steering_prompt = re.search(r"```text\n(.*?)\n```", section, re.S).group(1)
    assert (ROOT / "agents/profiler/prompt.txt").read_text().rstrip("\n") == steering_prompt
    assert agent.PROMPT.rstrip("\n") == steering_prompt


def test_tool_signatures_take_only_a_query():
    for name in ("retrieve_resume", "retrieve_jd"):
        params = list(inspect.signature(getattr(ProfilerTools, name)).parameters)
        assert params == ["self", "query"]


def test_tools_use_context_scope(kb):
    tools = ProfilerTools(Context(USER_ID, SESSION_ID, 1))
    resume = tools.retrieve_resume("python")
    jd = tools.retrieve_jd("python")
    assert resume and jd
    assert all(c["metadata"]["user_id"] == USER_ID and c["metadata"]["version"] == 1 for c in resume + jd)
    assert all(c["metadata"]["source_type"] == "resume" for c in resume)
    assert all(c["metadata"]["session_id"] == SESSION_ID for c in jd)
    assert set(tools.retrieved) == {c["chunk_id"] for c in resume + jd}


def test_tools_cannot_see_other_users_or_versions(kb):
    other = ProfilerTools(Context("someone-else", "other-session", 1))
    assert other.retrieve_resume("python") == []
    assert other.retrieve_jd("python") == []
    v2 = ProfilerTools(Context(USER_ID, SESSION_ID, 2))
    assert all(c["chunk_id"].startswith("resume:v2") for c in v2.retrieve_resume("sam"))


@pytest.mark.parametrize("name", CASES)
def test_golden_case(kb, monkeypatch, written, name):
    case = load_case(name)
    stub = StubKnowledgeBase(chunks_for(case))
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    model = StubModel(json.dumps(case["model_output"]))
    result = run(model, written)

    assert result == case["model_output"]
    assert written == [(USER_ID, SESSION_ID, result)]
    assert len(model.calls) == 1
    chunks = chunks_for(case)
    ids = {c.chunk_id for c in chunks}
    validate("gap_analysis", result, allowed_sources=ids)
    # Every source is a chunk id, and no skill is absent from the resume and JD text.
    text = " ".join(c.text for c in chunks).lower()
    for item in result["matched_skills"] + result["critical_gaps"]:
        assert item["skill"].lower() in text, item["skill"]
    for item in result["matched_skills"] + result["critical_gaps"] + result["verification_points"] + result["competencies"]:
        assert item["source"] in ids
    # The model is sent chunk ids and text, and only this user's data.
    _, user_message = model.calls[0]
    assert all(f"[{cid}]" in user_message for cid in ids)


def test_prompt_is_sent_as_system_prompt(kb, written):
    model = StubModel(json.dumps(load_case("backend")["model_output"]))
    run(model, written)
    assert model.calls[0][0] == agent.PROMPT


def test_other_users_chunks_never_reach_the_model(kb, written):
    model = StubModel(json.dumps(load_case("backend")["model_output"]))
    run(model, written)
    assert "Sam Lee" not in model.calls[0][1]
    assert "Kubernetes" not in model.calls[0][1]


def test_retry_once_with_validation_error(kb, written):
    good = load_case("backend")["model_output"]
    broken = {**good, "fit_score": 500}
    model = StubModel(json.dumps(broken), json.dumps(good))
    result = run(model, written)
    assert result == good
    assert len(model.calls) == 2
    retry = model.calls[1][1]
    assert "fit_score" in retry and json.dumps(broken) in retry
    assert len(written) == 1


def test_retry_after_invalid_json(kb, written):
    good = load_case("backend")["model_output"]
    model = StubModel("Sure! Here you go: {", json.dumps(good))
    assert run(model, written) == good
    assert "not valid JSON" in model.calls[1][1]


def test_second_failure_returns_error_and_writes_nothing(kb, written):
    good = load_case("backend")["model_output"]
    model = StubModel(json.dumps({**good, "fit_score": 500}), "not json")
    result = run(model, written)
    assert list(result) == ["error"] and "validation" in result["error"]
    assert len(model.calls) == 2
    assert written == []


def test_unknown_source_is_retried_then_rejected(kb, written):
    good = copy.deepcopy(load_case("backend")["model_output"])
    good["matched_skills"][0]["source"] = "resume:v1:invented:9"
    model = StubModel(json.dumps(good), json.dumps(good))
    result = run(model, written)
    assert "error" in result and "not a retrieved chunk id" in result["error"]
    assert written == []


def test_unknown_source_fixed_on_retry(kb, written):
    good = load_case("backend")["model_output"]
    bad = copy.deepcopy(good)
    bad["critical_gaps"][0]["source"] = "jd:s:requirements:99"
    model = StubModel(json.dumps(bad), json.dumps(good))
    assert run(model, written) == good
    assert "not a retrieved chunk id" in model.calls[1][1]


def test_model_error_branch_is_returned_not_written(kb, written):
    model = StubModel(json.dumps({"error": "resume is unreadable"}))
    assert run(model, written) == {"error": "resume is unreadable"}
    assert written == []


def test_model_exception_returns_error(kb, written):
    class Boom:
        def complete(self, system, user):
            raise RuntimeError("throttled")

    assert run(Boom(), written) == {"error": "model call failed: RuntimeError"}
    assert written == []


def test_missing_resume_skips_the_model(kb, written):
    model = StubModel()
    result = run(model, written, Context(USER_ID, SESSION_ID, 3))
    assert "resume" in result["error"]
    assert model.calls == [] and written == []


def test_missing_jd_skips_the_model(kb, written):
    model = StubModel()
    result = run(model, written, Context(USER_ID, "no-such-session", 1))
    assert "job description" in result["error"]
    assert model.calls == [] and written == []


def test_retrieval_failure_returns_error(written):
    def broken(*a, **k):
        raise RuntimeError("kb down")

    model = StubModel()
    result = run_profiler(CTX, model, retriever=broken, write=lambda *a: written.append(a))
    assert result == {"error": "could not read resume or JD: RuntimeError"}
    assert model.calls == []


@pytest.mark.parametrize("event", [{}, {"user_id": "u"}, {"user_id": "u", "session_id": "s"}, None])
def test_handler_requires_all_three_fields(event):
    assert "required" in agent.handler(event, model=StubModel())["error"]


def test_handler_runs_with_stub(kb, monkeypatch):
    good = load_case("backend")["model_output"]
    monkeypatch.setattr(agent.state, "write_gap_analysis", lambda *a: None)
    event = {"user_id": USER_ID, "session_id": SESSION_ID, "index_version": 1}
    assert agent.handler(event, model=StubModel(json.dumps(good))) == good
