# 06 Voice answer loop: requirements

1. WHEN the user calls `POST /sessions/{id}/cards/{card_id}/answer`, THE SYSTEM SHALL accept recorded audio (webm or wav, max 3 minutes, max 10 MB) and store it at `{user_id}/audio/{session_id}/{card_id}/`.
2. THE SYSTEM SHALL start an Amazon Transcribe batch job and, when it completes, send the transcript to the card's owning specialist for evaluation.
3. WHEN evaluation returns, THE SYSTEM SHALL update the card `status`, `topic_coverage`, and (if present) append the follow-up card, then send an `evaluation_ready` event.
4. THE SYSTEM SHALL apply adaptive difficulty: two cleared cards in a row on a tab raise that tab's level, two failed cards lower it, clamped between basic and advanced. A `follow_up` outcome resets neither streak.
5. IN Learning mode, THE SYSTEM SHALL return feedback with the evaluation. IN Grill mode, THE SYSTEM SHALL store feedback with `feedback_deferred = true` and return only a neutral acknowledgement.
6. WHEN the user calls `POST /sessions/{id}/cards/{card_id}/hint` in Learning mode, THE SYSTEM SHALL return the card's hint and set `hint_used = true`.
7. IF the mode is Grill, THEN the hint endpoint SHALL return 409 and change nothing.
8. THE SYSTEM SHALL generate Polly audio for a card's `prompt_content` (and Learning-mode feedback) on request and cache it per card.
9. IF transcription fails or returns an empty transcript, THEN THE SYSTEM SHALL tell the user, keep the card `in_progress`, and let them re-record without losing the attempt record.
10. THE SYSTEM SHALL keep audio for 30 days and delete it sooner on user request.
11. WHEN the same answer is submitted twice, THE SYSTEM SHALL not double-count it in streaks or coverage.
