# 04 Router and provisioning: requirements

1. WHEN a session is created and indexed, THE Router SHALL invoke the Profiler and store `gap_analysis`.
2. WHEN `gap_analysis` is written, THE SYSTEM SHALL start a Step Functions execution that runs the Technical, Behavioral, Experience Auditor and Company Researcher branches in parallel.
3. THE Behavioral branch SHALL wait for the Company Researcher's `company_brief` before it starts.
4. THE Router SHALL give each specialist a brief containing only: its relevant gap analysis fields, covered topics, difficulty, and mode.
5. WHEN a specialist branch finishes, THE SYSTEM SHALL set `tab_status[tab] = ready` and send a `tab_ready` WebSocket event to that user only.
6. IF a branch fails or times out, THEN THE SYSTEM SHALL set that tab's status to `failed`, allow a retry from the UI, and leave the other tabs unaffected.
7. THE Router SHALL never produce interview questions.
8. THE Router SHALL read `topic_coverage` before every assignment and pass covered topics to the specialist.
9. Every Router read and write SHALL be scoped to `user_id` and `session_id`.
10. `PATCH /sessions/{id}` SHALL change `mode` and take effect for the next card.
11. THE Router SHALL use the prompt in `agent-prompts.md` section 3.2 without changes.
