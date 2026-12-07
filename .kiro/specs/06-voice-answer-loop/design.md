# 06 Voice answer loop: design

Code: `services/voice/`, `services/api/` handlers, shared pieces in `agents/shared/`.

## Flow

1. `answer` handler validates ownership of `session_id`/`card_id`, returns a presigned PUT (or accepts multipart) and writes an `attempt_id`.
2. S3 event starts Step Functions `EvaluateAnswer`: `StartTranscriptionJob` -> poll or EventBridge completion -> `LoadCard` -> `Evaluate` (owning specialist via AgentCore) -> `ApplyResult` -> `Notify`.
3. `ApplyResult` is a single Lambda that: validates the result, updates the card, applies the difficulty rule from `difficulty.py`, updates `streak`, merges `topics_covered`, appends any follow-up card. It uses a conditional write on `attempt_id` for idempotency.

## Where each rule lives

| Rule | Location |
| --- | --- |
| Difficulty and streaks | `difficulty.py` (code) |
| Hint gating and `hint_used` | hint handler (code), checks `mode` |
| Feedback withholding in Grill | API response builder (code); the evaluate agent also sets `feedback_deferred` |
| Topic coverage merge | `ApplyResult` |

The API response builder is the single place that decides what the client sees, so Grill feedback cannot leak through an extra field.

## Transcribe and Polly

- Language `en-US` fixed in v1. Output transcript to the user's S3 prefix.
- Polly neural voice from `UserProfile.preferences.voice`, default `Joanna`. Audio cached at `{user_id}/tts/{session_id}/{card_id}.mp3`.
- Streams (live voice) are out of scope for v1.

## Failure handling

Transcribe failure or empty text sets attempt `failed_transcription`, leaves the card `in_progress`, and sends `evaluation_failed` to the client. Evaluation validation failure retries once, then marks the attempt `failed_evaluation` for manual retry.

## Tests

Unit tests for `ApplyResult` (streak table, idempotency, follow-up append, coverage), hint handler in both modes, response builder in Grill mode (no feedback fields), and a state-machine test with stubbed Transcribe and evaluator.
