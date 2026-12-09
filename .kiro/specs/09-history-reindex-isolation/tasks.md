# 09 History, re-index refresh, isolation: tasks

- [x] 1. `GET /sessions`, and session reload through the cards route (no `GET /sessions/{id}`), with ownership checks. _Req 1, 2_
- [x] 2. `last_active_at` updates in answer, hint, mode handlers. _Req 3_
- [x] 3. `POST /sessions/{id}/index-refresh` and `pending_index_version`. _Req 4, 5, 6_
- [x] 4. Refresh dialog in the frontend. _Req 4, 5_
- [x] 5. Deletion workflow and `DELETE /profile`. _Req 7_
  - [x] 5.1 Completeness test: nothing remains under the user's prefixes or keys
- [x] 6. Bedrock Guardrail definition in CDK and base-class integration. _Req 8, 9_
- [x] 7. API isolation test matrix. _Req 10, 11_
- [x] 8. State and retrieval isolation tests with two users. _Req 10, 11_
- [x] 9. `lint_user_scope.py` and CI hook. _Req 12_
- [x] 10. WebSocket cross-user event test. _Req 11_
- [x] 11. Final pass: run full test suite, `cdk synth` and `cdk diff` only.
