# 03 Profiler agent: requirements

1. WHEN the Router sends a `user_id`, `session_id` and `index_version`, THE Profiler SHALL retrieve resume and JD chunks through the retrieval helper and return a gap analysis.
2. THE Profiler SHALL use the system prompt in `agent-prompts.md` section 3.1 without changes.
3. THE SYSTEM SHALL validate the output against `agents/shared/schemas/gap_analysis.schema.json` before it is written to `SessionState.gap_analysis`.
4. IF the output is invalid JSON or fails the schema, THEN THE SYSTEM SHALL retry once with the validation error appended, and on a second failure write nothing and return an error to the Router.
5. IF the resume or JD is missing or unreadable, THEN THE Profiler SHALL return `{"error": "<reason>"}` and the Router SHALL surface it to the user.
6. EVERY item in the output SHALL cite a `source` chunk id that exists in the retrieved set; items with unknown sources SHALL be rejected by the validator.
7. THE Profiler SHALL be deployable to AgentCore Runtime and invocable locally with fixtures.
