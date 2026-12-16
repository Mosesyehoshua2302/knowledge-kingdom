# 10 Focus topics and card count: tasks

- [x] 1. Update `tech.md` 2.1, 2.4 and the events list for the routes, fields and `focus_ready` event in design.md. Update the Shared Specialist Contract line in `agent-prompts.md` 3.3 and `agents/shared/contract.txt` (approved). _Req 18_
- [x] 2. `BuildTopics` Lambda and `focus_topics` on the session row. _Req 1, 2_
  - [x] 2.1 Fixture tests: sources kept and dropped, duplicates merged, stable ids
- [x] 3. ProvisionSession: Company builds at once, the other three wait on a task token with `awaiting_focus` status and a 7-day expiry. _Req 3, 4, 8, 20_
- [x] 4. `GET /sessions/{id}/focus` and the `focus` / `use_defaults` fields on `PATCH /sessions/{id}`, releasing the token. _Req 5, 6, 7_
- [x] 5. Brief allow-list adds `focus_topics` and `card_count`; retrieval queries selected topics first. _Req 9, 17_
- [x] 6. Per-tab counts in the REPLY FORMAT and post-checks. _Req 11, 13_
- [x] 7. Batching above 12 with no repeats and continuous ids; progress per batch. _Req 14, 15_
- [x] 8. Rebuild a single tab after a focus or count change, keeping answered cards. _Req 10, 12_
- [x] 9. Frontend: focus picker, count steppers, high-count warning, "Use defaults", "Change focus", `focus_ready` event, MSW mocks. _Req 5, 6, 7, 16_
- [x] 10. Isolation matrix and user*id lint for the new route and fields. \_Req 17*
- [x] 11. Playwright and axe for the picker at desktop and phone widths.
- [x] 12. Update `infra/README.md` and `docs/post-deploy-checks.md`.
