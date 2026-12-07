# 08 Remaining specialists and grading: design

## Specialists

Technical, Behavioral and Company Researcher are subclasses of the base from spec 05, each with its own `prompt.txt` copied from steering and its own tools:

| Agent | Tools | Brief fields |
| --- | --- | --- |
| Technical | `retrieve_jd` | `critical_gaps`, JD requirements, covered topics, difficulty, mode |
| Behavioral | `retrieve_jd`, `read_company_brief` | `competencies`, brief, covered topics, difficulty, mode |
| Company Researcher | `search_web` (pluggable), `write_company_brief` | company name |

`search_web` is an interface with a null implementation in v1 so the agent runs without a provider. With the null provider, every news item is `unknown` and the cards rely on JD content only (decision 1 in the spec index).

Company Researcher produces two outputs: a brief (own schema, `company_brief.schema.json`) and cards (shared contract). Brief is written before cards.

## Grading

```
Load history -> compute_scores (code) -> Grading Agent (rationale, plan, comparison) -> validate -> write GradingHistory
```

- `compute_scores` in `agents/grading/scoring.py`: per-card score x difficulty weight x hint factor, averaged per domain. `readiness_score` is the weighted mean of non-null domains weighted by answered-card count. Pure function, table-tested.
- The agent receives the computed numbers and the history, and returns the JSON for `GradingHistory`. Validator checks that the scores in the output equal the computed ones; mismatch is rejected and retried once.
- Previous grades come from `GradingHistory` by `user_id`, last five.
- Deferred feedback is attached in code from stored evaluations rather than copied by the model, to prevent altered feedback.

## Results view

Score dial, domain bars, plan list with retry links (jump to the card), line chart of `readiness_score` over `graded_at`.

## Tests

Scoring table tests (weights, hint factor, null domain), schema tests, Grill vs Learning feedback attachment, company brief unknowns, Behavioral without brief, and fixtures for the three specialists' card quality checks.
