"""Spec 04 task 2: tab status, card writes, mode and tenant switch, on moto DynamoDB."""
import pytest

from agents.shared import state
from agents.shared.tests.test_state import table  # noqa: F401  (shared moto fixture)
from agents.shared.validate import SchemaError


def _card(card_id="tech-0001", card_type="technical"):
    return {
        "card_id": card_id, "card_type": card_type, "difficulty": "intermediate",
        "prompt_content": "Explain idempotency.", "evaluation_criteria": ["a", "b", "c"],
        "hint": "Think retries.", "hint_used": False, "context_pointer": "jd:s1:requirements:1",
        "status": "not_started", "parent_card_id": None,
    }


@pytest.fixture
def tabs(table):  # noqa: F811
    table.put_item(Item={"user_id": "user-a", "session_id": "s2", "tab_status": {}, "mode": "learning"})
    return table


def test_write_tab_appends_tags_and_marks_ready(tabs):
    assert state.write_tab("user-a", "s2", "technical", [_card()]) is True
    row = state.read_session("user-a", "s2")
    assert row["tab_status"]["technical"] == "ready"
    assert row["flashcards"][0]["tab"] == "technical"
    assert row["flashcards"][0]["card_id"] == "tech-0001"


def test_duplicate_write_is_a_noop(tabs):
    assert state.write_tab("user-a", "s2", "technical", [_card()]) is True
    assert state.write_tab("user-a", "s2", "technical", [_card("tech-0002")]) is False
    assert [c["card_id"] for c in state.read_session("user-a", "s2")["flashcards"]] == ["tech-0001"]


def test_failed_then_ready_works(tabs):
    state.set_tab_status("user-a", "s2", "technical", "failed")
    assert state.read_session("user-a", "s2")["tab_status"]["technical"] == "failed"
    assert state.write_tab("user-a", "s2", "technical", [_card()]) is True
    assert state.read_session("user-a", "s2")["tab_status"]["technical"] == "ready"


def test_other_tabs_append_to_the_same_list(tabs):
    state.write_tab("user-a", "s2", "technical", [_card()])
    state.write_tab("user-a", "s2", "company", [_card("co-0001", "company")], extra={"company_brief": {"mission": "x"}})
    row = state.read_session("user-a", "s2")
    assert [c["tab"] for c in row["flashcards"]] == ["technical", "company"]
    assert row["company_brief"] == {"mission": "x"}


def test_bad_card_is_rejected_and_nothing_written(tabs):
    with pytest.raises(SchemaError):
        state.write_tab("user-a", "s2", "technical", [{**_card(), "difficulty": "impossible"}])
    with pytest.raises(SchemaError):
        state.write_tab("user-a", "s2", "technical", [{**_card(), "evaluation_criteria": ["only one"]}])
    row = state.read_session("user-a", "s2")
    assert "flashcards" not in row and row["tab_status"] == {}


def test_extra_only_allows_company_brief(tabs):
    with pytest.raises(ValueError):
        state.write_tab("user-a", "s2", "technical", [_card()], extra={"mode": "grill"})


def test_user_b_cannot_touch_user_a(tabs):
    # user-b has no s2 row: nothing is created and user-a's row is unchanged.
    with pytest.raises(Exception) as exc:
        state.write_tab("user-b", "s2", "technical", [_card()])
    assert "ConditionalCheckFailed" in str(exc.value)
    with pytest.raises(Exception):
        state.set_tab_status("user-b", "s2", "technical", "ready")
    with pytest.raises(Exception):
        state.set_mode("user-b", "s2", "grill")
    assert state.read_session("user-b", "s2") == {}
    assert state.read_session("user-a", "s2")["tab_status"] == {}


def test_set_tab_status_validates(tabs):
    with pytest.raises(ValueError):
        state.set_tab_status("user-a", "s2", "nope", "ready")
    with pytest.raises(ValueError):
        state.set_tab_status("user-a", "s2", "technical", "weird")


def test_set_mode_leaves_cards_alone(tabs):
    state.write_tab("user-a", "s2", "technical", [_card()])
    state.set_mode("user-a", "s2", "grill")
    row = state.read_session("user-a", "s2")
    assert row["mode"] == "grill" and len(row["flashcards"]) == 1 and row["tab_status"]["technical"] == "ready"
    assert row["last_active_at"]
    with pytest.raises(ValueError):
        state.set_mode("user-a", "s2", "easy")


def test_read_topic_coverage(tabs):
    assert state.read_topic_coverage("user-a", "s2") == {}
    tabs.update_item(
        Key={"user_id": "user-a", "session_id": "s2"},
        UpdateExpression="SET topic_coverage = :t",
        ExpressionAttributeValues={":t": {"kafka": {"status": "covered", "agent": "technical"}}},
    )
    assert state.read_topic_coverage("user-a", "s2")["kafka"]["agent"] == "technical"


@pytest.mark.parametrize("fn,args", [
    (state.read_topic_coverage, ()),
    (state.set_tab_status, ("technical", "ready")),
    (state.write_tab, ("technical", [])),
    (state.set_mode, ("grill",)),
])
def test_new_helpers_require_ids(tabs, fn, args):
    with pytest.raises(ValueError):
        fn("", "s2", *args)
    with pytest.raises(ValueError):
        fn("user-a", "", *args)


def test_use_tenant_is_a_noop_without_role(tabs, monkeypatch):
    monkeypatch.delenv("TENANT_ROLE_ARN", raising=False)
    state.use_tenant("user-a")
    assert state.read_session("user-a", "s1")["job_title"] == "A"
    with pytest.raises(ValueError):
        state.use_tenant("")
