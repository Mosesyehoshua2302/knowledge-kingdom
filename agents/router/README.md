# Router agent
Orchestrates one session. It manages state and routing and never interviews the user.

- `prompt.txt`: prompt 3.2, copied from `.kiro/steering/agent-prompts.md`. A test fails if they differ.
- `tools.py`: `RouterTools(Context(user_id, session_id))` with `read_session`, `build_brief`, `set_mode` and `next_difficulty`. The methods take no user or session id, so the model cannot change the scope.
- `brief.py`: builds each specialist's brief from an allow-list (see below). Behavioral raises `BriefNotReady` until the company brief exists.
- `agent.py`: `handler(event)` takes `user_id`, `session_id` and an `action` (`assign`, `set_mode`, `next_difficulty`, `read_session`). It calls `state.use_tenant(user_id)` first.

## Why there is no Strands SDK
The Router's work is code: read the session, build briefs, apply the difficulty rule, change the mode. None of it needs a model or a tool loop, so a plain Python agent is simpler and easier to test. This matches the Profiler. `bedrock-agentcore` is only imported by `build_app()`. The prompt is loaded as `PROMPT` for the model-backed judgment added in specs 06 and 08.

## Briefs
| Tab | Fields from the session |
| --- | --- |
| technical | `critical_gaps` |
| behavioral | `competencies`, `company_brief` |
| experience | `verification_points` |
| company | `company` |

Every brief also carries `covered_topics` (read from `topic_coverage` on each call), the tab's `difficulty` (default `intermediate`) and `mode`. A topic counts as covered when its status is `covered`. Nothing else is passed on: no `fit_score`, no `matched_skills`, no cards, nothing from other tabs.

`next_difficulty` only computes the new level and streak. Writing them back happens when answers are evaluated (spec 06).
