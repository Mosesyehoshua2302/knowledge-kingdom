# 03 Profiler agent: tasks

- [ ] 1. `agents/shared/validate.py` and `gap_analysis.schema.json`. _Req 3, 5_
  - [ ] 1.1 Valid, invalid and error-branch tests
- [ ] 2. `agents/shared/state.py` with `write_gap_analysis` and `read_session`, scoped by `user_id`. _Req 3_
- [ ] 3. Profiler tools (`retrieve_resume`, `retrieve_jd`) bound to invocation context. _Req 1_
- [ ] 4. Copy prompt 3.1 verbatim to `agents/profiler/prompt.txt`; add a test that compares it to the steering file text. _Req 2_
- [ ] 5. Agent entrypoint with retry-once-on-invalid-output. _Req 4, 7_
- [ ] 6. Source-citation check in validator. _Req 6_
- [ ] 7. Golden-fixture tests with three resume/JD pairs. _Req 1, 5, 6_
- [ ] 8. Local run script and AgentCore deployment config (config only; no deploy). _Req 7_
