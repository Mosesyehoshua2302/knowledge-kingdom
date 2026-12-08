"""Spec 08 task 12: provision all four tabs, answer cards in every tab, grade.

Runs the synthesized ProvisionSession and GradeSession definitions (infra snapshots)
with the real specialists and the real Grading Agent on stub models, moto DynamoDB
and a fake WebSocket client.
"""
import json
from pathlib import Path

import pytest

import asl_runner
from agents.grading import agent as grading
from agents.profiler.local import StubKnowledgeBase, StubModel
from agents.shared import retrieval
from agents.shared.validate import validate
from fixtures.builders import read
from grading import handlers as grade_handlers
from grading.tests.helpers import sent_to
from ingestion.split import split_jd, split_resume
from provisioning import handlers as prov_handlers
from provisioning.tests.test_state_machine import REAL_GAP, RealSpecialists
from voice import store

SNAPSHOTS = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots"
U, S = "user-a", "s1"
TABS = ("technical", "behavioral", "experience", "company")
OWNER = {"technical": "technical", "behavioral": "behavioral", "experience": "experience_auditor", "company": "company_researcher"}


def definition(name, prefix):
    return asl_runner.definition_from_template(json.loads((SNAPSHOTS / name).read_text()), prefix)


class EchoGrader:
    """A stub model for the Grading Agent that copies the computed numbers, as the prompt asks."""

    def __init__(self):
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        body = json.loads(user.split("SESSION HISTORY\n", 1)[1])
        computed = body["computed"]
        comparison = computed["comparison"]
        failed = [c["card_id"] for c in body["cards"] if (c.get("evaluation") or {}).get("outcome") == "failed"]
        weaknesses = [{"domain": "technical", "weakness": "Trade-offs", "practice": "Name the cost of each choice.", "retry_card_ids": failed[:2]}] if failed else []
        return json.dumps(
            {
                "session_id": body["session_id"],
                "mode": body["mode"],
                "readiness_score": computed["readiness_score"],
                "domain_scores": computed["domain_scores"],
                "rationale": "Clear answers in most tabs.",
                "improvement_plan": {"weaknesses": weaknesses},
                "comparison": {**comparison, "summary": "This is your first grade."},
                "deferred_feedback": [],
            }
        )


@pytest.fixture
def provisioned(cloud, monkeypatch):
    chunks = split_jd(U, S, 1, read("jd_backend.txt")) + split_resume(U, 1, read("resume_basic.txt"))
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB")
    monkeypatch.setattr(retrieval, "_client", lambda: StubKnowledgeBase(chunks))
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S},
        UpdateExpression="SET index_version = :v, gap_analysis = :g",
        ExpressionAttributeValues={":v": 1, ":g": REAL_GAP},
    )
    runner = asl_runner.Runner(
        definition("provisioning.json", "ProvisionSession"),
        {
            "InvokeAgentFn": RealSpecialists().invoke_agent,
            "MarkTabFn": prov_handlers.mark_tab,
            "PlanTabsFn": prov_handlers.plan_tabs,
            "WriteTabFn": prov_handlers.write_tab,
        },
    )
    runner.run({"user_id": U, "session_id": S, "index_version": 1})
    item = cloud["sessions"].get_item(Key={"user_id": U, "session_id": S})["Item"]
    assert item["tab_status"] == {tab: "ready" for tab in TABS}
    cloud["ws"].sent.clear()
    return cloud


def set_mode(cloud, mode):
    cloud["sessions"].update_item(
        Key={"user_id": U, "session_id": S}, UpdateExpression="SET #m = :m",
        ExpressionAttributeNames={"#m": "mode"}, ExpressionAttributeValues={":m": mode},
    )


def answer_two_cards_per_tab(cloud):
    """First card of each tab cleared, second failed, applied the way EvaluateAnswer applies them."""
    item = cloud["sessions"].get_item(Key={"user_id": U, "session_id": S})["Item"]
    answered = []
    for tab in TABS:
        cards = [c for c in item["flashcards"] if c["tab"] == tab][:2]
        for n, (card, outcome) in enumerate(zip(cards, ("cleared", "failed"))):
            attempt_id = f"{tab}-att{n}"
            store.create_attempt(U, S, attempt_id, {"card_id": card["card_id"], "status": "processing", "transcript": "My answer."})
            result = {
                "card_id": card["card_id"], "criteria_met": [], "criteria_missed": [], "outcome": outcome,
                "score": 85 if outcome == "cleared" else 40, "feedback": f"Feedback for {card['card_id']}.",
                "feedback_deferred": False, "follow_up_card": None, "topics_covered": [],
            }
            assert store.apply_result(U, S, attempt_id, result, OWNER[tab])["applied"] is True
            answered.append(card["card_id"])
    return answered


def grade_session(cloud, model, graded_at="2026-03-01T10:00:00.000001Z"):
    def invoke_agent(event):
        assert event["agent"] == "grading"
        assert event["payload"] == {"user_id": U, "session_id": S}
        result = grading.handler(event["payload"], model=model)
        if "error" in result:
            raise prov_handlers.AgentError(result["error"])
        return result

    machine = definition("grading.json", "GradeSession")
    # InvokeAgentFn lives in the provisioning stack, so its ARN arrives as an import name.
    runner = asl_runner.Runner(
        machine,
        {machine["States"]["GradeAgent"]["Resource"]: invoke_agent, "WriteGradeFn": grade_handlers.write_grade, "FailGradeFn": grade_handlers.fail_grade},
    )
    return runner.run({"user_id": U, "session_id": S, "graded_at": graded_at})


def grades(cloud, user=U):
    return [i for i in cloud["grades"].scan()["Items"] if i["user_id"] == user]


@pytest.mark.parametrize("mode", ["learning", "grill"])
def test_provision_answer_and_grade(provisioned, mode):
    set_mode(provisioned, mode)
    answered = answer_two_cards_per_tab(provisioned)
    out = grade_session(provisioned, EchoGrader())
    assert "error" not in out, out.get("error")

    (row,) = grades(provisioned)
    assert row["session_id"] == S and row["mode"] == mode and row["graded_at"] == "2026-03-01T10:00:00.000001Z"
    stored = {k: v for k, v in row.items() if k not in ("user_id", "graded_at")}
    validate("grade", json.loads(json.dumps(stored, default=int)))
    assert all(row["domain_scores"][tab] is not None for tab in TABS)
    assert row["readiness_score"] is not None
    if mode == "grill":
        # Card order, which is the order the tabs were written in.
        assert sorted(f["card_id"] for f in row["deferred_feedback"]) == sorted(answered)
        assert all(f["feedback"] == f"Feedback for {f['card_id']}." for f in row["deferred_feedback"])
    else:
        assert row["deferred_feedback"] == []

    mine = sent_to(provisioned, U)
    (event,) = [m for m in mine if m["type"] == "grading_complete"]
    assert event["status"] == "complete" and event["grade"]["readiness_score"] == row["readiness_score"]
    assert event["trend"] == [{"graded_at": row["graded_at"], "session_id": S, "readiness_score": int(row["readiness_score"])}]
    assert sent_to(provisioned, "user-b") == [] and grades(provisioned, "user-b") == []


def test_a_grading_failure_stores_nothing_and_sends_a_plain_failure(provisioned):
    answer_two_cards_per_tab(provisioned)
    grade_session(provisioned, StubModel("not json", "still not json"))
    assert grades(provisioned) == []
    (event,) = sent_to(provisioned, U)
    assert event["status"] == "failed" and set(event) == {"type", "session_id", "graded_at", "status", "message"}


def test_grading_with_nothing_answered_gives_null_scores(provisioned):
    out = grade_session(provisioned, EchoGrader())
    assert "error" not in out, out.get("error")
    (row,) = grades(provisioned)
    assert row["readiness_score"] is None and set(row["domain_scores"].values()) == {None}
