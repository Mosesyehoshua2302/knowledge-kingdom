# 05 Experience Auditor and Shared Specialist Contract: tasks

- [ ] 1. `flashcard.schema.json` and `evaluation_result.schema.json`. _Req 1_
- [ ] 2. `contract.txt` copied from 3.3 and a loader; test that it matches the steering file. _Req 2_
- [ ] 3. `Specialist` base class with generate and evaluate, retry once. _Req 2, 9_
- [ ] 4. Post-check functions (word count, criteria count, pointer, coverage). _Req 4, 5, 9_
  - [ ] 4.1 Unit tests with deliberately bad outputs
- [ ] 5. Card id assignment and mode-forced `feedback_deferred`. _Req 8_
- [ ] 6. Experience Auditor prompt (3.6 verbatim), tools and entrypoint. _Req 3, 10_
- [ ] 7. Follow-up card creation with `parent_card_id`. _Req 7_
- [ ] 8. Fixture tests for generation and for strong/partial/weak answers. _Req 3, 6_
- [ ] 9. Replace the Experience stub in the `ProvisionSession` state machine with the real agent. _Req 3_
- [ ] 10. Review checkpoint: Moses reads sample cards before other specialists are built.
