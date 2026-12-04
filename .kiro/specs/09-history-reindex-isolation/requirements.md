# 09 History, re-index refresh, isolation: requirements

## Session history

1. WHEN the user calls `GET /sessions`, THE SYSTEM SHALL return their sessions ordered by `last_active_at` descending, using the GSI.
2. WHEN the user selects a past session, THE SYSTEM SHALL reload its full state (cards, difficulty, streaks, mode, tab status) and continue from where they left off.
3. `last_active_at` SHALL update on every answer, hint and mode change.

## Re-index refresh

4. WHEN a `reindex_ready` event arrives for a user with open sessions, THE Router SHALL ask the user whether to refresh them.
5. WHEN the user accepts, THE SYSTEM SHALL switch the session's `index_version` to the new version; WHEN they decline, it SHALL leave it unchanged and ask again at the next session open.
6. Cards already generated SHALL remain; only new retrievals use the new version.

## Deletion and guardrails

7. WHEN the user requests deletion, THE SYSTEM SHALL delete their `UserProfile`, `SessionState`, `GradingHistory` rows, S3 objects (resumes, JDs, audio, TTS), Knowledge Base chunks, and WebSocket connections, then confirm completion.
8. THE SYSTEM SHALL apply Bedrock Guardrails to specialist and grading outputs to block fabricated experience claims and inappropriate content, and log blocked outputs without their text.
9. IF a guardrail blocks an output, THEN THE SYSTEM SHALL retry once and otherwise mark the tab or card `failed`.

## Tenant isolation tests

10. THE test suite SHALL include tests that, for every API route, every state helper and the retrieval helper, user A cannot read, write or delete user B's data.
11. THE tests SHALL cover: wrong `user_id` in path or body, a forged `session_id`, retrieval with another user's chunk id as `context_pointer`, and a WebSocket event for another user's session.
12. THE build SHALL fail if any data access function lacks a required `user_id` parameter (lint or test).
