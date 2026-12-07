"""Run the Profiler locally against fixtures. No AWS calls, no live model.

    PYTHONPATH=.:services:tests services/.venv/bin/python -m agents.profiler.local backend

Cases live in agents/profiler/tests/golden/. Each one pairs a resume and JD
from tests/fixtures with a canned model answer.
"""
import json
import sys
from pathlib import Path

from agents.shared import retrieval

from .agent import run_profiler
from .tools import Context

GOLDEN = Path(__file__).parent / "tests" / "golden"
USER_ID = "local-user"
SESSION_ID = "s"  # golden outputs cite JD chunk ids built from this session id


def _matches(flt: dict, meta: dict) -> bool:
    if "andAll" in flt:
        return all(_matches(f, meta) for f in flt["andAll"])
    eq = flt["equals"]
    return meta.get(eq["key"]) == eq["value"]


class StubKnowledgeBase:
    """Stands in for bedrock-agent-runtime. Applies the metadata filter like the service."""

    def __init__(self, chunks):
        self.chunks = chunks

    def retrieve(self, knowledgeBaseId, retrievalQuery, retrievalConfiguration):
        cfg = retrievalConfiguration["vectorSearchConfiguration"]
        hits = [
            {"content": {"text": c.text}, "score": 1.0, "metadata": c.metadata}
            for c in self.chunks
            if _matches(cfg["filter"], c.metadata)
        ]
        return {"retrievalResults": hits[: cfg["numberOfResults"]]}


class StubModel:
    """Returns queued answers in order and records what it was sent."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.answers.pop(0)


def load_case(name: str) -> dict:
    """Return the case definition: resume file, JD file and the canned model output."""
    return json.loads((GOLDEN / f"{name}.json").read_text())


def chunks_for(case: dict, user_id: str = USER_ID, session_id: str = SESSION_ID, version: int = 1):
    from fixtures.builders import read
    from ingestion.split import split_jd, split_resume

    return (
        split_resume(user_id, version, read(case["resume"]))
        + split_jd(user_id, session_id, 1, read(case["jd"]))
    )


def main(name: str) -> None:
    import os

    case = load_case(name)
    os.environ.setdefault("KNOWLEDGE_BASE_ID", "LOCAL")
    retrieval._client.cache_clear()
    retrieval._client = lambda: StubKnowledgeBase(chunks_for(case))
    model = StubModel(json.dumps(case["model_output"]))
    result = run_profiler(Context(USER_ID, SESSION_ID, 1), model, write=lambda *a: None)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "backend")
