# 04 Router and provisioning: tasks

- [x] 1. `agents/shared/difficulty.py` plus table-driven tests. _Req 4_
- [x] 2. `agents/shared/state.py`: tab status updates, safe card append, topic coverage read. _Req 8, 9_
- [x] 3. Router agent with prompt 3.2 verbatim and tools. _Req 7, 8, 11_
- [x] 4. Brief builder per tab (field allow-list per specialist). _Req 4_
- [x] 5. Specialist stub agents returning fixture cards, for end-to-end testing before real ones exist. _Req 2_
- [ ] 6. Step Functions `ProvisionSession` in CDK with Parallel, Catch and Retry. _Req 2, 3, 6_
- [ ] 7. `WriteTab` Lambda: validate, persist, set status, notify. _Req 5_
- [ ] 8. WebSocket connect/disconnect/notify Lambdas. _Req 5_
- [ ] 9. `PATCH /sessions/{id}` mode change. _Req 10_
- [ ] 10. Failure-path test: one specialist fails, others reach `ready`. _Req 6_
- [ ] 11. Cross-user notification isolation test. _Req 9_
