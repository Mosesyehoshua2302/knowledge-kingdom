"""DELETE /sessions/{id}: the route, and the DeleteSession run against moto with the real state machine definition.

The definition comes from the infra snapshot (infra/tests/snapshots/deletion.json). The steps are the same
handlers DeleteProfile uses, run with a session scope.
"""
import json
import logging
from pathlib import Path

import pytest

import asl_runner
from asl_runner import Failed, Runner, TaskError
from agents.shared import state
from deletion import handlers
from deletion.common import execution_name, session_execution_name
from .conftest import BUCKET, DELETE_SESSION_MACHINE, KEYS, MACHINES, seed, snapshot
from .test_deletion import STEPS, as_lambda

SNAPSHOT = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots" / "deletion.json"
A, B = "user-a", "user-b"

# Everything a session owns in S3, beside the resume, which no session owns.
SESSION_FILES = [
    "{u}/jd/{s}/jd.txt",
    "{u}/audio/{s}/c1/a1.webm",
    "{u}/transcripts/{s}/c1/a1.json",
    "{u}/tts/{s}/c1.mp3",
    "{u}/tts/{s}/c1-feedback.mp3",
    "chunks/{u}/jd-{s}/requirements/0.txt",
    "chunks/{u}/jd-{s}/requirements/0.txt.metadata.json",
]
RESUME_FILES = [
    "{u}/resume/v1/cv.pdf",
    "chunks/{u}/resume-v1/experience/0.txt",
    "chunks/{u}/resume-v1/experience/0.txt.metadata.json",
]


@pytest.fixture(scope="module")
def definition():
    return asl_runner.definition_from_template(json.loads(SNAPSHOT.read_text()), "DeleteSession")


def event(user="user-a", sid="s1", body=None):
    out = {"requestContext": {"authorizer": {"claims": {"sub": user}}}, "pathParameters": {"id": sid}}
    if body is not None:
        out["body"] = json.dumps(body)
    return out


def machine(definition, outputs=None, fails=None):
    fails = fails or {}
    return Runner(
        definition,
        {name: as_lambda(fn, outputs if name == "RecordCompletionFn" else None, fails.get(name)) for name, fn in STEPS.items()},
    )


def put_files(cloud, user, sessions=("s1", "s2")):
    s3 = cloud["s3"]
    for sid in sessions:
        for key in SESSION_FILES:
            s3.put_object(Bucket=BUCKET, Key=key.format(u=user, s=sid), Body=b"x")
    for key in RESUME_FILES:
        s3.put_object(Bucket=BUCKET, Key=key.format(u=user), Body=b"x")


def world(cloud, user):
    """Seed rows (s1 and s2, one grade each, a profile, sockets) and session files for s1 and s2."""
    seed(cloud, user)
    # seed() writes the flat KEYS list. Replace it with per-session files so each session is checkable.
    s3 = cloud["s3"]
    for key in KEYS:
        s3.delete_object(Bucket=BUCKET, Key=key.format(u=user))
    put_files(cloud, user)


def keys_of(cloud, user, sid=None):
    out = []
    for prefix in (f"{user}/", f"chunks/{user}/"):
        out += [o["Key"] for o in cloud["s3"].list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])]
    return sorted(k for k in out if sid is None or f"/{sid}/" in k or f"jd-{sid}/" in k)


# The route


def test_marks_the_session_then_starts_one_run_for_it(cloud):
    seed(cloud, A)
    out = handlers.start_session_deletion(event(A, "s1"), None)
    assert out["statusCode"] == 202 and json.loads(out["body"]) == {"session_id": "s1", "status": "deleting"}
    (run,) = cloud["steps"].started
    assert run["arn"] == DELETE_SESSION_MACHINE and run["input"] == {"user_id": A, "session_id": "s1"}
    row = cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s1"})["Item"]
    assert row["deleting"]
    other = cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s2"})["Item"]
    assert "deleting" not in other


def test_a_repeat_request_while_running_is_the_same_202_and_starts_nothing(cloud):
    seed(cloud, A)
    first = handlers.start_session_deletion(event(A, "s1"), None)
    again = handlers.start_session_deletion(event(A, "s1"), None)
    assert first["statusCode"] == again["statusCode"] == 202 and first["body"] == again["body"]
    assert len(cloud["steps"].started) == 1


def test_a_repeat_after_a_failed_run_starts_a_new_one(cloud):
    seed(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    run_arn = DELETE_SESSION_MACHINE.replace(":stateMachine:", ":execution:") + ":" + session_execution_name(A, "s1")
    cloud["steps"].status[run_arn] = "FAILED"
    assert handlers.start_session_deletion(event(A, "s1"), None)["statusCode"] == 202
    names = [r["name"] for r in cloud["steps"].started]
    assert len(names) == 2 and names[1].startswith(names[0] + "-")


def test_another_users_session_and_an_unknown_one_are_404_and_untouched(cloud):
    seed(cloud, A)
    seed(cloud, B)
    before = snapshot(cloud, A), snapshot(cloud, B)
    assert handlers.start_session_deletion(event(B, "nope"), None)["statusCode"] == 404
    # user-b has an s1 of its own. Naming another user's id anywhere changes nothing for user-a.
    handlers.start_session_deletion({**event(B, "s1", {"user_id": A}), "queryStringParameters": {"user_id": A}}, None)
    assert snapshot(cloud, A) == before[0]
    assert [r["input"] for r in cloud["steps"].started] == [{"user_id": B, "session_id": "s1"}]
    assert "deleting" not in cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s1"})["Item"]


def test_an_unknown_session_does_not_create_a_row_or_start_a_run(cloud):
    seed(cloud, A)
    assert handlers.start_session_deletion(event(A, "ghost"), None)["statusCode"] == 404
    assert cloud["steps"].started == []
    assert "Item" not in cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "ghost"})


@pytest.mark.parametrize("sid", ["", "a/b", "x" * 101, None])
def test_a_bad_session_id_is_404(cloud, sid):
    seed(cloud, A)
    assert handlers.start_session_deletion(event(A, sid), None)["statusCode"] == 404
    assert cloud["steps"].started == []


@pytest.mark.parametrize("ev", [{}, {"requestContext": {}}, event("", "s1")])
def test_no_valid_claim_is_401(cloud, ev):
    assert handlers.start_session_deletion(ev, None)["statusCode"] == 401
    assert cloud["steps"].started == []


def test_the_execution_name_hides_both_ids(cloud):
    seed(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    name = cloud["steps"].started[0]["name"]
    assert name == session_execution_name(A, "s1") and A not in name and "s1" not in name and len(name) <= 80
    assert name != execution_name(A)
    assert session_execution_name(A, "s1") != session_execution_name(A, "s2")


def test_a_deleting_session_is_gone_for_readers_and_writers(cloud):
    seed(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    assert state.read_session(A, "s1") == {}
    assert state.read_session(A, "s2")
    with pytest.raises(Exception):
        state.update_session(A, "s1", title="Back again")
    with pytest.raises(Exception):
        state.set_mode(A, "s1", "grill")
    # Quiet no-ops, and never a row written back.
    assert state.begin_tab(A, "s1", "technical") is False or state.read_session(A, "s1") == {}
    row = cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s1"})["Item"]
    assert "title" not in row and "tab_status" not in row


# The run


def test_deletes_one_session_and_keeps_the_other_and_the_resume(cloud, definition):
    world(cloud, A)
    world(cloud, B)
    before_b = snapshot(cloud, B)
    other_before = keys_of(cloud, A, "s2")
    assert len(keys_of(cloud, A, "s1")) == len(SESSION_FILES)
    handlers.start_session_deletion(event(A, "s1"), None)
    cloud["steps"].add_run(MACHINES[0], A, "prov-s1", "s1")
    cloud["steps"].add_run(MACHINES[0], A, "prov-s2", "s2")
    cloud["steps"].add_run(MACHINES[1], B, "grade-b", "s1")

    machine(definition).run({"user_id": A, "session_id": "s1"})

    table = cloud["ddb"].Table
    from boto3.dynamodb.conditions import Key

    left = lambda t: table(t).query(KeyConditionExpression=Key("user_id").eq(A))["Items"]  # noqa: E731
    assert [r["session_id"] for r in left("SessionState")] == ["s2"]
    assert [r["session_id"] for r in left("GradingHistory")] == ["s2"]
    assert len(left("UserProfile")) == 1
    assert keys_of(cloud, A, "s1") == []
    assert keys_of(cloud, A, "s2") == other_before
    for key in RESUME_FILES:
        cloud["s3"].head_object(Bucket=BUCKET, Key=key.format(u=A))
    assert snapshot(cloud, B) == before_b
    # Only this session's own running work is stopped.
    assert cloud["steps"].stopped == [MACHINES[0].replace(":stateMachine:", ":execution:") + ":prov-s1"]
    assert cloud["agent"].jobs == [("kb-1", "ds-1")]
    # Sockets are not part of a session deletion.
    assert len(snapshot(cloud, A)["Connections"]) == 2


def late_transcript_run(cloud, definition, outputs=None):
    """A runner whose Transcribe job writes a transcript (and a spoken prompt) right after the first DeleteFiles."""
    late = [f"{A}/transcripts/s1/c2/a9.json", f"{A}/tts/s1/c2-feedback.mp3"]
    files_calls = []
    plain = as_lambda(handlers.delete_files)

    def files_then_late_write(ev):
        out = plain(ev)
        files_calls.append(ev)
        if len(files_calls) == 1:
            for key in late:
                cloud["s3"].put_object(Bucket=BUCKET, Key=key, Body=b"x")
        return out

    steps = {n: as_lambda(f, outputs if n == "RecordCompletionFn" else None) for n, f in STEPS.items()}
    steps["DeleteFilesFn"] = files_then_late_write
    return Runner(definition, steps), late, files_calls


def test_a_transcript_written_after_the_files_step_is_removed(cloud, definition):
    world(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    # An answer for s1 is mid-transcription, and one for s2 too.
    cloud["steps"].add_run(MACHINES[2], A, "answer-s1", "s1")
    cloud["steps"].add_run(MACHINES[2], A, "answer-s2", "s2")
    other_before = keys_of(cloud, A, "s2")
    outputs = []
    runner, late, files_calls = late_transcript_run(cloud, definition, outputs)

    runner.run({"user_id": A, "session_id": "s1"})

    assert len(files_calls) == 2
    assert keys_of(cloud, A, "s1") == []
    assert keys_of(cloud, A, "s2") == other_before
    assert cloud["steps"].stopped == [MACHINES[2].replace(":stateMachine:", ":execution:") + ":answer-s1"]
    assert outputs[-1]["counts"]["late_files"] == len(late)


def test_with_no_answer_run_stopped_there_is_no_wait_or_second_sweep(cloud, definition):
    world(cloud, A)
    cloud["steps"].add_run(MACHINES[0], A, "prov-s1", "s1")
    runner, _, files_calls = late_transcript_run(cloud, definition)
    runner.run({"user_id": A, "session_id": "s1"})
    assert len(files_calls) == 1
    assert handlers.stop_executions({"user_id": A, "session_id": "s1"}) == {"stopped": 0, "answers": False}


def test_the_session_row_is_removed_last(cloud, definition):
    world(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    seen = []

    def spy(name, fn):
        def run(ev):
            row = cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s1"}).get("Item")
            seen.append((name, bool(row)))
            return fn(ev)

        return run

    steps = {n: spy(n, as_lambda(f)) for n, f in STEPS.items()}
    Runner(definition, steps).run({"user_id": A, "session_id": "s1"})
    before_rows = [present for name, present in seen if name != "DeleteRowsFn" and name != "RecordCompletionFn"]
    assert all(before_rows)
    assert dict(seen)["RecordCompletionFn"] is False


def test_a_second_run_changes_nothing(cloud, definition):
    world(cloud, A)
    machine(definition).run({"user_id": A, "session_id": "s1"})
    after = snapshot(cloud, A)
    outputs = []
    machine(definition, outputs).run({"user_id": A, "session_id": "s1"})
    assert snapshot(cloud, A) == after
    assert outputs[-1]["counts"] == {"stopped": 0, "sessions": 0, "grades": 0, "files": 0, "late_files": 0, "chunks": 0}


def test_a_session_whose_id_starts_with_another_keeps_its_files(cloud, definition):
    """s1 must not take s10's files with it."""
    seed(cloud, A)
    put_files(cloud, A, ("s1", "s10"))
    machine(definition).run({"user_id": A, "session_id": "s1"})
    assert keys_of(cloud, A, "s1") == []
    assert len(keys_of(cloud, A, "s10")) == len(SESSION_FILES)


def test_chunk_files_and_the_sync_are_only_for_the_session(cloud):
    put_files(cloud, A)
    out = handlers.delete_vectors({"user_id": A, "session_id": "s1"})
    assert out == {"chunks": 2}
    remaining = [o["Key"] for o in cloud["s3"].list_objects_v2(Bucket=BUCKET, Prefix=f"chunks/{A}/")["Contents"]]
    assert sorted(remaining) == sorted(
        [k.format(u=A, s="s2") for k in SESSION_FILES if k.startswith("chunks")] + [k.format(u=A) for k in RESUME_FILES if k.startswith("chunks")]
    )
    assert cloud["agent"].jobs == [("kb-1", "ds-1")]


def test_a_failing_step_is_retried_and_the_run_completes(cloud, definition):
    world(cloud, A)
    count = {"n": 0}

    def flaky():
        count["n"] += 1
        return count["n"] == 1

    machine(definition, fails={"DeleteFilesFn": flaky}).run({"user_id": A, "session_id": "s1"})
    assert keys_of(cloud, A, "s1") == []


def test_a_step_that_keeps_failing_records_a_failure_with_no_ids(cloud, definition, caplog):
    world(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    caplog.set_level(logging.INFO)
    with pytest.raises(Failed):
        machine(definition, fails={"DeleteFilesFn": lambda: True}).run({"user_id": A, "session_id": "s1"})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "session_deleted" in text and "failed" in text and A not in text and "s1" not in text
    # The flag stays, so the session stays hidden and a new request retries the run.
    assert cloud["ddb"].Table("SessionState").get_item(Key={"user_id": A, "session_id": "s1"})["Item"]["deleting"]


def test_the_completion_record_has_counts_only(cloud, definition, caplog):
    world(cloud, A)
    caplog.set_level(logging.INFO)
    outputs = []
    machine(definition, outputs).run({"user_id": A, "session_id": "s1"})
    assert outputs[-1]["event"] == "session_deleted"
    assert outputs[-1]["counts"] == {"stopped": 0, "sessions": 1, "grades": 1, "files": 5, "late_files": 0, "chunks": 2}
    text = " ".join(r.getMessage() for r in caplog.records)
    assert A not in text and "s1" not in text and "example.com" not in text


def test_every_step_gets_both_ids_and_the_records_neither(definition):
    s = definition["States"]
    steps = ["SessionStopExecutions", "SessionDeleteFiles", "SessionSweepFiles", "SessionDeleteVectors", "SessionDeleteRows"]
    assert definition["StartAt"] == steps[0]
    for name in steps:
        assert s[name]["Parameters"] == {"user_id.$": "$.user_id", "session_id.$": "$.session_id"}
    assert "user_id" not in json.dumps(s["SessionRecordCompletion"]["Parameters"])
    assert "session_id" not in json.dumps(s["SessionRecordCompletion"]["Parameters"])
    assert s["SessionRecordFailure"]["Parameters"] == {"kind": "session"}


@pytest.mark.parametrize("bad", [None, "", "a/b", "..", 5, "x" * 101])
def test_a_bad_session_id_never_widens_to_the_whole_user(cloud, bad):
    seed(cloud, A)
    before = snapshot(cloud, A)
    for step in (handlers.stop_executions, handlers.delete_rows, handlers.delete_files, handlers.delete_vectors):
        with pytest.raises(ValueError):
            step({"user_id": A, "session_id": bad})
    assert snapshot(cloud, A) == before


def test_the_profile_steps_without_a_session_id_still_take_the_whole_user(cloud):
    seed(cloud, A)
    handlers.delete_rows({"user_id": A})
    assert snapshot(cloud, A)["SessionState"] == []


def _with_validation_data(cloud, user):
    """Give every session row of `user` a validation log and a backup pool, as Technical validation leaves them."""
    for sid in ("s1", "s2"):
        cloud["ddb"].Table("SessionState").update_item(
            Key={"user_id": user, "session_id": sid},
            UpdateExpression="SET validation_log = :l, backup_cards = :b",
            ExpressionAttributeValues={
                ":l": {"technical": [{"card_id_before": "tech-0001", "action": "kept"}]},
                ":b": [{"card_id": "tech-b01", "tab": "technical"}],
            },
        )


def test_session_deletion_removes_the_validation_log_with_the_row(cloud, definition):
    world(cloud, A)
    _with_validation_data(cloud, A)
    handlers.start_session_deletion(event(A, "s1"), None)
    machine(definition).run({"user_id": A, "session_id": "s1"})
    from boto3.dynamodb.conditions import Key

    rows = cloud["ddb"].Table("SessionState").query(KeyConditionExpression=Key("user_id").eq(A))["Items"]
    assert [r["session_id"] for r in rows] == ["s2"]
    # The other session keeps its own log.
    assert rows[0]["validation_log"]["technical"][0]["card_id_before"] == "tech-0001"
