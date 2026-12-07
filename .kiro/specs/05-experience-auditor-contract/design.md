# 05 Experience Auditor and Shared Specialist Contract: design

## Shared specialist base (`agents/shared/specialist.py`)

All four card specialists reuse one base so they behave the same:

```
class Specialist:
    card_type: str
    own_prompt: str            # from agents/<name>/prompt.txt
    def generate_cards(brief) -> list[Flashcard]
    def evaluate(card, transcript, mode) -> EvaluationResult
```

- System prompt = `own_prompt` + `contract.txt` (3.3). Both files are copied verbatim from steering; a test compares them.
- Two model calls, two output schemas: generation returns `{"cards": [...]}`, evaluation returns an Evaluation Result.
- Post-checks in code, not in the prompt: schema, 3-5 criteria, prompt under 40 words, `card_type` matches, `context_pointer` resolves to a retrieved chunk, no covered topic overlap (normalised keyword match against `topic_coverage`).
- One retry with the error list appended; a second failure raises and the state machine marks the tab `failed`.
- Card ids are assigned by code (`exp-0001` ...), not by the model, to avoid collisions.
- `feedback_deferred` is forced by code from `mode`, so a model slip cannot leak Grill feedback.

## Experience Auditor (`agents/experience_auditor/`)

Tools: `retrieve_resume(query)` bound to invocation context. Input brief: `verification_points`, covered topics, difficulty, mode. Each verification point yields one or two cards; the remainder are drawn from the top resume bullets by chunk order.

## Schemas

Flashcard enums as in `tech.md`. Evaluation Result adds `topics_covered[]` and `feedback_deferred`. `score` is 0-100. Transcript is stored beside the evaluation in `SessionState` (see decision 4 in the spec index).

## Tests

Contract text equality test, schema tests, post-check unit tests with hand-written bad outputs, and fixture runs for generation and for three answer qualities (strong, partial, weak) that expect `cleared`, `follow_up`, `failed`.
