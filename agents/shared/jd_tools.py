"""Job description retrieval tool, shared by the specialists that read the JD.
The scope (user_id, session_id) is fixed when the tools are built. The tool
takes only a query, so the model cannot read another user's or session's chunks.
"""
from dataclasses import dataclass
from agents.shared import retrieval
JD_VERSION = 1  # a session has one JD, indexed as version 1
TOP_K = 8
@dataclass(frozen=True)
class Context:
    user_id: str
    session_id: str
class JDTools:
    def __init__(self, ctx: Context, retriever=None):
        self._ctx = ctx
        self._retrieve = retriever or retrieval.retrieve
        self.retrieved: dict[str, str] = {}  # chunk_id -> text, the only valid context_pointers
    def retrieve_jd(self, query: str) -> list[dict]:
        c = self._ctx
        chunks = self._retrieve(c.user_id, JD_VERSION, query, session_id=c.session_id, source_type="jd", top_k=TOP_K)
        kept = [x for x in chunks if x.get("chunk_id")]
        for x in kept:
            self.retrieved[x["chunk_id"]] = x["text"]
        return kept

    def fetch_jd_chunk(self, chunk_id: str) -> list[dict]:
        """Read one JD chunk by id (a focus topic's source). A miss or an error is ignored: the label query still ran."""
        c = self._ctx
        try:
            chunks = self._retrieve(
                c.user_id, JD_VERSION, chunk_id, session_id=c.session_id, source_type="jd", top_k=1, chunk_id=chunk_id
            )
        except Exception:
            return []
        kept = [x for x in chunks if x.get("chunk_id") == chunk_id]
        for x in kept:
            self.retrieved[x["chunk_id"]] = x["text"]
        return kept
