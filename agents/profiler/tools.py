"""Profiler retrieval tools.

The scope (user_id, session_id, index version) is fixed when the tools are
built, from the Router's invocation. The tool methods take only a query, so
the model cannot widen what it can read.
"""
from dataclasses import dataclass

from agents.shared import retrieval

JD_VERSION = 1  # a session has one JD, indexed as version 1
TOP_K = 20


@dataclass(frozen=True)
class Context:
    user_id: str
    session_id: str
    index_version: int


class ProfilerTools:
    def __init__(self, ctx: Context, retriever=None):
        self._ctx = ctx
        self._retrieve = retriever or retrieval.retrieve
        self.retrieved: dict[str, str] = {}  # chunk_id -> text, for the source check

    def _keep(self, chunks: list[dict]) -> list[dict]:
        kept = [c for c in chunks if c.get("chunk_id")]
        for c in kept:
            self.retrieved[c["chunk_id"]] = c["text"]
        return kept

    def retrieve_resume(self, query: str) -> list[dict]:
        c = self._ctx
        return self._keep(self._retrieve(c.user_id, c.index_version, query, source_type="resume", top_k=TOP_K))

    def retrieve_jd(self, query: str) -> list[dict]:
        c = self._ctx
        return self._keep(
            self._retrieve(c.user_id, JD_VERSION, query, session_id=c.session_id, source_type="jd", top_k=TOP_K)
        )
