# 09 History, re-index refresh, isolation: design

## Session history

`GET /sessions` queries the GSI (`user_id`, `last_active_at`), returns summary fields only (`session_id`, `job_title`, `company`, `mode`, `last_active_at`, tab statuses). There is no `GET /sessions/{id}`: a past session reloads through the cards route, which also returns difficulty, streaks and `pending_index_version`. Reload is a read; the Router needs no replay.

## Re-index refresh

- Event path: indexing completes (spec 02) -> `reindex_ready` WebSocket event -> UI dialog -> `POST /sessions/{id}/index-refresh` (added to `tech.md` 2.4) -> Lambda checks the version is `ready`, updates `index_version` with a condition that it is older.
- `pending_index_version` is set on older sessions every time a new resume version finishes indexing, whether or not the user is online, and offered at next open until accepted.

## Deletion

`DELETE /profile` starts a Step Functions workflow: stop active executions, delete DynamoDB items by key query, delete S3 prefixes, delete Knowledge Base chunks and re-sync, drop connections, write a completion record without personal data. Each step is idempotent and retried. Does not delete Cognito user in v1; that is a separate decision.

## Guardrails

One Bedrock Guardrail (denied topics, content filters, contextual grounding check against retrieved chunks) applied through the specialist base class. Grounding source is the retrieved chunk text, which targets "fabricated experience". Thresholds in config; start strict and tune on fixtures. Blocked events log guardrail id and card id, not content.

## Isolation tests

- Parametrised API test matrix: each route x (own data, other user's data, missing auth) with expected 200/403/404/401.
- State and retrieval helpers tested with two users in a local DynamoDB (moto or DynamoDB Local) and a retrieval stub that honours filters.
- AST lint (`tests/lint_user_scope.py`): every public function in `agents/shared/state.py`, `services/**/data.py` and `retrieval.py` must have `user_id` as first parameter.
- Prefer 404 over 403 for another user's resources so existence is not revealed.

## Tests also cover

Ordering of history, state reload round trip, accept and decline refresh, deletion completeness (nothing left under the user's prefixes).
