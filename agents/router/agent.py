"""Router agent: plain Python, no model call in this spec.

The Router reads state, builds briefs, applies the difficulty rule and changes
the mode. `handler(event)` dispatches on `event["action"]`: assign, set_mode,
next_difficulty or read_session. `PROMPT` holds prompt 3.2 for the model-backed
judgment that specs 06 and 08 add.
"""
import json
from pathlib import Path

from agents.shared import state

from .brief import BriefNotReady
from .tools import Context, RouterTools, SessionNotFound

PROMPT = (Path(__file__).parent / "prompt.txt").read_text()

ACTIONS = ("assign", "set_mode", "next_difficulty", "read_session")


def _run(tools: RouterTools, event: dict) -> dict:
    action = event.get("action")
    if action == "assign":
        return {"brief": tools.build_brief(event["tab"])}
    if action == "set_mode":
        return tools.set_mode(event["mode"])
    if action == "next_difficulty":
        return tools.next_difficulty(event["tab"], event["outcome"])
    if action == "read_session":
        return {"session": tools.read_session()}
    return {"error": f"unknown action: {action!r}"}


def handler(event: dict) -> dict:
    """Entry point. user_id and session_id come from the invocation, never from model output."""
    try:
        ctx = Context(event["user_id"], event["session_id"])
    except (KeyError, TypeError, ValueError):
        return {"error": "user_id and session_id are required"}
    state.use_tenant(ctx.user_id)
    try:
        return _run(RouterTools(ctx), event)
    except KeyError as exc:
        return {"error": f"missing field: {exc.args[0]}"}
    except BriefNotReady as exc:
        return {"error": str(exc), "not_ready": True}
    except (SessionNotFound, ValueError) as exc:
        return {"error": str(exc)}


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
