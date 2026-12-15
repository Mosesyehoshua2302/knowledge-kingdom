"""Technical Specialist: tests the hard skills the JD requires.
A fixed sequence, not a tool loop: retrieve JD chunks (one query per critical gap
plus two general ones), then one model call. The model sits behind
`complete(system, user) -> str`.
`handler(event)` has two actions. `generate` (the default, what ProvisionSession
sends) returns `{"cards": [...]}` and writes nothing; WriteTab stores the cards.
`evaluate` takes a card and a transcript and returns an Evaluation Result. user_id
and session_id come from the invocation, and the mode is read from the session row.
`validate` runs only when TECHNICAL_VALIDATION=on (otherwise it returns {"skipped": True}):
it checks the stored cards against current docs with the gateway's web_search tool.
With validation on, `generate` also asks for reserve cards and returns them as `backup_cards`.
"""
import json
import os
from datetime import date
from pathlib import Path
from agents.shared import state
from agents.shared.jd_tools import Context, JDTools
from agents.shared.model import BedrockModel
from agents.shared.specialist import Specialist, SpecialistError, batch_spec, card_count, focus_labels, focus_sources, trim_chunks
from agents.technical import validation
PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
GENERAL_QUERIES = ("requirements", "responsibilities")
MAX_CHUNKS = 40
MODEL_ENV = "TECHNICAL_MODEL_ID"
BACKUP_CARDS = 4
BACKUP_NOTE = (
    'Also add a second key "backup_cards": a list of {n} more cards with exactly the same keys and rules, '
    "on other requirements or gaps than the main cards. They are held in reserve and are not shown to the user."
)


def validation_on() -> bool:
    return os.environ.get("TECHNICAL_VALIDATION", "off").lower() == "on"
class TechnicalSpecialist(Specialist):
    card_type = "technical"
    id_prefix = "tech"
    own_prompt = PROMPT

    @property
    def backup_count(self) -> int:
        return BACKUP_CARDS if validation_on() else 0

    def format_notes(self) -> str:
        return BACKUP_NOTE.format(n=BACKUP_CARDS) if self.backup_count else ""
def _gather(tools: JDTools, brief: dict) -> dict[str, str]:
    """The user's focus topics first (label queries, then their source chunks), then the gaps and general queries.
    The source chunks are kept through the MAX_CHUNKS cut."""
    for label in focus_labels(brief):
        tools.retrieve_jd(label)
    sources = focus_sources(brief)
    for chunk_id in sources:
        tools.fetch_jd_chunk(chunk_id)
    for gap in brief.get("critical_gaps") or []:
        skill = gap.get("skill") if isinstance(gap, dict) else None
        if isinstance(skill, str) and skill.strip():
            tools.retrieve_jd(skill)
    for query in GENERAL_QUERIES:
        tools.retrieve_jd(query)
    return trim_chunks(tools.retrieved, sources, MAX_CHUNKS)
def run_generate(ctx: Context, brief: dict, model, retriever=None, batch=None) -> dict:
    tools = JDTools(ctx, retriever)
    try:
        chunks = _gather(tools, brief)
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    if not chunks:
        return {"error": "job description not found or empty for this session"}
    try:
        cards, backups = TechnicalSpecialist(model).generate_with_backups(brief, chunks, batch)
        out = {"cards": cards}
        if validation_on():
            out["backup_cards"] = backups
        return out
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
def run_validate(ctx: Context, session: dict, model, retriever=None, toolbox=None) -> dict:
    """Check the stored Technical cards. Returns cards, metadata.validation and validation_log."""
    cards = [c for c in session.get("flashcards") or [] if c.get("tab") == "technical"]
    if not cards:
        return {"error": "no technical cards to check"}
    gap_analysis = session.get("gap_analysis") or {}
    backups = state.read_backup_cards(ctx.user_id, ctx.session_id, "technical")
    tools = JDTools(ctx, retriever)
    try:
        chunks = _gather(tools, gap_analysis)
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    if toolbox is None:
        from agents.shared.tools import GatewayToolBox
        url = os.environ.get("TOOL_GATEWAY_URL")
        if not url:
            return {"error": "TOOL_GATEWAY_URL is not set"}
        toolbox = GatewayToolBox(url, [t for t in os.environ.get("TOOL_GATEWAY_TOOLS", "web_search").split(",") if t])
    covered = brief_covered(session.get("topic_coverage"))
    settings = validation.Settings.from_env(os.environ, chunks=chunks, covered_topics=covered, today=date.today().isoformat())
    return validation.validate_and_fill(cards, backups, gap_analysis, toolbox, model, settings)


def brief_covered(topic_coverage) -> list[str]:
    return sorted(t for t, v in (topic_coverage or {}).items() if isinstance(v, dict) and v.get("status") == "covered")


def handler(event: dict, model=None, retriever=None, toolbox=None) -> dict:
    try:
        user_id, session_id = event["user_id"], event["session_id"]
        if not all(isinstance(v, str) and v.strip() for v in (user_id, session_id)):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    action = event.get("action", "generate")
    if action not in ("generate", "evaluate", "validate"):
        return {"error": f"unknown action: {action!r}"}
    if action == "validate" and not validation_on():
        return {"skipped": True}
    if action == "generate" and event.get("tab", "technical") != "technical":
        return {"error": "this agent only builds the technical tab"}
    state.use_tenant(user_id)
    session = state.read_session(user_id, session_id)
    if not session:
        return {"error": "session not found"}
    ctx = Context(user_id, session_id)
    model = model or BedrockModel(MODEL_ENV)
    if action == "validate":
        return run_validate(ctx, session, model, retriever, toolbox)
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
