"""Experience Auditor: probes the candidate's own resume claims.

A fixed sequence, not a tool loop: retrieve resume chunks (one query per
verification point plus two general ones), then one model call. No Strands
SDK, same as the Profiler and Router. The model sits behind
`complete(system, user) -> str`.

`handler(event)` has two actions. `generate` (the default, what ProvisionSession
sends) returns `{"cards": [...]}` and writes nothing; WriteTab stores the cards.
`evaluate` takes a card and a transcript and returns an Evaluation Result; the
voice loop (spec 06) stores it. user_id and session_id come from the invocation,
and the index version and mode are read from the session row, not from the caller.
"""
import json
from pathlib import Path

from agents.shared import state
from agents.shared.model import BedrockModel
from agents.shared.specialist import Specialist, SpecialistError, batch_spec, card_count, focus_labels, focus_sources, trim_chunks

from .tools import Context, ExperienceTools

PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
GENERAL_QUERIES = ("work experience and achievements", "projects")
MAX_CHUNKS = 40
MODEL_ENV = "EXPERIENCE_MODEL_ID"


class ExperienceAuditor(Specialist):
    card_type = "experience"
    id_prefix = "exp"
    own_prompt = PROMPT


def _gather(tools: ExperienceTools, brief: dict) -> dict[str, str]:
    """The user's focus topics first (label queries, then their source chunks), then the claims and general queries.
    The source chunks are kept through the MAX_CHUNKS cut."""
    for label in focus_labels(brief):
        tools.retrieve_resume(label)
    sources = focus_sources(brief)
    for chunk_id in sources:
        tools.fetch_resume_chunk(chunk_id)
    for point in brief.get("verification_points") or []:
        claim = point.get("claim") if isinstance(point, dict) else None
        if isinstance(claim, str) and claim.strip():
            tools.retrieve_resume(claim)
    for query in GENERAL_QUERIES:
        tools.retrieve_resume(query)
    # Verification points are cited first by the model; the rest fill in by chunk order.
    return trim_chunks(tools.retrieved, sources, MAX_CHUNKS)


def run_generate(ctx: Context, brief: dict, model, retriever=None, batch=None) -> dict:
    tools = ExperienceTools(ctx, retriever)
    try:
        chunks = _gather(tools, brief)
    except Exception as exc:
        return {"error": f"could not read the resume: {type(exc).__name__}"}
    if not chunks:
        return {"error": "resume not found or empty for this index version"}
    try:
        return {"cards": ExperienceAuditor(model).generate_with_backups(brief, chunks, batch)[0]}
    except SpecialistError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}


def run_evaluate(ctx: Context, card: dict, transcript: str, mode: str, model, retriever=None) -> dict:
    tools = ExperienceTools(ctx, retriever)
    try:
        tools.retrieve_resume(str(card.get("prompt_content") or "work experience"))
    except Exception as exc:
        return {"error": f"could not read the resume: {type(exc).__name__}"}
    try:
        return ExperienceAuditor(model).evaluate(card, transcript, mode, dict(tools.retrieved))
    except (SpecialistError, ValueError) as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}


def handler(event: dict, model=None, retriever=None) -> dict:
    try:
        user_id, session_id = event["user_id"], event["session_id"]
        if not all(isinstance(v, str) and v.strip() for v in (user_id, session_id)):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    action = event.get("action", "generate")
    if action not in ("generate", "evaluate"):
        return {"error": f"unknown action: {action!r}"}
    if action == "generate" and event.get("tab", "experience") != "experience":
        return {"error": "this agent only builds the experience tab"}
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        return {"error": "session not found"}
    try:
        ctx = Context(user_id, session_id, int(session["index_version"]))
    except (KeyError, TypeError, ValueError):
        return {"error": "session has no resume index version"}
    model = model or BedrockModel(MODEL_ENV)
    if action == "generate":
        brief = event.get("brief")
        if not isinstance(brief, dict):
            return {"error": "brief is required"}
        try:
            card_count(brief)
            batch = batch_spec(event.get("batch"))
        except ValueError as exc:
            return {"error": str(exc)}
        return run_generate(ctx, brief, model, retriever, batch)
    card, transcript = event.get("card"), event.get("transcript")
    if not isinstance(card, dict):
        return {"error": "card is required"}
    return run_evaluate(ctx, card, transcript, session.get("mode", "learning"), model, retriever)


def build_app():
    """AgentCore Runtime app. Imported lazily so local runs and tests need no SDK."""
    from bedrock_agentcore.runtime import BedrockAgentCoreApp

    app = BedrockAgentCoreApp()

    @app.entrypoint
    def invoke(payload: dict) -> str:
        return json.dumps(handler(payload))

    return app


if __name__ == "__main__":
    build_app().run()
