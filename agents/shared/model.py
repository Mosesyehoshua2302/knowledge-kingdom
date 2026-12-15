"""Claude through the Bedrock Converse API, behind the `complete(system, user) -> str` interface.

The model id comes from an environment variable named by the caller, so each
agent's runtime sets its own. Tests and local runs pass a stub with the same method.
"""
import os


class BedrockModel:
    def __init__(self, env_var: str, model_id: str | None = None, max_tokens: int = 6000):
        self.model_id = model_id or os.environ[env_var]
        self.max_tokens = max_tokens

    def complete(self, system: str, user: str) -> str:
        import boto3

        out = boto3.client("bedrock-runtime").converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
            inferenceConfig={"temperature": 0, "maxTokens": self.max_tokens},
        )
        return out["output"]["message"]["content"][0]["text"]

    def complete_with_tools(self, system, user, tools, *, max_turns=6, max_tool_calls=20, client=None):
        """Converse loop that lets the model call tools from `tools` (a ToolBox).
        Returns a ToolRun. text is None when a limit is hit (exhausted=True) or
        when the model stops for any reason other than end_turn."""
        from .tools import ToolRun
        specs = tools.specs()
        run = ToolRun(text=None)
        if not specs:
            run.error = "no tools available"
            return run
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime")
        messages = [{"role": "user", "content": [{"text": user}]}]
        for _ in range(max_turns):
            out = client.converse(
                modelId=self.model_id,
                system=[{"text": system}],
                messages=messages,
                toolConfig={"tools": specs, "toolChoice": {"auto": {}}},
                inferenceConfig={"temperature": 0, "maxTokens": self.max_tokens},
            )
            run.turns += 1
            message = out["output"]["message"]
            messages.append(message)
            blocks = message.get("content", [])
            if out.get("stopReason") != "tool_use":
                if out.get("stopReason") == "end_turn":
                    run.text = "".join(b["text"] for b in blocks if "text" in b)
                return run
            uses = [b["toolUse"] for b in blocks if "toolUse" in b]
            if len(run.calls) + len(uses) > max_tool_calls:
                run.exhausted = True
                return run
            results = []
            for use in uses:
                res = tools.call(use["name"], use.get("input") or {})
                run.calls.append({"name": use["name"], "input": use.get("input") or {},
                                  "urls": list(res.urls), "status": res.status})
                results.append({"toolResult": {"toolUseId": use["toolUseId"],
                                               "content": [{"text": res.text}],
                                               "status": res.status}})
            messages.append({"role": "user", "content": results})
        run.exhausted = True
        return run
