"""Technical Specialist: tests the hard skills the JD requires.
A fixed sequence, not a tool loop: retrieve JD chunks (one query per critical gap
plus two general ones), then one model call. The model sits behind
`complete(system, user) -> str`.
`handler(event)` has two actions. `generate` (the default, what ProvisionSession
sends) returns `{"cards": [...]}` and writes nothing; WriteTab stores the cards.
`evaluate` takes a card and a transcript and returns an Evaluation Result. user_id
and session_id come from the invocation, and the mode is read from the session row.
"""
import json
from pathlib import Path
from agents.shared import state
from agents.shared.jd_tools import Context, JDTools
from agents.shared.model import BedrockModel
from agents.shared.specialist import Specialist, SpecialistError, order_key
PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
GENERAL_QUERIES = ("requirements", "responsibilities")
MAX_CHUNKS = 40
MODEL_ENV = "TECHNICAL_MODEL_ID"
class TechnicalSpecialist(Specialist):
    card_type = "technical"
    id_prefix = "tech"
    own_prompt = PROMPT
def _gather(tools: JDTools, brief: dict) -> dict[str, str]:
    for gap in brief.get("critical_gaps") or []:
        skill = gap.get("skill") if isinstance(gap, dict) else None
        if isinstance(skill, str) and skill.strip():
            tools.retrieve_jd(skill)
    for query in GENERAL_QUERIES:
        tools.retrieve_jd(query)
    ids = sorted(tools.retrieved, key=order_key)[:MAX_CHUNKS]
    return {cid: tools.retrieved[cid] for cid in ids}
def run_generate(ctx: Context, brief: dict, model, retriever=None) -> dict:
    tools = JDTools(ctx, retriever)
    try:
        chunks = _gather(tools, brief)
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    if not chunks:
        return {"error": "job description not found or empty for this session"}
    try:
        return {"cards": TechnicalSpecialist(model).generate_cards(brief, chunks)}
    except SpecialistError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
def run_evaluate(ctx: Context, card: dict, transcript: str, mode: str, model, retriever=None) -> dict:
    tools = JDTools(ctx, retriever)
    try:
        tools.retrieve_jd(str(card.get("prompt_content") or "requirements"))
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    try:
        return TechnicalSpecialist(model).evaluate(card, transcript, mode, dict(tools.retrieved))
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
    if action == "generate" and event.get("tab", "technical") != "technical":
        return {"error": "this agent only builds the technical tab"}
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        return {"error": "session not found"}
    ctx = Context(user_id, session_id)
    model = model or BedrockModel(MODEL_ENV)
    if action == "generate":
        brief = event.get("brief")
        if not isinstance(brief, dict):
            return {"error": "brief is required"}
        return run_generate(ctx, brief, model, retriever)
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
