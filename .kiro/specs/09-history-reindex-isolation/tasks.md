# 09 History, re-index refresh, isolation: tasks

- [x] 1. `GET /sessions` and `GET /sessions/{id}` with ownership checks. _Req 1, 2_
- [x] 2. `last_active_at` updates in answer, hint, mode handlers. _Req 3_
- [ ] 3. `POST /sessions/{id}/index-refresh` and `pending_index_version`. _Req 4, 5, 6_
- [ ] 4. Refresh dialog in the frontend. _Req 4, 5_
- [ ] 5. Deletion workflow and `DELETE /profile`. _Req 7_
  - [ ] 5.1 Completeness test: nothing remains under the user's prefixes or keys
- [ ] 6. Bedrock Guardrail definition in CDK and base-class integration. _Req 8, 9_
- [ ] 7. API isolation test matrix. _Req 10, 11_
- [ ] 8. State and retrieval isolation tests with two users. _Req 10, 11_
- [ ] 9. `lint_user_scope.py` and CI hook. _Req 12_
- [ ] 10. WebSocket cross-user event test. _Req 11_
- [ ] 11. Final pass: run full test suite, `cdk synth` and `cdk diff` only.
