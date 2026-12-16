"""A small Amazon States Language interpreter for tests.

It runs a real state machine definition in process. It handles Task, Parallel,
Pass, Wait (no delay), Choice, Succeed and Fail states, Retry, Catch, Parameters with `.$` paths, and
ResultPath. Choice states handle BooleanEquals only. Map states are not supported.
A Task whose Resource ends in `.waitForTaskToken` calls the function named in
Parameters.FunctionName with Parameters.Payload (`$$.Task.Token` resolves to a fresh token),
then waits: the `on_wait(token, payload)` hook returns the success output, or raises
`TaskError("States.Timeout")` to model the task timing out. The hook is the only way out of the
wait. Without one the wait fails the test loudly.

`definition_from_template` pulls the definition out of a synthesized CloudFormation
template, so tests run the same ASL that would be deployed.
"""
import copy
import json


class Failed(Exception):
    """The execution reached a Fail state."""

    def __init__(self, error: str, cause: str = ""):
        super().__init__(f"{error}: {cause}")
        self.error = error
        self.cause = cause


class TaskError(Exception):
    """Raise this from a stub to produce a specific Step Functions error name."""

    def __init__(self, error: str, cause: str = ""):
        super().__init__(f"{error}: {cause}")
        self.error = error
        self.cause = cause


def _error_name(exc: Exception) -> str:
    return exc.error if isinstance(exc, TaskError) else "Lambda.Unknown"


# CloudFormation template to ASL

def _resolve(node):
    """Turn Fn::Join, Fn::GetAtt and Ref into plain strings. A function's ARN becomes its logical id."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return [_resolve(n) for n in node]
    if "Fn::Join" in node:
        sep, parts = node["Fn::Join"]
        return sep.join(_resolve(p) for p in parts)
    if "Fn::GetAtt" in node:
        return node["Fn::GetAtt"][0]
    if "Ref" in node:
        return node["Ref"]
    if "Fn::ImportValue" in node:
        return node["Fn::ImportValue"]
    raise ValueError(f"cannot resolve {node!r}")


def definition_from_template(template: dict, name_prefix: str = "ProvisionSession") -> dict:
    for logical_id, res in template["Resources"].items():
        if res["Type"] == "AWS::StepFunctions::StateMachine" and logical_id.startswith(name_prefix):
            return json.loads(_resolve(res["Properties"]["DefinitionString"]))
    raise KeyError("no state machine found")


# Interpreter

def _path(data, path: str):
    if path == "$":
        return data
    cur = data
    for part in path[2:].split("."):
        cur = cur[part]
    return cur


def _params(spec, data, context=None):
    if isinstance(spec, dict):
        out = {}
        for key, value in spec.items():
            if key.endswith(".$"):
                if value.startswith("$$"):
                    if context is None:
                        raise KeyError(f"no context for {value}")
                    out[key[:-2]] = _path(context, "$" + value[2:])
                else:
                    out[key[:-2]] = _path(data, value)
            else:
                out[key] = _params(value, data, context)
        return out
    if isinstance(spec, list):
        return [_params(v, data, context) for v in spec]
    return spec


def _put(data, path: str | None, result):
    """Apply ResultPath. A missing key means '$' (replace the input); None means discard."""
    if path is None:
        return data
    if path == "$":
        return result
    out = copy.deepcopy(data)
    parts = path[2:].split(".")
    cur = out
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = result
    return out


def _matches(names: list[str], error: str) -> bool:
    return "States.ALL" in names or error in names


class Runner:
    """`handlers` maps a function name prefix to a callable taking the event.
    `calls` records every attempt as (function prefix, event).
    `on_wait(token, payload)` answers a `.waitForTaskToken` task (see the module note).
    """

    def __init__(self, definition: dict, handlers: dict, on_wait=None):
        self.definition = definition
        self.handlers = handlers
        self.on_wait = on_wait
        self.calls: list[tuple[str, dict]] = []
        self.tokens: list[str] = []

    def run(self, event: dict) -> dict:
        return self._run_states(self.definition, event)

    def _handler_for(self, resource: str):
        for prefix, fn in self.handlers.items():
            if resource.startswith(prefix):
                return prefix, fn
        raise KeyError(f"no handler for {resource}")

    def _run_states(self, machine: dict, data: dict) -> dict:
        name = machine["StartAt"]
        while True:
            state = machine["States"][name]
            kind = state["Type"]
            if kind == "Succeed":
                return data
            if kind == "Fail":
                raise Failed(state.get("Error", ""), state.get("Cause", ""))
            if kind == "Choice":
                name = self._choose(state, data)
                continue
            try:
                data = self._step(state, data)
            except Exception as exc:
                error = _error_name(exc)
                target = next((c for c in state.get("Catch", []) if _matches(c["ErrorEquals"], error)), None)
                if target is None:
                    raise
                data = _put(data, target.get("ResultPath", "$"), {"Error": error, "Cause": str(exc)})
                name = target["Next"]
                continue
            if state.get("End"):
                return data
            name = state["Next"]

    @staticmethod
    def _choose(state: dict, data) -> str:
        for rule in state["Choices"]:
            if "BooleanEquals" not in rule:
                raise NotImplementedError(f"choice rule {sorted(rule)}")
            try:
                value = _path(data, rule["Variable"])
            except KeyError:
                continue
            if value is rule["BooleanEquals"]:
                return rule["Next"]
        return state["Default"]
    def _step(self, state: dict, data):
        kind = state["Type"]
        if kind == "Wait":
            return data  # no real waiting in tests
        if kind == "Pass":
            result = state["Result"] if "Result" in state else data
            return _put(data, state.get("ResultPath", "$"), result)
        if kind == "Parallel":
            results = [self._run_states(branch, copy.deepcopy(data)) for branch in state["Branches"]]
            return _put(data, state.get("ResultPath", "$"), results)
        if kind == "Task":
            return self._task(state, data)
        raise NotImplementedError(kind)

    def _wait_task(self, state: dict, data):
        """Invoke the function with the task token in its payload, then wait for the hook's answer."""
        token = f"token-{len(self.tokens) + 1}"
        self.tokens.append(token)
        params = _params(state["Parameters"], data, {"Task": {"Token": token}})
        payload = params["Payload"]
        prefix, fn = self._handler_for(params["FunctionName"])
        retries = state.get("Retry", [])
        used = [0] * len(retries)
        while True:
            self.calls.append((prefix, copy.deepcopy(payload)))
            try:
                fn(copy.deepcopy(payload))
                break
            except Exception as exc:
                error = _error_name(exc)
                for i, rule in enumerate(retries):
                    if _matches(rule["ErrorEquals"], error) and used[i] < rule.get("MaxAttempts", 3):
                        used[i] += 1
                        break
                else:
                    raise
        if self.on_wait is None:
            raise RuntimeError("the machine is waiting for a task token and no on_wait hook was given")
        result = self.on_wait(token, copy.deepcopy(payload))
        return _put(data, state.get("ResultPath", "$"), result)

    def _task(self, state: dict, data):
        if state["Resource"].endswith(".waitForTaskToken"):
            return self._wait_task(state, data)
        event = _params(state["Parameters"], data) if "Parameters" in state else data
        prefix, fn = self._handler_for(state["Resource"])
        retries = state.get("Retry", [])
        used = [0] * len(retries)
        while True:
            self.calls.append((prefix, copy.deepcopy(event)))
            try:
                result = fn(copy.deepcopy(event))
                return _put(data, state.get("ResultPath", "$"), result)
            except Exception as exc:
                error = _error_name(exc)
                for i, rule in enumerate(retries):
                    if _matches(rule["ErrorEquals"], error) and used[i] < rule.get("MaxAttempts", 3):
                        used[i] += 1
                        break
                else:
                    raise
