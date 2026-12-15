"""Two users against every public data function. B always asks for A's session, and A's data must not change or leak."""
import ast
import inspect
import json
from pathlib import Path

import pytest

from agents.shared import jd_tools, postchecks, retrieval, state
from fixtures.builders import read
from ingestion import split, store as ingestion_store
from voice import store as voice_store

from .conftest import A, B, SA, SB, card, snapshot

ROOT = Path(__file__).resolve().parents[2]
GAP = {
    "matched_skills": [], "critical_gaps": [], "verification_points": [], "competencies": [],
    "company": "Acme", "fit_score": 60, "fit_rationale": "ok",
}
CARDS = [card("new-1", tab="technical")]
EVAL = {
    "card_id": "tech-0001", "criteria_met": ["a"], "criteria_missed": ["b"], "outcome": "cleared", "score": 80,
    "feedback": "Fine.", "feedback_deferred": False, "follow_up_card": None, "topics_covered": ["x"],
}
ATTEMPT = {"card_id": "tech-0001", "status": "awaiting_upload", "content_type": "audio/webm", "media_format": "webm", "audio_key": "k"}

# Functions that take no user and touch no data, each with the reason it is exempt from the user_id rule.
PURE = {
    "now", "find_card", "has_follow_up", "table", "grading_table", "use_tenant",
}

# name -> call as (user, session). The caller is B and the session is A's.
SESSION_CALLS = {
    "state.read_session": lambda u, s: state.read_session(u, s),
    "state.read_topic_coverage": lambda u, s: state.read_topic_coverage(u, s),
    "state.read_backup_cards": lambda u, s: state.read_backup_cards(u, s, "technical"),
    "state.write_gap_analysis": lambda u, s: state.write_gap_analysis(u, s, GAP),
    "state.set_tab_status": lambda u, s: state.set_tab_status(u, s, "technical", "ready"),
    "state.begin_tab": lambda u, s: state.begin_tab(u, s, "technical"),
    "state.begin_rebuild": lambda u, s: state.begin_rebuild(u, s, "technical"),
    "state.fail_tab": lambda u, s: state.fail_tab(u, s, "technical"),
    "state.write_tab": lambda u, s: state.write_tab(u, s, "technical", CARDS),
    "state.replace_open_cards": lambda u, s: state.replace_open_cards(u, s, [(0, card("new-1", tab="technical"))]),
    "state.set_progress": lambda u, s: state.set_progress(u, s, "technical", 45, "Writing your questions"),
    "state.set_mode": lambda u, s: state.set_mode(u, s, "grill"),
    "state.update_session": lambda u, s: state.update_session(u, s, title="Mine now"),
    "state.mark_deleting": lambda u, s: state.mark_deleting(u, s),
    "state.read_session_any": lambda u, s: state.read_session_any(u, s),
    "state.write_focus_topics": lambda u, s: state.write_focus_topics(u, s, {"technical": [], "behavioral": [], "experience": []}),
    "state.set_focus": lambda u, s: state.set_focus(u, s, state.DEFAULT_FOCUS),
    "state.store_focus_token": lambda u, s: state.store_focus_token(u, s, "forged-token"),
    "state.read_focus_token": lambda u, s: state.read_focus_token(u, s),
    "state.clear_focus_token": lambda u, s: state.clear_focus_token(u, s),
    "state.mark_awaiting_focus": lambda u, s: state.mark_awaiting_focus(u, s, ["technical"]),
    "state.release_focus": lambda u, s: [t for t, go in state.release_focus(u, s, {"technical": True}).items() if go],
    "state.expire_focus": lambda u, s: state.expire_focus(u, s),
    "ingestion.get_session": lambda u, s: ingestion_store.get_session(u, s),
    "ingestion.refresh_index_version": lambda u, s: ingestion_store.refresh_index_version(u, s),
    "ingestion.set_session_status": lambda u, s: ingestion_store.set_session_status(u, s, "ready"),
    "ingestion.set_index_version_if_unset": lambda u, s: ingestion_store.set_index_version_if_unset(u, s, 7),
    "voice.create_attempt": lambda u, s: voice_store.create_attempt(u, s, "att1", ATTEMPT),
    "voice.get_attempt": lambda u, s: voice_store.get_attempt(u, s, "att1"),
    "voice.claim_attempt": lambda u, s: voice_store.claim_attempt(u, s, "att1"),
    "voice.update_attempt": lambda u, s: voice_store.update_attempt(u, s, "att1", {"status": "processing"}),
    "voice.mark_card_in_progress": lambda u, s: voice_store.mark_card_in_progress(u, s, "tech-0001"),
    "voice.mark_hint_used": lambda u, s: voice_store.mark_hint_used(u, s, "tech-0001"),
    "voice.apply_result": lambda u, s: voice_store.apply_result(u, s, "att1", EVAL, "technical"),
    "voice.mark_tab_submitted": lambda u, s: voice_store.mark_tab_submitted(u, s, "technical"),
}
# name -> call as (user). These read or write only the profile or the user's own list.
USER_CALLS = {
    "state.read_recent_grades": lambda u: state.read_recent_grades(u),
    "ingestion.get_profile": lambda u: ingestion_store.get_profile(u),
    "ingestion.bump_resume_version": lambda u: ingestion_store.bump_resume_version(u, "google"),
    "ingestion.set_resume_key": lambda u: ingestion_store.set_resume_key(u, f"{u}/resume/v9/cv.txt"),
    "ingestion.set_resume_status": lambda u: ingestion_store.set_resume_status(u, 2, "failed", "bad"),
    "ingestion.mark_resume_ready": lambda u: ingestion_store.mark_resume_ready(u, 3),
    "ingestion.list_sessions": lambda u: ingestion_store.list_sessions(u),
    "ingestion.set_pending_index_version": lambda u: ingestion_store.set_pending_index_version(u, 5),
    "ingestion.sessions_waiting_for_provisioning": lambda u: ingestion_store.sessions_waiting_for_provisioning(u),
}
# Written by put_session, which creates a row for the given user.
OTHER = {"ingestion.put_session"}
COVERED = set(SESSION_CALLS) | set(USER_CALLS) | OTHER


def _public(path, label):
    tree = ast.parse((ROOT / path).read_text())
    return {f"{label}.{n.name}" for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_") and n.name not in PURE}


def test_every_public_data_function_is_in_the_matrix():
    found = (
        _public("agents/shared/state.py", "state")
        | _public("services/ingestion/store.py", "ingestion")
        | _public("services/voice/store.py", "voice")
    )
    assert found == COVERED


@pytest.mark.parametrize("name", sorted(SESSION_CALLS))
def test_other_users_session_is_empty_and_untouched(world, name):
    before_a = snapshot(world, A)
    try:
        out = SESSION_CALLS[name](B, SA)
    except Exception:
        out = None  # a refused write is fine
    assert not out, f"{name} returned {out!r} for a session B does not own"
    assert snapshot(world, A) == before_a
    assert "alpha" not in json.dumps(out, default=str)


@pytest.mark.parametrize("name", sorted(SESSION_CALLS))
def test_forged_session_id_for_own_user_finds_nothing(world, name):
    """A session id nobody owns behaves like another user's: no rows made or read."""
    before_a, before_b = snapshot(world, A), snapshot(world, B)
    try:
        out = SESSION_CALLS[name](A, "no-such-session")
    except Exception:
        out = None
    assert not out
    assert snapshot(world, A) == before_a and snapshot(world, B) == before_b


@pytest.mark.parametrize("name", sorted(USER_CALLS))
def test_user_scoped_calls_touch_only_that_user(world, name):
    before_a = snapshot(world, A)
    out = USER_CALLS[name](B)
    assert snapshot(world, A) == before_a
    assert "alpha" not in json.dumps(out, default=str)


def test_user_scoped_reads_return_only_own_rows(world):
    assert [g["session_id"] for g in state.read_recent_grades(A)] == [SA]
    assert [s["session_id"] for s in ingestion_store.list_sessions(B)] == [SB]
    assert ingestion_store.get_profile(A)["note"] == "private alpha"


def test_put_session_writes_under_the_given_user_only(world):
    ingestion_store.put_session(B, "new", {"job_title": "x", "last_active_at": "2026-02-01T00:00:00Z"})
    assert ingestion_store.get_session(B, "new")
    assert not ingestion_store.get_session(A, "new")


def test_same_session_id_for_two_users_stays_separate(world):
    ingestion_store.put_session(A, "same", {"job_title": "a-job", "last_active_at": "2026-02-01T00:00:00Z"})
    ingestion_store.put_session(B, "same", {"job_title": "b-job", "last_active_at": "2026-02-01T00:00:00Z"})
    state.set_mode(A, "same", "grill")
    assert state.read_session(A, "same")["mode"] == "grill"
    assert state.read_session(B, "same").get("mode") != "grill"


@pytest.mark.parametrize("name", sorted(SESSION_CALLS))
@pytest.mark.parametrize("user, session", [("", SA), (SA, ""), (None, SA), (A, None), ("  ", SA)])
def test_blank_ids_are_refused(world, name, user, session):
    before = snapshot(world, A)
    with pytest.raises((ValueError, TypeError)):
        SESSION_CALLS[name](user, session)
    assert snapshot(world, A) == before


# Retrieval

def _matches(flt, meta):
    if "andAll" in flt:
        return all(_matches(f, meta) for f in flt["andAll"])
    eq = flt["equals"]
    return meta.get(eq["key"]) == eq["value"]


class FilterKb:
    """Stands in for Retrieve. It returns every chunk that passes the filter it was given, and all of them with no filter."""

    def __init__(self, chunks, ignore_filter=False):
        self.chunks, self.calls, self.ignore = chunks, [], ignore_filter

    def retrieve(self, knowledgeBaseId, retrievalQuery, retrievalConfiguration):
        cfg = retrievalConfiguration["vectorSearchConfiguration"]
        self.calls.append(cfg)
        hits = [
            {"content": {"text": c.text}, "score": 1, "metadata": c.metadata}
            for c in self.chunks
            if self.ignore or "filter" in cfg and _matches(cfg["filter"], c.metadata)
        ]
        return {"retrievalResults": hits[: cfg["numberOfResults"]]}


def _chunks():
    resume_a = read("resume_basic.txt").replace("Engineer", "AlphaOnlyTitle")
    resume_b = read("resume_basic.txt").replace("Engineer", "BravoOnlyTitle")
    jd = read("jd_backend.txt")
    return (
        split.split_resume(A, 1, resume_a) + split.split_resume(B, 1, resume_b)
        + split.split_jd(A, "sess-a", 1, jd.replace("Backend", "AlphaBackend"))
        + split.split_jd(B, "sess-b", 1, jd.replace("Backend", "BravoBackend"))
    )


@pytest.fixture
def kb(monkeypatch):
    stub = FilterKb(_chunks())
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB123")
    return stub


def _texts(chunks):
    return " ".join(c["text"] for c in chunks)


def test_retrieve_returns_only_the_callers_chunks(kb):
    out = retrieval.retrieve(A, 1, "python engineer", top_k=50)
    assert out and all(c["metadata"]["user_id"] == A for c in out)
    assert "Bravo" not in _texts(out)


def test_forged_session_id_returns_nothing(kb):
    assert retrieval.retrieve(A, 1, "python", session_id="sess-b", source_type="jd") == []
    assert retrieval.retrieve(B, 1, "python", session_id="sess-a", source_type="jd") == []


def test_wrong_version_returns_nothing(kb):
    assert retrieval.retrieve(A, 2, "python") == []


def test_every_query_sends_user_and_version_in_the_filter(kb):
    retrieval.retrieve(A, 1, "python")
    retrieval.retrieve(B, 1, "python", session_id="sess-b", source_type="jd")
    for cfg in kb.calls:
        keys = {c["equals"]["key"] for c in cfg["filter"]["andAll"]}
        assert {"user_id", "version"} <= keys


def test_a_filter_that_was_ignored_upstream_is_still_cut(monkeypatch):
    """The second check in retrieve() drops chunks of another user even when the service returns them."""
    stub = FilterKb(_chunks(), ignore_filter=True)
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB123")
    out = retrieval.retrieve(A, 1, "python", top_k=50)
    assert out and all(c["metadata"]["user_id"] == A for c in out)
    assert "Bravo" not in _texts(out)


@pytest.mark.parametrize("user", [None, "", "  "])
def test_retrieval_needs_a_user(kb, user):
    with pytest.raises(ValueError):
        retrieval.retrieve(user, 1, "python")
    with pytest.raises(ValueError):
        retrieval.build_filter(user, 1)
    assert kb.calls == []


def test_jd_tool_takes_only_a_query_and_stays_in_its_session(kb):
    tools = jd_tools.JDTools(jd_tools.Context(A, "sess-a"))
    assert list(inspect.signature(tools.retrieve_jd).parameters) == ["query"]
    got = tools.retrieve_jd("python")
    assert got and all(c["metadata"]["user_id"] == A and c["metadata"]["session_id"] == "sess-a" for c in got)
    assert "Bravo" not in " ".join(tools.retrieved.values())


def test_another_users_chunk_id_as_context_pointer_is_rejected_and_leaks_no_text(kb):
    """Chunk ids are plain strings. One that belongs to B's session is not in A's retrieved set."""
    b_chunk = next(c for c in _chunks() if c.metadata["user_id"] == B and c.metadata["source_type"] == "jd")
    tools = jd_tools.JDTools(jd_tools.Context(A, "sess-a"))
    tools.retrieve_jd("python")
    assert b_chunk.chunk_id not in tools.retrieved
    assert b_chunk.text not in tools.retrieved.values()
    forged = {**card("t-1"), "context_pointer": b_chunk.chunk_id}
    errors = postchecks.check_card(forged, card_type="technical", chunk_ids=set(tools.retrieved))
    assert any("context_pointer" in e and "not a chunk id you retrieved" in e for e in errors)
    assert all(b_chunk.text not in e for e in errors)
    # Asking for B's session through A's scope finds nothing to resolve the pointer against.
    other = jd_tools.JDTools(jd_tools.Context(A, "sess-b"))
    assert other.retrieve_jd("python") == [] and other.retrieved == {}
