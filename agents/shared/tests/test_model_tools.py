import copy

from agents.shared.model import BedrockModel
from agents.shared.tools import StubToolBox, ToolResult


class FakeBedrock:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    def converse(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        return self.replies.pop(0)


def use(*calls):
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": [
        {"toolUse": {"toolUseId": f"t{i}", "name": n, "input": a}} for i, (n, a) in enumerate(calls)]}}}


def done(*texts):
    return {"stopReason": "end_turn", "output": {"message": {"role": "assistant",
            "content": [{"text": t} for t in texts]}}}


def model():
    return BedrockModel("X", model_id="m")


def test_loop_runs_tool_then_returns_joined_text():
    box = StubToolBox({"search": "see https://a.dev/x"})
    fake = FakeBedrock([use(("search", {"query": "q"})), done("one ", "two")])
    run = model().complete_with_tools("s", "u", box, client=fake)
    assert run.text == "one two" and run.turns == 2 and not run.exhausted
    assert run.calls == [{"name": "search", "input": {"query": "q"}, "urls": ["https://a.dev/x"], "status": "success"}]
    first = fake.requests[0]
    assert first["toolConfig"]["toolChoice"] == {"auto": {}}
    assert first["inferenceConfig"]["temperature"] == 0
    results = fake.requests[1]["messages"][-1]
    assert results["role"] == "user"
    assert results["content"][0]["toolResult"]["toolUseId"] == "t0"
    assert results["content"][0]["toolResult"]["status"] == "success"


def test_one_user_message_carries_every_result():
    box = StubToolBox({"search": "r"})
    fake = FakeBedrock([use(("search", {}), ("search", {})), done("ok")])
    model().complete_with_tools("s", "u", box, client=fake)
    content = fake.requests[1]["messages"][-1]["content"]
    assert [c["toolResult"]["toolUseId"] for c in content] == ["t0", "t1"]


def test_error_result_goes_back_to_the_model():
    box = StubToolBox({"search": ToolResult("nope", "error")})
    fake = FakeBedrock([use(("search", {})), done("fine")])
    run = model().complete_with_tools("s", "u", box, client=fake)
    assert fake.requests[1]["messages"][-1]["content"][0]["toolResult"]["status"] == "error"
    assert run.calls[0]["status"] == "error" and run.text == "fine"


def test_max_turns_exhausts():
    box = StubToolBox({"search": "r"})
    fake = FakeBedrock([use(("search", {}))] * 3)
    run = model().complete_with_tools("s", "u", box, max_turns=3, client=fake)
    assert run.exhausted and run.text is None and run.turns == 3


def test_max_tool_calls_exhausts_before_running_extra_calls():
    box = StubToolBox({"search": "r"})
    fake = FakeBedrock([use(("search", {}), ("search", {}), ("search", {}))])
    run = model().complete_with_tools("s", "u", box, max_tool_calls=2, client=fake)
    assert run.exhausted and run.text is None and box.calls == []


def test_final_text_is_joined_across_mixed_blocks():
    mixed = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [
        {"text": "a"}, {"toolUse": {"toolUseId": "x", "name": "n", "input": {}}}, {"text": "b"}]}}}
    run = model().complete_with_tools("s", "u", StubToolBox({"n": "r"}), client=FakeBedrock([mixed]))
    assert run.text == "ab"


def test_no_tools_means_no_model_call():
    fake = FakeBedrock([])
    run = model().complete_with_tools("s", "u", StubToolBox({}), client=fake)
    assert run.text is None and run.error and fake.requests == []
