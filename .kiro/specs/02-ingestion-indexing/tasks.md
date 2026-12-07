# 02 Ingestion and indexing: tasks

- [x] 1. Text extraction for PDF, DOCX, plain text with size and type checks. _Req 1, 6_
- [x] 2. Section splitter for resumes and JDs with stable chunk ids. _Req 3_
  - [x] 2.1 Fixture resumes and JDs in `tests/fixtures/`
  - [x] 2.2 Unit tests for chunk ids and metadata
- [x] 3. `POST /profile/resume` handler and version bump. _Req 1_
- [x] 4. `POST /sessions` handler (JD text or file). _Req 2_
- [x] 5. Indexing Lambda: write chunks and metadata sidecars, start ingestion job. _Req 3_
- [x] 6. Ingestion-complete handler: version status, WebSocket `reindex_ready`, failure path. _Req 4, 8_
- [x] 7. Retention cleanup (keep two newest versions). _Req 5_
- [x] 8. `retrieve()` helper with required filters; tests for missing `user_id` or `version`. _Req 7_
- [x] 9. Wire handlers and event rules into the infra app (add to `infra/` from spec 01).
