# Profiler agent

Compares a user's resume with one session's JD and writes `gap_analysis` to SessionState.

- `prompt.txt`: prompt 3.1, copied from `.kiro/steering/agent-prompts.md`. A test fails if they differ.
- `tools.py`: `retrieve_resume` and `retrieve_jd`. User, session and index version are set from the Router's call, never by the model.
- `agent.py`: gathers chunks, makes one model call, validates, retries once with the error, then writes. `handler(event)` takes `user_id`, `session_id`, `index_version`.
- `local.py`: runs a golden case with a stub knowledge base and stub model.

The model sits behind `complete(system, user) -> str`. The shipped adapter calls Bedrock Converse with the id in `PROFILER_MODEL_ID`. The Strands SDK is not used: the flow is a fixed sequence with one model call, so there is no tool loop for it to run. `bedrock-agentcore` is only imported by `build_app()`.

## Run locally

```
PYTHONPATH=.:services:tests services/.venv/bin/python -m agents.profiler.local backend
```

Cases: `backend`, `data_eng`, `sparse` (in `tests/golden/`). No AWS calls are made.

## Review sheet

The golden outputs are hand-written stand-ins, not model output. Once a model id is configured and you approve a live run, compare real output for the same three pairs against them. Prompt changes need your approval.

## Deploy

`agentcore.yaml` holds the settings. Nothing has been deployed.
