"""A stand-in for the Bedrock guardrail, for agent tests. No AWS calls."""
from agents.shared import guardrail

GUARDRAIL_ID = "gr-test"


class StubGuardrail:
    """Answers ApplyGuardrail like the service. `block` lists call numbers (1-based) that are blocked."""

    def __init__(self, block=()):
        self.block = set(block)
        self.calls: list[dict] = []

    def apply_guardrail(self, **kwargs):
        self.calls.append(kwargs)
        action = "GUARDRAIL_INTERVENED" if len(self.calls) in self.block else "NONE"
        return {"action": action, "outputs": [{"text": "This text was blocked by a safety check."}] if action != "NONE" else []}

    def guarded_texts(self) -> list[str]:
        return [c["text"]["text"] for call in self.calls for c in call["content"] if c["text"].get("qualifiers") == ["guard_content"]]

    def grounding(self) -> list[str]:
        return [c["text"]["text"] for call in self.calls for c in call["content"] if c["text"].get("qualifiers") == ["grounding_source"]]


def install(monkeypatch, block=()) -> StubGuardrail:
    """Turn the guardrail on with a stub client. Blocks the calls numbered in `block`."""
    stub = StubGuardrail(block)
    monkeypatch.setenv("GUARDRAIL_ID", GUARDRAIL_ID)
    monkeypatch.setenv("GUARDRAIL_VERSION", "1")
    monkeypatch.setattr(guardrail, "_client", lambda: stub)
    return stub
