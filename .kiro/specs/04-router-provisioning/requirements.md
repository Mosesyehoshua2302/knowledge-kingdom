# 04 Router and provisioning: requirements

1. WHEN a session's JD is indexed, THE indexer SHALL start the `ProvisionSession` Step Functions execution, and the state machine SHALL invoke the Profiler, which stores `gap_analysis`. (Built this way instead of the Router calling the Profiler; the Router builds the briefs. The indexer start is behind the `provision_on_index` CDK context flag.)
2. WHEN `gap_analysis` is written, THE same execution SHALL run the Technical, Behavioral, Experience Auditor and Company Researcher branches in parallel.
3. THE Behavioral branch SHALL wait for the Company Researcher's `company_brief` before it starts.
4. THE Router SHALL give each specialist a brief containing only: its relevant gap analysis fields, covered topics, difficulty, and mode.
5. WHEN a specialist branch finishes, THE SYSTEM SHALL set `tab_status[tab] = ready` and send a `tab_ready` WebSocket event to that user only.
6. IF a branch fails or times out, THEN THE SYSTEM SHALL set that tab's status to `failed`, allow a retry from the UI, and leave the other tabs unaffected. Provisioning SHALL be idempotent per tab: re-running it adds no cards to a ready tab and rebuilds only failed tabs. The retry is the internal function `provisioning.retry.retry_tab`; a public route for the UI needs approval because `tech.md` 2.4 is fixed.
7. THE Router SHALL never produce interview questions.
8. THE Router SHALL read `topic_coverage` before every assignment and pass covered topics to the specialist.
9. Every Router read and write SHALL be scoped to `user_id` and `session_id`.
10. `PATCH /sessions/{id}` SHALL change `mode` and take effect for the next card.
11. THE Router SHALL use the prompt in `agent-prompts.md` section 3.2 without changes.
