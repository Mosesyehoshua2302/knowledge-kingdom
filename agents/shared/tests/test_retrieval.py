"""Task 8: the retrieval helper always scopes to user_id and version (Req 7)."""
import pytest

from agents.shared import retrieval
from fixtures.builders import read
from ingestion.split import split_jd, split_resume


def _matches(flt, meta):
    if "andAll" in flt:
        return all(_matches(f, meta) for f in flt["andAll"])
    eq = flt["equals"]
    return meta.get(eq["key"]) == eq["value"]


class StubKnowledgeBase:
    """Local stand-in for bedrock-agent-runtime Retrieve. Applies the filter like the real service."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.calls = []

    def retrieve(self, knowledgeBaseId, retrievalQuery, retrievalConfiguration):
        self.calls.append(retrievalConfiguration)
        cfg = retrievalConfiguration["vectorSearchConfiguration"]
        words = set(retrievalQuery["text"].lower().split())
        hits = []
        for c in self.chunks:
            if "filter" in cfg and not _matches(cfg["filter"], c.metadata):
                continue
            score = len(words & set(c.text.lower().split()))
            hits.append({"content": {"text": c.text}, "score": score, "metadata": c.metadata})
        hits.sort(key=lambda h: -h["score"])
        return {"retrievalResults": hits[: cfg["numberOfResults"]]}


@pytest.fixture
def kb(monkeypatch):
    resume = read("resume_basic.txt")
    jd = read("jd_backend.txt")
    chunks = (
        split_resume("user-a", 1, resume)
        + split_resume("user-a", 2, resume)
        + split_resume("user-b", 1, resume)
        + split_jd("user-a", "sess-a", 1, jd)
        + split_jd("user-b", "sess-b", 1, jd)
    )
    stub = StubKnowledgeBase(chunks)
    monkeypatch.setattr(retrieval, "_client", lambda: stub)
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB123")
    return stub


@pytest.mark.parametrize("user_id", [None, "", "   ", 5])
def test_rejects_missing_user_id(kb, user_id):
    with pytest.raises(ValueError, match="user_id"):
        retrieval.retrieve(user_id, 1, "ledger")
    assert kb.calls == []


@pytest.mark.parametrize("version", [None, 0, -1, "1", True, 1.0])
def test_rejects_missing_version(kb, version):
    with pytest.raises(ValueError, match="version"):
        retrieval.retrieve("user-a", version, "ledger")
    assert kb.calls == []


def test_rejects_bad_arguments(kb):
    with pytest.raises(ValueError):
        retrieval.retrieve("user-a", 1, "")
    with pytest.raises(ValueError):
        retrieval.retrieve("user-a", 1, "q", source_type="audio")
    with pytest.raises(ValueError, match="session_id"):
        retrieval.retrieve("user-a", 1, "q", source_type="jd")
    with pytest.raises(ValueError):
        retrieval.retrieve("user-a", 1, "q", top_k=0)
    assert kb.calls == []


def test_filter_is_built_by_the_helper(kb):
    retrieval.retrieve("user-a", 2, "ledger", source_type="resume", top_k=3)
    cfg = kb.calls[0]["vectorSearchConfiguration"]
    assert cfg["numberOfResults"] == 3
    assert cfg["filter"] == {
        "andAll": [
            {"equals": {"key": "user_id", "value": "user-a"}},
            {"equals": {"key": "version", "value": 2}},
            {"equals": {"key": "source_type", "value": "resume"}},
        ]
    }


def test_user_a_never_sees_user_b(kb):
    for version in (1, 2):
        for kwargs in ({}, {"source_type": "resume"}):
            results = retrieval.retrieve("user-a", version, "ledger API engineer python", top_k=50, **kwargs)
            assert results
            assert all(r["metadata"]["user_id"] == "user-a" for r in results)
            assert all(r["metadata"]["version"] == version for r in results)
    jd = retrieval.retrieve("user-a", 1, "python dynamodb", session_id="sess-a", source_type="jd", top_k=50)
    assert jd and all(r["metadata"]["session_id"] == "sess-a" for r in jd)
    # Asking for user B's session as user A finds nothing.
    assert retrieval.retrieve("user-a", 1, "python", session_id="sess-b", source_type="jd") == []


def test_result_shape_and_second_check(kb, monkeypatch):
    results = retrieval.retrieve("user-a", 1, "ledger", top_k=1)
    assert set(results[0]) == {"chunk_id", "text", "score", "metadata"}
    assert results[0]["chunk_id"].startswith("resume:v1:")

    # If the service ever ignored the filter, foreign chunks are still dropped.
    class Leaky(StubKnowledgeBase):
        def retrieve(self, knowledgeBaseId, retrievalQuery, retrievalConfiguration):
            retrievalConfiguration = {"vectorSearchConfiguration": {"numberOfResults": 100}}
            return super().retrieve(knowledgeBaseId, retrievalQuery, retrievalConfiguration)

    monkeypatch.setattr(retrieval, "_client", lambda: Leaky(kb.chunks))
    results = retrieval.retrieve("user-a", 1, "ledger", top_k=50)
    assert results and all(r["metadata"]["user_id"] == "user-a" for r in results)
