"""Spec 10 tasks 5 and 6: card_count and focus topics in the post-checks, the REPLY FORMAT and retrieval."""
import json

import pytest

from agents.behavioral import agent as behavioral
from agents.behavioral.tools import BehavioralTools
from agents.experience_auditor import agent as experience
from agents.experience_auditor.tools import Context as ExpContext
from agents.experience_auditor.tools import ExperienceTools
from agents.shared import postchecks, retrieval
from agents.shared.jd_tools import Context, JDTools
from agents.shared.specialist import SpecialistError, card_count, trim_chunks
from agents.shared.specialist import Specialist
from agents.technical import agent as technical

USER, SESSION = "user-a", "s1"
CHUNKS = {f"resume:v1:experience:0:bullet:{i}": f"Bullet {i}" for i in range(12)}
BRIEF = {"verification_points": [], "covered_topics": [], "difficulty": "intermediate", "mode": "learning"}


def card(n=1, **over):
    base = {
        "card_id": f"x-{n}",
        "card_type": "experience",
        "difficulty": "intermediate",
        "prompt_content": f"Walk me through how you handled part {n} of the settlement migration.",
        "evaluation_criteria": ["Own role", "Key decision", "Measured impact"],
        "hint": "Think about what you personally decided.",
        "hint_used": False,
        "context_pointer": f"resume:v1:experience:0:bullet:{n % 12}",
        "status": "not_started",
        "parent_card_id": None,
    }
    return {**base, **over}


class Auditor(Specialist):
    card_type = "experience"
    id_prefix = "exp"
    own_prompt = "OWN PROMPT"


class Model:
    def __init__(self, *answers):
        self.answers = [a if isinstance(a, str) else json.dumps(a) for a in answers]
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        return self.answers.pop(0)


def cards(n):
    return {"cards": [card(n=i) for i in range(n)]}


def checks(n, **kw):
    return postchecks.check_cards(
        [card(n=i) for i in range(n)], card_type="experience", chunk_ids=set(CHUNKS), difficulty="intermediate", **kw
    )


# Post-checks


@pytest.mark.parametrize("n", [4, 10, 24])
def test_exact_count_passes(n):
    assert checks(n, count=n) == []


def test_count_set_skips_the_8_to_12_range():
    assert checks(4, count=4) == []
    assert checks(13, count=13) == []
    assert any("exactly 10" in e for e in checks(9, count=10))


def test_no_count_keeps_8_to_12():
    assert checks(8) == [] and checks(12) == []
    assert any("8 to 12" in e for e in checks(7))
    assert any("8 to 12" in e for e in checks(13))


def test_prior_prompts_count_as_repeats():
    prior = [card(n=2)["prompt_content"].upper()]
    errors = checks(8, prior_prompts=prior)
    assert errors == ["cards/2: repeats an earlier question"]


# Generation


@pytest.mark.parametrize("n", [4, 10, 24])
def test_generate_returns_exactly_the_brief_count(n):
    model = Model(cards(n))
    out = Auditor(model).generate_cards({**BRIEF, "card_count": n}, CHUNKS)
    assert len(out) == n and len(model.calls) == 1
    assert [c["card_id"] for c in out] == [f"exp-{i:04d}" for i in range(1, n + 1)]
    assert f"with exactly {n} cards" in model.calls[0][1]
    assert "8 to 12" not in model.calls[0][1]


def test_wrong_count_is_retried_once_then_raises():
    model = Model(cards(9), cards(10))
    assert len(Auditor(model).generate_cards({**BRIEF, "card_count": 10}, CHUNKS)) == 10
    assert "exactly 10" in model.calls[1][1]

    model = Model(cards(9), cards(11))
    with pytest.raises(SpecialistError):
        Auditor(model).generate_cards({**BRIEF, "card_count": 10}, CHUNKS)
    assert len(model.calls) == 2


def test_no_count_keeps_the_old_reply_format():
    model = Model(cards(8))
    Auditor(model).generate_cards(BRIEF, CHUNKS)
    user = model.calls[0][1]
    assert "with 8 to 12 cards" in user
    assert "Build the cards around these topics first" not in user


def test_focus_labels_are_in_the_reply_format():
    brief = {**BRIEF, "card_count": 8, "focus_topics": [{"label": "Kafka", "sources": []}, {"label": "Go", "sources": []}]}
    model = Model(cards(8))
    Auditor(model).generate_cards(brief, CHUNKS)
    fmt = model.calls[0][1].split("REPLY FORMAT", 1)[1]
    assert "Build the cards around these topics first, and use other topics only if they run out: Kafka; Go" in fmt


@pytest.mark.parametrize("bad", [0, 25, -1, "10", 4.5, True])
def test_card_count_must_be_a_whole_number_from_1_to_24(bad):
    with pytest.raises(ValueError):
        card_count({"card_count": bad})
    assert card_count({}) is None and card_count({"card_count": 24}) == 24


class Backups(Auditor):
    backup_count = 2

    def format_notes(self):
        return "BACKUP NOTE"


def test_backups_are_unchanged_by_the_count():
    raw = {**cards(4), "backup_cards": [card(n=i, prompt_content=f"Reserve question number {i}?") for i in range(3)]}
    model = Model(raw)
    main, backups = Backups(model).generate_with_backups({**BRIEF, "card_count": 4}, CHUNKS)
    assert len(main) == 4
    assert [b["card_id"] for b in backups] == ["exp-b01", "exp-b02"]
    assert "BACKUP NOTE" in model.calls[0][1]


# Retrieval


def test_filter_can_name_one_chunk():
    flt = retrieval.build_filter("user-a", 1, "s1", "jd", chunk_id="jd:s1:requirements:3")
    assert flt["andAll"][-1] == {"equals": {"key": "chunk_id", "value": "jd:s1:requirements:3"}}
    assert flt["andAll"][0] == {"equals": {"key": "user_id", "value": "user-a"}}
    with pytest.raises(ValueError):
        retrieval.build_filter("user-a", 1, chunk_id=" ")


def test_retrieve_chunk_sends_the_chunk_filter(monkeypatch):
    sent = []

    class KB:
        def retrieve(self, **kw):
            sent.append(kw)
            meta = {"user_id": "user-a", "version": 2, "chunk_id": "resume:v2:skills:0"}
            return {"retrievalResults": [{"content": {"text": "Go"}, "metadata": meta}]}

    monkeypatch.setattr(retrieval, "_client", lambda: KB())
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    out = retrieval.retrieve_chunk("user-a", 2, "resume:v2:skills:0", source_type="resume")
    assert [c["chunk_id"] for c in out] == ["resume:v2:skills:0"]
    cfg = sent[0]["retrievalConfiguration"]["vectorSearchConfiguration"]
    assert cfg["numberOfResults"] == 1
    assert {"equals": {"key": "chunk_id", "value": "resume:v2:skills:0"}} in cfg["filter"]["andAll"]


class Retriever:
    """Records every call. Label and general queries return 40 filler chunks, so the cut has to choose."""

    def __init__(self, prefix):
        self.prefix = prefix
        self.calls = []

    def __call__(self, user_id, version, query, **kw):
        self.calls.append((query, kw.get("chunk_id")))
        if kw.get("chunk_id"):
            if kw["chunk_id"].endswith("missing"):
                return []
            return [{"chunk_id": kw["chunk_id"], "text": "SOURCE"}]
        return [{"chunk_id": f"{self.prefix}:a:{i}", "text": "filler"} for i in range(40)]


FOCUS = [
    {"label": "Kafka", "sources": ["jd:s1:requirements:9", "jd:s1:missing"]},
    {"label": "Leadership", "sources": ["jd:s1:requirements:9"]},
]


@pytest.mark.parametrize("tab", ["technical", "behavioral"])
def test_jd_tabs_query_focus_labels_first_and_keep_sources(tab):
    r = Retriever("jd:s1")
    brief = {"critical_gaps": [{"skill": "Go"}], "competencies": [{"name": "Ownership"}], "focus_topics": FOCUS}
    if tab == "technical":
        chunks = technical._gather(JDTools(Context(USER, SESSION), r), brief)
        rest = ["Go", "requirements", "responsibilities"]
    else:
        chunks = behavioral._gather(BehavioralTools(Context(USER, SESSION), brief, r), ["Ownership"], brief)
        rest = ["Ownership", "responsibilities", "requirements"]
    assert [q for q, _ in r.calls] == ["Kafka", "Leadership", "jd:s1:requirements:9", "jd:s1:missing", *rest]
    assert [c for _, c in r.calls if c] == ["jd:s1:requirements:9", "jd:s1:missing"]
    assert len(chunks) == 40
    assert chunks["jd:s1:requirements:9"] == "SOURCE"


def test_experience_queries_focus_labels_first_and_keeps_sources():
    r = Retriever("resume:v1")
    brief = {"verification_points": [{"claim": "cut latency"}], "focus_topics": [{"label": "Latency", "sources": ["resume:v1:z:1"]}]}
    chunks = experience._gather(ExperienceTools(ExpContext(USER, SESSION, 1), r), brief)
    assert [q for q, _ in r.calls] == ["Latency", "resume:v1:z:1", "cut latency", "work experience and achievements", "projects"]
    assert len(chunks) == 40 and chunks["resume:v1:z:1"] == "SOURCE"


def test_a_failing_source_fetch_is_ignored():
    def boom(*a, **kw):
        if kw.get("chunk_id"):
            raise RuntimeError("no")
        return [{"chunk_id": "jd:s1:a:1", "text": "x"}]

    chunks = technical._gather(JDTools(Context(USER, SESSION), boom), {"focus_topics": FOCUS})
    assert chunks == {"jd:s1:a:1": "x"}


def test_trim_keeps_named_chunks_and_chunk_order():
    retrieved = {f"c:{i}": str(i) for i in range(10)}
    assert list(trim_chunks(retrieved, ["c:9", "c:x"], 3)) == ["c:0", "c:1", "c:9"]


def test_no_focus_keeps_the_old_queries():
    r = Retriever("jd:s1")
    technical._gather(JDTools(Context(USER, SESSION), r), {"critical_gaps": [{"skill": "Go"}]})
    assert r.calls == [("Go", None), ("requirements", None), ("responsibilities", None)]


# Handlers


@pytest.mark.parametrize("mod, tab", [(technical, "technical"), (behavioral, "behavioral"), (experience, "experience")])
def test_handlers_reject_a_bad_card_count(monkeypatch, mod, tab):
    monkeypatch.setattr(mod.state, "use_tenant", lambda user_id: None)
    monkeypatch.setattr(mod.state, "read_session", lambda user_id, session_id: {"index_version": 1})
    event = {"user_id": USER, "session_id": SESSION, "tab": tab, "brief": {"card_count": 25}}
    out = mod.handler(event, model=Model(), retriever=lambda *a, **k: [])
    assert "card_count" in out["error"]


def test_behavioral_message_lists_focus_topics():
    text = behavioral.BehavioralSpecialist(None).render_generation(
        {"competencies": [], "focus_topics": [{"label": "Conflict", "sources": []}]}, {}
    )
    assert "FOCUS_TOPICS" in text and json.dumps(["Conflict"]) in text
    assert "FOCUS_TOPICS" not in behavioral.BehavioralSpecialist(None).render_generation({"competencies": []}, {})
