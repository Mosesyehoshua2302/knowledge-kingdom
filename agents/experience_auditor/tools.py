"""Experience Auditor retrieval tool.

The scope (user_id, resume index version) is fixed when the tools are built.
The tool takes only a query, so the model cannot read another user's chunks.
"""
from dataclasses import dataclass

from agents.shared import retrieval

TOP_K = 8


@dataclass(frozen=True)
class Context:
    user_id: str
    session_id: str
    index_version: int


class ExperienceTools:
    def __init__(self, ctx: Context, retriever=None):
        self._ctx = ctx
        self._retrieve = retriever or retrieval.retrieve
        self.retrieved: dict[str, str] = {}  # chunk_id -> text, the only valid context_pointers

    def retrieve_resume(self, query: str) -> list[dict]:
        c = self._ctx
        chunks = self._retrieve(c.user_id, c.index_version, query, source_type="resume", top_k=TOP_K)
        kept = [x for x in chunks if x.get("chunk_id")]
        for x in kept:
            self.retrieved[x["chunk_id"]] = x["text"]
        return kept

    def fetch_resume_chunk(self, chunk_id: str) -> list[dict]:
        """Read one resume chunk by id (a focus topic's source). A miss or an error is ignored."""
        c = self._ctx
        try:
            chunks = self._retrieve(c.user_id, c.index_version, chunk_id, source_type="resume", top_k=1, chunk_id=chunk_id)
        except Exception:
            return []
        kept = [x for x in chunks if x.get("chunk_id") == chunk_id]
        for x in kept:
            self.retrieved[x["chunk_id"]] = x["text"]
        return kept
