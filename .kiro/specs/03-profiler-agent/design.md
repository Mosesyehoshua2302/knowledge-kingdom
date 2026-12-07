# 03 Profiler agent: design

Code: `agents/profiler/` and `agents/shared/`.

## Layout

```
agents/profiler/
  prompt.txt          # copied verbatim from agent-prompts.md 3.1
  agent.py            # AgentCore entrypoint
  tools.py            # retrieve_resume, retrieve_jd (wrap shared retrieve())
  tests/
agents/shared/
  schemas/gap_analysis.schema.json
  validate.py         # validate(schema_name, payload) -> raises SchemaError
  retrieval.py        # from spec 02
  state.py            # typed read/write helpers, all take user_id
```

## Behaviour

- Two tools only: `retrieve_resume(query)` and `retrieve_jd(query)`. `user_id`, `session_id` and `version` come from the invocation context, not from model arguments, so the model cannot widen scope.
- Agent runs a fixed sequence: pull resume sections, pull JD sections, produce JSON.
- `validate.py` checks the schema and that every `source` is in the set of chunk ids retrieved during the run.
- `state.write_gap_analysis(user_id, session_id, payload)` writes with a conditional expression so only the owning user's row changes.

## Schema notes

Matches the JSON in the prompt. `importance` is an enum, `fit_score` is an integer 0-100, arrays default to empty. The error shape `{"error": str}` is a separate `oneOf` branch.

## Testing

- Schema tests for valid and invalid payloads.
- Golden-fixture tests: three resume/JD pairs, assert structure, source validity, and that no skill appears that is absent from the inputs (string check against fixtures).
- A manual evaluation sheet of outputs for Moses to review; prompt tuning is out of scope without approval.
