# 05 Experience Auditor and Shared Specialist Contract: requirements

1. THE SYSTEM SHALL define JSON schemas for Flashcard and Evaluation Result in `agents/shared/schemas/` exactly matching `tech.md` 2.2 and 2.3.
2. THE SYSTEM SHALL provide one shared module that holds the Shared Specialist Contract text (`agent-prompts.md` 3.3) and composes it with each specialist's own prompt.
3. WHEN the Router sends a brief, THE Experience Auditor SHALL return 8-12 valid cards of `card_type = experience` at the brief's difficulty.
4. EACH card SHALL have 3-5 `evaluation_criteria`, one `hint`, a `prompt_content` under 40 words, and a `context_pointer` to the exact resume chunk id.
5. THE Experience Auditor SHALL NOT produce a card whose topic is in the brief's covered topics.
6. WHEN given a card and a transcript, THE Experience Auditor SHALL return a valid Evaluation Result with `outcome` of `cleared`, `failed` or `follow_up`.
7. WHEN `outcome = follow_up`, THE result SHALL include a `follow_up_card` with `parent_card_id` set to the evaluated card.
8. IN Learning mode, feedback SHALL be 2-3 sentences. IN Grill mode, feedback SHALL be written with `feedback_deferred = true`.
9. THE SYSTEM SHALL reject and retry once any output that fails schema validation, a word-count check, or a `context_pointer` existence check.
10. THE Experience Auditor SHALL use the prompt in `agent-prompts.md` section 3.6 without changes.
