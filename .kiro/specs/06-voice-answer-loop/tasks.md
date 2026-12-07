# 06 Voice answer loop: tasks

- [x] 1. Answer upload handler with ownership check, size/type validation, `attempt_id`. _Req 1, 11_
- [x] 2. `EvaluateAnswer` state machine: Transcribe, evaluate, apply, notify. _Req 2, 3_
- [x] 3. `ApplyResult` Lambda with idempotent conditional write. _Req 3, 4, 11_
  - [x] 3.1 Streak and level table tests
  - [x] 3.2 Follow-up append and coverage merge tests
- [x] 4. Response builder that hides Grill feedback. _Req 5_
- [x] 5. Hint handler with mode gate. _Req 6, 7_
- [x] 6. Polly synthesis and cache. _Req 8_
- [x] 7. Failure paths: empty transcript, Transcribe error, evaluation error. _Req 9_
- [x] 8. Audio retention lifecycle and delete-on-request endpoint hook. _Req 10_
- [x] 9. End-to-end test with stubs for Transcribe and the specialist. _Req 2, 3_
- [x] 10. Wire into CDK (Step Functions, Lambdas, S3 event).
