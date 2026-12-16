"""Checks that run after schema validation and before anything is returned or written.

Each function returns a list of plain-English problems. An empty list means the
output passed. The specialist base class sends the list back to the model for
one retry and raises if the second try fails too.
"""
import re

MAX_PROMPT_WORDS = 39  # "under 40 words"
MIN_CRITERIA, MAX_CRITERIA = 3, 5
MIN_CARDS, MAX_CARDS = 8, 12
LEARNING_SENTENCES = (2, 3)

_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def word_count(text: str) -> int:
    return len(text.split())


def normalise(text: str) -> str:
    """Lowercase, split on anything that is not a letter or digit, drop a plural 's'."""
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in _WORD.findall(text.lower())]
    return " ".join(words)


def covered_overlap(prompt_content: str, covered_topics: list[str]) -> list[str]:
    """Covered topics whose words all appear in the question (normalised keyword match)."""
    words = set(normalise(prompt_content).split())
    hits = []
    for topic in covered_topics:
        topic_words = normalise(str(topic)).split()
        if topic_words and all(w in words for w in topic_words):
            hits.append(str(topic))
    return hits


def check_card(
    card: dict,
    *,
    card_type: str,
    chunk_ids: set[str] | frozenset[str],
    difficulty: str | None = None,
    covered_topics: list[str] | None = None,
    where: str = "card",
) -> list[str]:
    """Problems with one schema-valid card."""
    errors = []
    if card["card_type"] != card_type:
        errors.append(f"{where}: card_type is {card['card_type']!r}, must be {card_type!r}")
    if difficulty is not None and card["difficulty"] != difficulty:
        errors.append(f"{where}: difficulty is {card['difficulty']!r}, the brief asks for {difficulty!r}")
    words = word_count(card["prompt_content"])
    if words > MAX_PROMPT_WORDS:
        errors.append(f"{where}: prompt_content has {words} words, it must be under 40")
    n = len(card["evaluation_criteria"])
    if not MIN_CRITERIA <= n <= MAX_CRITERIA:
        errors.append(f"{where}: {n} evaluation_criteria, it must be 3 to 5")
    if card["context_pointer"] not in chunk_ids:
        errors.append(f"{where}: context_pointer {card['context_pointer']!r} is not a chunk id you retrieved")
    for topic in covered_overlap(card["prompt_content"], covered_topics or []):
        errors.append(f"{where}: the question repeats the covered topic {topic!r}")
    return errors


def check_cards(cards: list[dict], *, count: int | None = None, prior_prompts=(), **kwargs) -> list[str]:
    """With `count` the list must hold exactly that many cards (the brief's card_count) and 8 to 12 does not apply.
    `prior_prompts` are questions already made in earlier batches; repeating one is an error.
    """
    errors = []
    if count is not None:
        if len(cards) != count:
            errors.append(f"{len(cards)} cards returned, it must be exactly {count}")
    elif not MIN_CARDS <= len(cards) <= MAX_CARDS:
        errors.append(f"{len(cards)} cards returned, it must be 8 to 12")
    seen = {normalise(p) for p in prior_prompts}
    for i, card in enumerate(cards):
        errors += check_card(card, where=f"cards/{i}", **kwargs)
        key = normalise(card["prompt_content"])
        if key in seen:
            errors.append(f"cards/{i}: repeats an earlier question")
        seen.add(key)
    return errors


def sentence_count(text: str) -> int:
    return len([s for s in _SENTENCE_END.split(text.strip()) if s.strip()])


def check_evaluation(
    result: dict,
    card: dict,
    mode: str,
    *,
    chunk_ids: set[str] | frozenset[str],
) -> list[str]:
    """Problems with one schema-valid evaluation of `card`."""
    errors = []
    if result["card_id"] != card["card_id"]:
        errors.append(f"card_id is {result['card_id']!r}, it must be {card['card_id']!r}")
    allowed = {normalise(c) for c in card["evaluation_criteria"]}
    met, missed = result["criteria_met"], result["criteria_missed"]
    for name, items in (("criteria_met", met), ("criteria_missed", missed)):
        for item in items:
            if normalise(item) not in allowed:
                errors.append(f"{name}: {item!r} is not one of the card's evaluation_criteria (copy them exactly)")
    if {normalise(c) for c in met} & {normalise(c) for c in missed}:
        errors.append("a criterion is listed as both met and missed")
    outcome = result["outcome"]
    if outcome == "cleared" and len(met) <= len(missed):
        errors.append("outcome is cleared but fewer than half of the criteria are met")
    if outcome == "failed" and len(missed) <= len(met):
        errors.append("outcome is failed but fewer than half of the criteria are missed")
    follow = result["follow_up_card"]
    if follow is not None:
        if follow["parent_card_id"] != card["card_id"]:
            errors.append(f"follow_up_card.parent_card_id is {follow['parent_card_id']!r}, it must be {card['card_id']!r}")
        errors += check_card(
            follow,
            card_type=card["card_type"],
            chunk_ids=set(chunk_ids) | {card["context_pointer"]},
            where="follow_up_card",
        )
    if mode == "learning":
        n = sentence_count(result["feedback"])
        if not LEARNING_SENTENCES[0] <= n <= LEARNING_SENTENCES[1]:
            errors.append(f"feedback has {n} sentences, Learning mode needs 2 to 3")
    return errors
