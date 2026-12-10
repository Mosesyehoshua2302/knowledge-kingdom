"""Company Researcher: a company brief, then company cards.
A fixed sequence, not a tool loop: retrieve JD chunks, run the web search (empty
with the null provider), one model call for the brief, then one for the cards.
The model sits behind `complete(system, user) -> str`.
Code, not the model, decides what counts as sourced. A news item is kept only if
its source is a URL the search returned. Any other news item becomes unknown. A
fact taken from the JD must cite a retrieved chunk id, and code stamps it with
today's date. That date is when the JD was read for this brief (the retrieval
date), not when the company published the fact. JDs rarely carry dates, so the
brief cannot say how old a JD fact really is. The brief is validated against company_brief.schema.json before
the cards are made, so a brief that fails never reaches state.
`handler(event)` has two actions, `generate` (default) and `evaluate`. Generation
returns `{"company_brief": {...}, "cards": [...]}` and writes nothing; WriteTab
stores both.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from agents.shared import state, validate
from agents.shared.jd_tools import Context, JDTools
from agents.shared.model import BedrockModel
from agents.shared.specialist import Specialist, SpecialistError, order_key, unbracket
from .search import NullSearchProvider, SearchResult, search_web
PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
GENERAL_QUERIES = ("about the company", "company mission and values", "products and customers", "responsibilities")
MAX_CHUNKS = 40
MODEL_ENV = "COMPANY_MODEL_ID"
FACT_LISTS = ("values", "products", "recent_news", "likely_themes")
UNKNOWN = {"text": None, "status": "unknown", "source": None, "date": None}
FORMAT = """REPLY FORMAT
Return one JSON object with the keys mission, values, products, recent_news and likely_themes.
mission is one fact. The other four are lists of facts. recent_news must have at least one entry.
A fact is {"text": string, "status": "sourced", "source": string, "date": "YYYY-MM-DD"}.
For a fact from a search result, source is that result's URL and date is its published date.
For a fact from the JD, source is the chunk id shown in square brackets, written without the brackets.
When you cannot support a fact, use {"text": null, "status": "unknown", "source": null, "date": null}.
Never write a fact you cannot source."""
class CompanyResearcher(Specialist):
    card_type = "company"
    id_prefix = "co"
    own_prompt = PROMPT
class _BriefRejected(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors
def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
def _unknown() -> dict:
    return dict(UNKNOWN)
def _render_brief_request(company: str, chunks: dict[str, str], results: list[SearchResult]) -> str:
    lines = ["COMPANY", company or "(not stated)", "", "JD_CHUNKS"]
    lines += [f"[{cid}] {chunks[cid]}" for cid in sorted(chunks, key=order_key)]
    lines += ["", "SEARCH_RESULTS"]
    if results:
        for r in results:
            lines.append(json.dumps({"title": r.title, "url": r.url, "published": r.published, "snippet": r.snippet}))
    else:
        lines.append("(none: no web search is available, use the JD only)")
    return "\n".join(lines + ["", FORMAT])
def _is_fact(value) -> bool:
    return isinstance(value, dict) and value.get("status") in ("sourced", "unknown")
def enforce_sources(brief: dict, chunk_ids: set[str], urls: set[str], today: str) -> tuple[dict, list[str]]:
    """Apply the unknown rule in code. Returns the brief and a list of problems that need a retry.
    - recent_news: kept only when the source is a returned search URL, otherwise unknown.
    - Any other fact: a retrieved chunk id (date stamped with `today`) or a search URL is allowed.
      Anything else is a problem.
    - A fact that says unknown loses any text, source and date.
    """
    errors: list[str] = []
    def fix(fact, where: str, news: bool):
        if not _is_fact(fact):
            return fact  # the schema reports the shape
        if fact["status"] == "unknown":
            return _unknown()
        source = unbracket(fact.get("source"))
        fact = {**fact, "source": source}
        if source in urls:
            return fact
        if news:
            return _unknown()
        if source in chunk_ids:
            return {**fact, "date": today}
        errors.append(f"{where}: source {source!r} is not a search result URL or a chunk id you were given")
        return fact
    out = dict(brief)
    out["mission"] = fix(brief.get("mission"), "mission", False)
    for name in FACT_LISTS:
        items = brief.get(name)
        if isinstance(items, list):
            out[name] = [fix(f, f"{name}/{i}", name == "recent_news") for i, f in enumerate(items)]
    return out, errors
def _make_brief(model, user: str, chunk_ids: set[str], urls: set[str]) -> dict:
    """One model call for the brief, with one retry on a rejected answer."""
    def check(raw: str) -> dict:
        try:
            parsed = validate.parse_json(raw)
        except validate.SchemaError as exc:
            raise _BriefRejected([str(exc)]) from None
        if not isinstance(parsed, dict):
            raise _BriefRejected(["output must be a JSON object"])
        fixed, errors = enforce_sources(parsed, chunk_ids, urls, _today())
        if errors:
            raise _BriefRejected(errors)
        try:
            return validate.validate("company_brief", fixed)
        except validate.SchemaError as exc:
            raise _BriefRejected([str(exc)]) from None
    raw = model.complete(PROMPT, user)
    try:
        return check(raw)
    except _BriefRejected as first:
        retry = (
            f"{user}\n\nYour previous output:\n{raw}\n\n"
            "It was rejected for these reasons:\n- " + "\n- ".join(first.errors) + "\nReturn only corrected JSON."
        )
        raw = model.complete(PROMPT, retry)
        try:
            return check(raw)
        except _BriefRejected as second:
            raise SpecialistError(f"company brief rejected twice: {second}") from None
def _gather(tools: JDTools) -> dict[str, str]:
    for query in GENERAL_QUERIES:
        tools.retrieve_jd(query)
    ids = sorted(tools.retrieved, key=order_key)[:MAX_CHUNKS]
    return {cid: tools.retrieved[cid] for cid in ids}
def _search(provider, company: str) -> list[SearchResult]:
    if not company.strip():
        return []
    seen: dict[str, SearchResult] = {}
    for query in (f"{company} recent news", f"{company} mission values products"):
        for r in search_web(provider, query):
            seen.setdefault(r.url, r)
    return list(seen.values())
def run_generate(ctx: Context, brief: dict, model, retriever=None, provider=None) -> dict:
    tools = JDTools(ctx, retriever)
    try:
        chunks = _gather(tools)
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    if not chunks:
        return {"error": "job description not found or empty for this session"}
    company = brief.get("company") if isinstance(brief.get("company"), str) else ""
    results = _search(provider or NullSearchProvider(), company)
    try:
        company_brief = _make_brief(
            model,
            _render_brief_request(company, chunks, results),
            set(chunks),
            {r.url for r in results},
        )
        # Cards come only after the brief has passed its schema.
        seen = {**brief, "company_brief": company_brief}
        cards = CompanyResearcher(model).generate_cards(seen, chunks)
    except SpecialistError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
    return {"company_brief": company_brief, "cards": cards}
def run_evaluate(ctx: Context, card: dict, transcript: str, mode: str, model, retriever=None) -> dict:
    tools = JDTools(ctx, retriever)
    try:
        tools.retrieve_jd(str(card.get("prompt_content") or "about the company"))
    except Exception as exc:
        return {"error": f"could not read the job description: {type(exc).__name__}"}
    try:
        return CompanyResearcher(model).evaluate(card, transcript, mode, dict(tools.retrieved))
    except (SpecialistError, ValueError) as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
def handler(event: dict, model=None, retriever=None, provider=None) -> dict:
    try:
        user_id, session_id = event["user_id"], event["session_id"]
        if not all(isinstance(v, str) and v.strip() for v in (user_id, session_id)):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    action = event.get("action", "generate")
    if action not in ("generate", "evaluate"):
        return {"error": f"unknown action: {action!r}"}
    if action == "generate" and event.get("tab", "company") != "company":
        return {"error": "this agent only builds the company tab"}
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
        return run_generate(ctx, brief, model, retriever, provider)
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
