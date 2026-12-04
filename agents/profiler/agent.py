"""Profiler agent: fixed sequence of resume retrieval, JD retrieval, one model call.

The model sits behind a one-method interface (`complete(system, user) -> str`),
so tests and local runs use a stub and the Bedrock adapter is only built when
the agent runs for real. Output is validated before any state write; one retry
with the validation error, then an error result and no write.
"""
import json
import os
from pathlib import Path

from agents.shared import state
from agents.shared.validate import SchemaError, parse_json, validate

from .tools import Context, ProfilerTools

PROMPT = (Path(__file__).parent / "prompt.txt").read_text()
RESUME_QUERIES = ("work experience and achievements", "skills and technologies", "projects", "education and summary")
JD_QUERIES = ("requirements and qualifications", "responsibilities", "company and role overview", "nice to have")


class BedrockModel:
    """Claude through the Bedrock Converse API. The model id comes from config."""

    def __init__(self, model_id: str | None = None):
        self.model_id = model_id or os.environ["PROFILER_MODEL_ID"]

    def complete(self, system: str, user: str) -> str:
        import boto3

        out = boto3.client("bedrock-runtime").converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
            inferenceConfig={"temperature": 0, "maxTokens": 4000},
        )
        return out["output"]["message"]["content"][0]["text"]


def _gather(tools: ProfilerTools) -> tuple[list[dict], list[dict]]:
    resume, jd = [], []
    for q in RESUME_QUERIES:
        resume += tools.retrieve_resume(q)
    for q in JD_QUERIES:
        jd += tools.retrieve_jd(q)
    return resume, jd


def _render(resume: list[dict], jd: list[dict]) -> str:
    def block(title: str, chunks: list[dict]) -> str:
        seen, lines = set(), [title]
        for c in chunks:
            if c["chunk_id"] not in seen:
                seen.add(c["chunk_id"])
                lines.append(f"[{c['chunk_id']}] {c['text']}")
        return "\n".join(lines)

    return block("RESUME CHUNKS", resume) + "\n\n" + block("JD CHUNKS", jd)


def _attempt(model, user_message: str, allowed: set[str]) -> tuple[dict | None, str, str]:
    """Return (payload, raw_output, error). Payload is None when validation fails."""
    raw = model.complete(PROMPT, user_message)
    try:
        return validate("gap_analysis", parse_json(raw), allowed_sources=allowed), raw, ""
    except SchemaError as exc:
        return None, raw, str(exc)


def run_profiler(ctx: Context, model, retriever=None, write=None) -> dict:
    """Profile one session. Returns the gap analysis, or {"error": reason}.

    Only a validated gap analysis is written. Errors are returned to the Router.
    """
    write = write or state.write_gap_analysis
    tools = ProfilerTools(ctx, retriever)
    try:
        resume, jd = _gather(tools)
    except Exception as exc:  # retrieval failure means the inputs are unreadable
        return {"error": f"could not read resume or JD: {type(exc).__name__}"}
    if not resume:
        return {"error": "resume not found or empty for this index version"}
    if not jd:
        return {"error": "job description not found or empty for this session"}

    message = _render(resume, jd)
    allowed = set(tools.retrieved)
    try:
        payload, raw, err = _attempt(model, message, allowed)
        if payload is None:
            retry = f"{message}\n\nYour previous output:\n{raw}\n\nIt failed validation: {err}\nReturn only corrected JSON."
            payload, raw, err = _attempt(model, retry, allowed)
    except Exception as exc:
        return {"error": f"model call failed: {type(exc).__name__}"}
    if payload is None:
        return {"error": f"gap analysis failed validation twice: {err}"}
    if "error" in payload:
        return payload
    write(ctx.user_id, ctx.session_id, payload)
    return payload


def handler(event: dict, model=None) -> dict:
    """Entry point. `event` carries user_id, session_id and index_version from the Router."""
    try:
        ctx = Context(event["user_id"], event["session_id"], event["index_version"])
    except (KeyError, TypeError):
        return {"error": "user_id, session_id and index_version are required"}
    state.use_tenant(ctx.user_id)
    return run_profiler(ctx, model or BedrockModel())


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
