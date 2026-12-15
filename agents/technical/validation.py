"""Technical card validation: check each stored card against current docs, then keep, rewrite or replace it.

The model proposes a verdict and, sometimes, a rewritten card. Code decides what happens
(spec 6.2): only a real verdict about the card can replace it, a search problem leaves the
card as generated and marked unverified, and the card count never changes.

`validate_and_fill` does no I/O besides the model and the toolbox it is given, and it never
sees user_id or session_id. `apply_validation` is the pure merge that the ApplyValidation
step uses to write the result back.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from agents.shared import postchecks, validate
from agents.shared.specialist import _Rejected

PROMPT = (Path(__file__).parent / "validation_prompt.txt").read_text()

LOG_CAP = 200
MAX_CALLS_PER_TAB = 120
MAX_CHECKS_PER_SLOT = 3
REWRITE_VERDICTS = ("improvable", "outdated", "inaccurate")
REPLACE_VERDICTS = ("improper", "conflicting")
NEEDS_EVIDENCE = ("valid", "improvable", "outdated", "inaccurate", "conflicting")
ACTIONS = ("kept", "rewritten", "replaced", "backup_used", "backup_unverified", "kept_unverified")
CARD_KEYS = ("card_type", "difficulty", "prompt_content", "evaluation_criteria", "hint", "context_pointer")

CHECK_FORMAT = """REPLY FORMAT
Return one JSON object with exactly these keys and no others:
  "verdict": one of valid, improvable, outdated, inaccurate, improper, conflicting, unverifiable
  "issues": a list of short strings, empty when there are none
  "revised_card": null, or one card with exactly the keys card_type, difficulty, prompt_content,
    evaluation_criteria (3 to 5 strings), hint and context_pointer. Required when the verdict is improvable.
  "evidence": a list of {{"url": "", "published": "YYYY-MM-DD or null", "supports": "short claim"}}
Ask for at most {max_results} results per search."""

RETRY = "\n\nYour previous reply:\n{raw}\n\nIt was rejected for this reason:\n- {problem}\nDo not search again. Return only the corrected JSON object."

ONE_CARD_FORMAT = """REPLY FORMAT
Return one JSON object: {{"cards": [ one card ]}}.
The card has exactly these keys and no others:
  "card_type": "technical"
  "difficulty": "{difficulty}"
  "prompt_content": one speakable question, under 40 words
  "evaluation_criteria": a list of 3 to 5 short strings
  "hint": one string that points to the concept, never the answer
  "context_pointer": "{pointer}"
Write about {skill!r} only, from the chunk above. Do not repeat any of these questions:
{avoid}"""


@dataclass
class Settings:
    chunks: dict = field(default_factory=dict)  # chunk id -> text, as retrieved for this session
    covered_topics: list = field(default_factory=list)
    concurrency: int = 4
    max_attempts: int = 2
    max_searches: int = 3
    max_results: int = 5
    max_calls: int = MAX_CALLS_PER_TAB
    max_checks: int = MAX_CHECKS_PER_SLOT
    today: str = ""

    @classmethod
    def from_env(cls, env, **kw) -> "Settings":
        def num(name, default):
            try:
                return max(1, int(env.get(name, default)))
            except (TypeError, ValueError):
                return default
        return cls(
            concurrency=num("VALIDATION_CONCURRENCY", 4),
            max_attempts=num("VALIDATION_MAX_ATTEMPTS", 2),
            max_searches=num("VALIDATION_MAX_SEARCHES_PER_CARD", 3),
            max_results=num("VALIDATION_MAX_RESULTS", 5),
            **kw,
        )


@dataclass
class Checked:
    verdict: str  # a schema verdict, or "error" when the check could not be done
    reason: str = ""
    issues: list = field(default_factory=list)
    revised: dict | None = None
    evidence: list = field(default_factory=list)
    searches: int = 0

    @property
    def problem(self) -> bool:
        return self.verdict in ("error", "unverifiable")


class _CountingModel:
    """Counts model calls for the summary. Safe to share between threads."""

    def __init__(self, model):
        self._model, self.calls, self._lock = model, 0, threading.Lock()

    def _count(self):
        with self._lock:
            self.calls += 1

    def complete(self, system, user):
        self._count()
        return self._model.complete(system, user)

    def complete_with_tools(self, *args, **kw):
        self._count()
        return self._model.complete_with_tools(*args, **kw)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _url(u: str) -> str:
    return u.rstrip(".,;:")


def _content(card: dict) -> dict:
    return {"prompt_content": card["prompt_content"], "evaluation_criteria": list(card["evaluation_criteria"])}


def _plain(card: dict) -> dict:
    return {k: v for k, v in card.items() if k != "tab"}


class _Run:
    """One validation of one tab's cards."""

    def __init__(self, cards, backups, gap_analysis, toolbox, model, settings: Settings):
        self.s = settings
        self.model = _CountingModel(model)
        self.toolbox = toolbox
        self.cards = [_plain(c) for c in cards]
        self.gaps = [g for g in (gap_analysis or {}).get("critical_gaps") or [] if isinstance(g, dict) and g.get("skill")]
        self.pool = [_plain(b) for b in backups or []]
        self.lock = threading.Lock()
        self.calls_left = settings.max_calls
        self.budget_hit = False
        self.searches = 0
        self.prompts = {i: c["prompt_content"] for i, c in enumerate(self.cards)}  # the question now in each slot
        self.claimed: set[str] = set()  # skills already used by a replacement
        self.chunk_ids = set(settings.chunks)
        from agents.technical.agent import TechnicalSpecialist  # late: agent.py imports this module
        self.writer = TechnicalSpecialist(self.model)
        self.system = PROMPT.replace("{today}", settings.today or datetime.now(timezone.utc).date().isoformat()).replace(
            "{max_searches}", str(settings.max_searches)
        )

    # budget
    def _take(self, n: int) -> int:
        with self.lock:
            got = max(0, min(n, self.calls_left))
            self.calls_left -= got
            if got < n:
                self.budget_hit = True
            return got

    def _give_back(self, n: int, used: int) -> None:
        with self.lock:
            self.calls_left += n - used
            self.searches += used

    # CHECK
    def _parse(self, raw: str):
        try:
            return validate.validate("card_validation", validate.parse_json(raw)), None
        except validate.SchemaError as exc:
            return None, str(exc)

    def check(self, card: dict) -> Checked:
        """One CHECK of one card: up to max_searches searches, then a verdict."""
        allowed = self._take(self.s.max_searches)
        if allowed == 0:
            return Checked("error", "the search budget for this tab is spent")
        shown = {k: card[k] for k in CARD_KEYS}
        user = "CARD\n" + json.dumps(shown, indent=2) + "\n\n" + CHECK_FORMAT.format(max_results=self.s.max_results)
        try:
            run = self.model.complete_with_tools(
                self.system, user, self.toolbox, max_turns=allowed + 3, max_tool_calls=allowed
            )
        except Exception as exc:
            self._give_back(allowed, 0)
            return Checked("error", f"the check failed ({type(exc).__name__})")
        used = len(run.calls)
        self._give_back(allowed, used)
        if run.error or run.text is None:
            why = run.error or ("the tool limit was reached" if run.exhausted else "the model gave no answer")
            return Checked("error", why, searches=used)
        if run.calls and all(c["status"] == "error" for c in run.calls):
            return Checked("error", "web search failed", searches=used)
        seen = {_url(u) for c in run.calls for u in c["urls"]}
        reply, problem = self._parse(run.text)
        if reply is None:
            try:
                raw = self.model.complete(self.system, user + RETRY.format(raw=run.text[:4000], problem=problem))
            except Exception as exc:
                return Checked("error", f"the check failed ({type(exc).__name__})", searches=used)
            reply, problem = self._parse(raw)
            if reply is None:
                return Checked("error", "the model's reply was not valid twice", searches=used)
        return self._judge(reply, seen, used)

    @staticmethod
    def _judge(reply: dict, seen: set, used: int) -> Checked:
        verdict = reply["verdict"]
        issues = list(reply["issues"])
        evidence = [
            {"url": e["url"], "published": e["published"]} for e in reply["evidence"] if _url(e["url"]) in seen
        ]
        dropped = len(reply["evidence"]) - len(evidence)
        if dropped:
            issues.append(f"{dropped} source link(s) were not in the search results and were removed")
        if verdict in NEEDS_EVIDENCE and not evidence:
            return Checked("unverifiable", "no source from the search backs this verdict", issues, searches=used)
        if verdict == "unverifiable":
            return Checked("unverifiable", "no source confirms or refutes it", issues, searches=used)
        return Checked(verdict, "", issues, reply["revised_card"], evidence, used)

    # candidates
    def _others(self, slot: int) -> list[str]:
        with self.lock:
            return [p for i, p in self.prompts.items() if i != slot]

    def _is_duplicate(self, slot: int, prompt: str) -> bool:
        others = self._others(slot)
        key = postchecks.normalise(prompt)
        return any(postchecks.normalise(o) == key for o in others) or bool(postchecks.covered_overlap(prompt, others))

    def _shape(self, original: dict, new: dict, validation: str, sources: list, pointer: str | None = None) -> dict:
        return {
            **{k: new[k] for k in CARD_KEYS},
            "card_id": original["card_id"],
            "card_type": original["card_type"],
            "context_pointer": pointer or new["context_pointer"],
            "hint_used": False,
            "status": "not_started",
            "parent_card_id": None,
            "validation": validation,
            "sources": sources,
        }

    def _problems(self, slot: int, original: dict, new: dict, *, same_difficulty=True, extra_ids=()) -> list[str]:
        try:
            validate.validate("flashcard", {**new, "card_id": "x", "hint_used": False, "status": "not_started", "parent_card_id": None})
        except validate.SchemaError as exc:
            return [str(exc)]
        errors = postchecks.check_card(
            new,
            card_type="technical",
            chunk_ids=self.chunk_ids | set(extra_ids),
            difficulty=original["difficulty"] if same_difficulty else None,
            covered_topics=list(self.s.covered_topics),
        )
        if self._is_duplicate(slot, new["prompt_content"]):
            errors.append("repeats a question already in the tab")
        if not errors and self.writer._blocked([new], {}):
            errors.append("blocked by the content check")
        return errors

    def _rewrite(self, slot: int, card: dict, chk: Checked) -> dict | None:
        """The model's revision as a card, or None when it does not pass the checks."""
        if not chk.revised:
            return None
        new = {**chk.revised, "card_type": card["card_type"], "difficulty": card["difficulty"],
               "context_pointer": card["context_pointer"]}
        if self._problems(slot, card, new, extra_ids={card["context_pointer"]}):
            return None
        return self._shape(card, new, "revised", chk.evidence)

    def _skills(self, slot: int, card: dict, tried: list) -> list[dict]:
        own = [g for g in self.gaps if postchecks.covered_overlap(card["prompt_content"], [g["skill"]])][:1]
        ordered = own + [g for g in self.gaps if g not in own]
        with self.lock:
            taken = set(self.claimed)
        return [
            g for g in ordered
            if g["skill"] not in tried
            and g["skill"] not in taken
            and not postchecks.covered_overlap(g["skill"], list(self.s.covered_topics))
            and g.get("source") in self.s.chunks
        ]

    def _generate(self, slot: int, card: dict, gap: dict) -> dict | None:
        """One new card for `gap`, or None. The context pointer is set by code from the gap."""
        pointer = gap["source"]
        chunk = {pointer: self.s.chunks[pointer]}
        avoid = [card["prompt_content"], *self._others(slot)]
        brief = {"critical_gaps": [gap], "covered_topics": list(self.s.covered_topics), "difficulty": card["difficulty"]}
        user = self.writer.render_generation(brief, chunk) + "\n\n" + ONE_CARD_FORMAT.format(
            difficulty=card["difficulty"], pointer=pointer, skill=gap["skill"], avoid="\n".join(f"- {a}" for a in avoid)
        )
        fill = self.writer._fill_generated(card["difficulty"])

        def check(raw: str) -> dict:
            def with_pointer(payload):
                payload = fill(payload)
                if isinstance(payload.get("cards"), list):
                    payload["cards"] = [{**c, "context_pointer": pointer} if isinstance(c, dict) else c for c in payload["cards"]]
                return payload
            payload = self.writer._parse(raw, "cards", fill=with_pointer)
            if len(payload["cards"]) != 1:
                raise _Rejected(["return exactly one card"])
            new = payload["cards"][0]
            problems = self._problems(slot, card, new)
            if problems:
                raise _Rejected(problems)
            return new

        try:
            return self.writer._ask(user, check)
        except Exception:  # SpecialistError, or a model or guardrail failure: this attempt just fails
            return None

    # one slot
    def _entry(self, slot: int, card: dict, action: str, chk: Checked, after: dict, reason: str, **extra) -> dict:
        return {
            "at": _now(),
            "tab": "technical",
            "slot": slot + 1,
            "card_id_before": card["card_id"],
            "card_id_after": after["card_id"],
            "action": action,
            "verdict": chk.verdict,
            "attempt": 0,
            "reason": reason,
            "issues": list(chk.issues),
            "before": _content(card),
            "after": _content(after),
            "sources": list(after.get("sources") or []),
            "searches": chk.searches,
            "duration_ms": 0,
            **extra,
        }

    def _unverified(self, slot: int, card: dict, chk: Checked) -> tuple[dict, dict]:
        kept = {**card, "validation": "unverified", "sources": []}
        return kept, self._entry(slot, card, "kept_unverified", chk, kept, f"Could not check this card: {chk.reason or 'no verdict'}.")

    def _do_slot(self, slot: int) -> tuple[dict, dict]:
        card = self.cards[slot]
        chk = self.check(card)
        searches = chk.searches
        if chk.problem:
            return self._unverified(slot, card, chk)
        if chk.verdict == "valid":
            kept = {**card, "validation": "valid", "sources": chk.evidence}
            return kept, self._entry(slot, card, "kept", chk, kept, "Checked against current sources and left as it was.")
        if chk.verdict in REWRITE_VERDICTS:
            new = self._rewrite(slot, card, chk)
            if new:
                why = "Updated to match current practice." if chk.verdict != "improvable" else "Reworded to be clearer."
                return new, self._entry(slot, card, "rewritten", chk, new, why)
            if chk.verdict == "improvable":
                chk.issues.append("the suggested rewrite did not pass the card checks")
                kept = {**card, "validation": "valid", "sources": chk.evidence}
                return kept, self._entry(slot, card, "kept", chk, kept, "Correct as written. The suggested rewrite failed the card checks.")
        return self._replace(slot, card, chk, searches)

    def _replace(self, slot: int, card: dict, chk: Checked, searches: int) -> tuple[dict, dict]:
        tried: list[str] = []
        attempts = 0
        checks = 1
        notes = list(chk.issues)
        for attempt in range(1, self.s.max_attempts + 1):
            if checks >= self.s.max_checks:
                break
            gaps = self._skills(slot, card, tried)
            if not gaps:
                break
            gap = gaps[0]
            tried.append(gap["skill"])
            attempts = attempt
            new = self._generate(slot, card, gap)
            if new is None:
                notes.append(f"attempt {attempt}: no card passed the checks for {gap['skill']}")
                continue
            checks += 1
            second = self.check(new)
            searches += second.searches
            if second.verdict == "valid":
                with self.lock:
                    self.claimed.add(gap["skill"])
                    self.prompts[slot] = new["prompt_content"]
                final = self._shape(card, new, "replaced", second.evidence, pointer=gap["source"])
                entry = self._entry(slot, card, "replaced", chk, final, f"Replaced with a question on {gap['skill']}.",
                                    subtopic=gap["skill"])
                entry.update(attempt=attempt, searches=searches, issues=notes)
                return final, entry
            notes.append(f"attempt {attempt}: {second.reason or second.verdict}")
        return self._backup(slot, card, chk, searches, attempts, notes, tried)

    def _next_backup(self, slot: int) -> dict | None:
        with self.lock:
            while self.pool:
                cand = self.pool.pop(0)
                if not any(
                    postchecks.normalise(cand["prompt_content"]) == postchecks.normalise(p)
                    or postchecks.covered_overlap(cand["prompt_content"], [p])
                    for i, p in self.prompts.items() if i != slot
                ):
                    return cand
        return None

    def _backup(self, slot: int, card: dict, chk: Checked, searches: int, attempts: int, notes: list, tried: list) -> tuple[dict, dict]:
        cand = self._next_backup(slot)
        extra = {}
        if cand is not None:
            pointer = cand["context_pointer"]
            if self._problems(slot, card, cand, same_difficulty=False, extra_ids={pointer}):
                cand = None
        if cand is not None:
            second = self.check(cand)
            searches += second.searches
            good = second.verdict == "valid"
            final = self._shape(card, cand, "backup" if good else "unverified", second.evidence if good else [])
            action = "backup_used" if good else "backup_unverified"
            why = "Used a reserve card." if good else "Used a reserve card that could not be confirmed."
        else:
            gaps = self._skills(slot, card, tried)
            new = self._generate(slot, card, gaps[0]) if gaps else None
            if new is None:
                chk2 = Checked(chk.verdict, "no replacement or reserve card was available", chk.issues, searches=searches)
                kept, entry = self._unverified(slot, card, chk2)
                entry["issues"] = notes
                entry["attempt"] = attempts
                return kept, entry
            with self.lock:
                self.claimed.add(gaps[0]["skill"])
            final = self._shape(card, new, "unverified", [], pointer=gaps[0]["source"])
            action, why = "backup_unverified", "The reserve pool was empty, so one new card was written without a check."
            extra["subtopic"] = gaps[0]["skill"]
        with self.lock:
            self.prompts[slot] = final["prompt_content"]
        entry = self._entry(slot, card, action, chk, final, why, **extra)
        entry.update(attempt=attempts, searches=searches, issues=notes)
        return final, entry

    def slot(self, slot: int) -> tuple[dict, dict | None]:
        card = self.cards[slot]
        if card.get("status") != "not_started" or card.get("parent_card_id") is not None:
            return card, None
        started = time.monotonic()
        try:
            final, entry = self._do_slot(slot)
        except Exception as exc:
            final, entry = self._unverified(slot, card, Checked("error", f"unexpected error ({type(exc).__name__})"))
        entry["duration_ms"] = int((time.monotonic() - started) * 1000)
        return final, entry

    def run(self) -> dict:
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=max(1, self.s.concurrency)) as pool:
            results = list(pool.map(self.slot, range(len(self.cards))))
        final = [r[0] for r in results]
        log = [r[1] for r in results if r[1] is not None][-LOG_CAP:]
        counts = {a: sum(1 for e in log if e["action"] == a) for a in ACTIONS}
        summary = {
            "actions": counts,
            "searches": self.searches,
            "model_calls": self.model.calls,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "budget_hit": self.budget_hit,
        }
        return {"cards": final, "metadata": {"validation": summary}, "validation_log": log}


def validate_and_fill(cards, backups, gap_analysis, toolbox, model, settings: Settings) -> dict:
    """Check every `not_started` card and return the final set, same length and order.

    Returns {"cards", "metadata": {"validation": summary}, "validation_log"}. Cards that were
    already answered pass through untouched. Never raises for a model or tool problem.
    """
    return _Run(cards, backups, gap_analysis, toolbox, model, settings).run()


def apply_validation(session: dict, result: dict) -> dict:
    """Merge a validation result into a session row, without writing anything.

    Only Technical cards that are still `not_started` take their new version, and card ids and
    order stay. Log entries are kept for the cards that were applied. Returns the new
    `flashcards`, the new `validation_log` map (this tab's list capped at 200, newest last),
    and the ids applied and skipped.
    """
    new = {c["card_id"]: c for c in result.get("cards", [])}
    flashcards, applied, skipped = [], [], []
    for card in session.get("flashcards", []):
        repl = new.get(card.get("card_id"))
        if card.get("tab") != "technical" or repl is None:
            flashcards.append(card)
        elif card.get("status") == "not_started" and card.get("parent_card_id") is None and not card.get("hint_used"):
            flashcards.append({**_plain(repl), "card_id": card["card_id"], "tab": "technical"})
            applied.append(card["card_id"])
        else:
            flashcards.append(card)
            skipped.append(card["card_id"])
    entries = [e for e in result.get("validation_log", []) if e.get("card_id_before") in applied]
    log = dict(session.get("validation_log") or {})
    log["technical"] = (list(log.get("technical") or []) + entries)[-LOG_CAP:]
    return {"flashcards": flashcards, "validation_log": log, "applied": applied, "skipped": skipped}
