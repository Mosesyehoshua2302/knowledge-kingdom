"""Tasks 5 and 6: indexing, ingestion-complete handling and the failure path (Req 3, 4, 8)."""
import json

import pytest
from conftest import BUCKET, Ctx, api_event, keys, s3_event

from fixtures.builders import read
from ingestion import handlers, indexer, store


def upload_resume(cloud, user="user-a", text=None):
    body = {"filename": "cv.txt", "content_base64": __import__("base64").b64encode(
        (text or read("resume_basic.txt")).encode()).decode()}
    out = json.loads(handlers.resume_upload(api_event(user, body), None)["body"])
    return out["resume_version"]


def open_socket(cloud, user, conn="conn-1"):
    cloud["ddb"].Table("Connections").put_item(Item={"connection_id": conn, "user_id": user})


def test_resume_index_writes_chunks_and_sidecars(cloud):
    v = upload_resume(cloud)
    open_socket(cloud, "user-a")
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())

    s3 = cloud["s3"]
    chunk = "chunks/user-a/resume-v1/experience/0/bullet/1.txt"
    assert chunk in keys(s3, "chunks/")
    sidecar = json.loads(s3.get_object(Bucket=BUCKET, Key=chunk + ".metadata.json")["Body"].read())
    assert sidecar == {
        "metadataAttributes": {
            "user_id": "user-a",
            "source_type": "resume",
            "version": 1,
            "chunk_id": "resume:v1:experience:0:bullet:1",
        }
    }
    assert b"p99 latency" in s3.get_object(Bucket=BUCKET, Key=chunk)["Body"].read()
    assert len(cloud["bedrock"].started) == 1

    # Req 4: version ready, active for new sessions, user told, cleanup started.
    profile = store.get_profile("user-a")
    assert profile["index_status_v1"] == "ready"
    assert profile["indexed_version"] == 1
    assert cloud["ws"].sent == [("conn-1", {"type": "reindex_ready", "version": 1})]
    assert cloud["lambda"].invocations == [("cleanup-fn", "Event", {"user_id": "user-a"})]


def test_new_resume_keeps_existing_sessions_on_their_version(cloud):
    v1 = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v1}/cv.txt"), Ctx())
    sid = json.loads(handlers.create_session(api_event("user-a", {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]

    v2 = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v2}/cv.txt"), Ctx())
    assert store.get_profile("user-a")["indexed_version"] == 2
    assert store.get_session("user-a", sid)["index_version"] == 1


def test_older_version_finishing_late_does_not_take_over(cloud):
    v1 = upload_resume(cloud)
    v2 = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v2}/cv.txt"), Ctx())
    handlers.index_document(s3_event(f"user-a/resume/v{v1}/cv.txt"), Ctx())
    assert store.get_profile("user-a")["indexed_version"] == 2


def test_jd_index(cloud):
    out = handlers.create_session(api_event("user-a", {"jd_text": read("jd_backend.txt")}), None)
    sid = json.loads(out["body"])["session_id"]
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    key = f"chunks/user-a/jd-{sid}/requirements/0.txt"
    sidecar = json.loads(cloud["s3"].get_object(Bucket=BUCKET, Key=key + ".metadata.json")["Body"].read())
    assert sidecar["metadataAttributes"] == {
        "user_id": "user-a",
        "session_id": sid,
        "source_type": "jd",
        "version": 1,
        "chunk_id": f"jd:{sid}:requirements:0",
    }
    assert store.get_session("user-a", sid)["index_status"] == "ready"


def test_failed_job_keeps_previous_version_and_notifies(cloud):
    v1 = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v1}/cv.txt"), Ctx())
    open_socket(cloud, "user-a")
    v2 = upload_resume(cloud)
    cloud["bedrock"].outcomes = ["IN_PROGRESS", "FAILED"]
    handlers.index_document(s3_event(f"user-a/resume/v{v2}/cv.txt"), Ctx())

    profile = store.get_profile("user-a")
    assert profile["index_status_v2"] == "failed"
    assert "embedding model" in profile["index_error_v2"]
    assert profile["indexed_version"] == 1
    assert cloud["ws"].sent == [("conn-1", {"type": "index_failed", "source_type": "resume", "version": 2})]
    assert len(cloud["lambda"].invocations) == 1  # only after the v1 success


def test_unreadable_upload_marks_failed(cloud):
    v = upload_resume(cloud)
    cloud["s3"].put_object(Bucket=BUCKET, Key=f"user-a/resume/v{v}/cv.txt", Body=b"  \n \n")
    assert indexer.process_object(f"user-a/resume/v{v}/cv.txt", Ctx().get_remaining_time_in_millis) == "failed"
    assert store.get_profile("user-a")[f"index_status_v{v}"] == "failed"
    assert cloud["bedrock"].started == []


def test_resume_without_headings_is_accepted_and_indexed(cloud):
    v = upload_resume(cloud, text=read("resume_no_headings.txt"))
    assert v == 1
    key = f"user-a/resume/v{v}/cv.txt"
    assert indexer.process_object(key, Ctx().get_remaining_time_in_millis) == "ready"
    assert "chunks/user-a/resume-v1/general/0.txt" in keys(cloud["s3"], "chunks/")
    assert store.get_profile("user-a")["index_status_v1"] == "ready"


def test_waits_for_a_running_job(cloud):
    v = upload_resume(cloud)
    cloud["bedrock"].conflicts = 2
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())
    assert store.get_profile("user-a")["index_status_v1"] == "ready"


def test_out_of_time_retries_then_fails_on_last_attempt(cloud):
    v = upload_resume(cloud)
    cloud["bedrock"].conflicts = 100
    key = f"user-a/resume/v{v}/cv.txt"
    with pytest.raises(indexer.Retry):
        indexer.process_object(key, lambda: 1000)
    assert store.get_profile("user-a")["index_status_v1"] == "indexing"
    assert indexer.process_object(key, lambda: 1000, last_attempt=True) == "failed"
    assert store.get_profile("user-a")["index_status_v1"] == "failed"


@pytest.mark.parametrize("key", ["user-a/audio/s1/c1/a.webm", "chunks/user-a/resume/v1/x.txt", "user-a/resume/cv.txt"])
def test_other_keys_are_ignored(cloud, key):
    assert indexer.process_object(key, Ctx().get_remaining_time_in_millis) == "ignored"


def test_jd_for_unknown_session_is_ignored(cloud):
    cloud["s3"].put_object(Bucket=BUCKET, Key="user-a/jd/nope/jd.txt", Body=read("jd_backend.txt").encode())
    assert indexer.process_object("user-a/jd/nope/jd.txt", Ctx().get_remaining_time_in_millis) == "ignored"


def test_jd_for_a_session_being_deleted_is_ignored_and_leaves_no_chunks(cloud):
    from agents.shared import state

    sid = json.loads(handlers.create_session(api_event("user-a", {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]
    state.use_tenant("user-a")
    assert state.mark_deleting("user-a", sid)
    assert indexer.process_object(f"user-a/jd/{sid}/jd.txt", Ctx().get_remaining_time_in_millis) == "ignored"
    assert keys(cloud["s3"], f"chunks/user-a/jd-{sid}/") == []
    row = cloud["ddb"].Table("SessionState").get_item(Key={"user_id": "user-a", "session_id": sid})["Item"]
    assert row.get("index_status") != "ready"


def test_session_deleted_while_its_jd_is_indexed_takes_its_chunks_back(cloud, monkeypatch):
    sid = json.loads(handlers.create_session(api_event("user-a", {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]
    real = indexer.write_chunks

    def write_then_delete(user_id, chunks):
        out = real(user_id, chunks)
        cloud["ddb"].Table("SessionState").delete_item(Key={"user_id": "user-a", "session_id": sid})
        return out

    monkeypatch.setattr(indexer, "write_chunks", write_then_delete)
    assert indexer.process_object(f"user-a/jd/{sid}/jd.txt", Ctx().get_remaining_time_in_millis) == "ignored"
    left = cloud["s3"].list_objects_v2(Bucket=BUCKET, Prefix=f"chunks/user-a/jd-{sid}/").get("Contents", [])
    assert left == []
    assert "Item" not in cloud["ddb"].Table("SessionState").get_item(Key={"user_id": "user-a", "session_id": sid})


def test_write_chunks_refuses_foreign_metadata(cloud):
    from ingestion.split import split_resume

    chunks = split_resume("user-b", 1, read("resume_basic.txt"))
    with pytest.raises(ValueError):
        indexer.write_chunks("user-a", chunks)


ARN = "arn:aws:states:us-east-1:111111111111:stateMachine:ProvisionSession"


def _jd_session(cloud, monkeypatch, user="user-a", index_version=1):
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", ARN)
    sid = json.loads(handlers.create_session(api_event(user, {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]
    cloud["ddb"].Table("SessionState").update_item(
        Key={"user_id": user, "session_id": sid},
        UpdateExpression="SET index_version = :v",
        ExpressionAttributeValues={":v": index_version},
    )
    return sid


def test_jd_ready_starts_provisioning_named_after_the_session(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch)
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    assert cloud["sfn"].started == [(ARN, sid, {"user_id": "user-a", "session_id": sid, "index_version": 1})]


def test_duplicate_jd_event_does_not_start_a_second_run(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch)
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    assert len(cloud["sfn"].started) == 1
    assert store.get_session("user-a", sid)["index_status"] == "ready"


def test_no_provisioning_without_a_resume_index(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch, index_version=0)
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    assert cloud["sfn"].started == []
    assert store.get_session("user-a", sid)["index_status"] == "ready"


def test_no_provisioning_when_state_machine_is_not_configured(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch)
    monkeypatch.delenv("PROVISION_STATE_MACHINE_ARN")
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    assert cloud["sfn"].started == []


def test_start_failure_never_fails_indexing(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch)
    cloud["sfn"].fail = RuntimeError("throttled")
    assert handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx()) == {"ok": True}
    assert store.get_session("user-a", sid)["index_status"] == "ready"


def test_failed_jd_index_does_not_start_provisioning(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch)
    cloud["bedrock"].outcomes = ["FAILED"]
    handlers.index_document(s3_event(f"user-a/jd/{sid}/jd.txt"), Ctx())
    assert cloud["sfn"].started == []


# A resume that finishes after the JD starts the sessions that were waiting for it.


def _index_jd_before_resume(cloud, monkeypatch, user="user-a"):
    monkeypatch.setenv("PROVISION_STATE_MACHINE_ARN", ARN)
    sid = json.loads(handlers.create_session(api_event(user, {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]
    handlers.index_document(s3_event(f"{user}/jd/{sid}/jd.txt"), Ctx())
    assert store.get_session(user, sid)["index_version"] == 0
    return sid


def test_resume_finishing_starts_a_session_that_had_no_resume_index(cloud, monkeypatch):
    sid = _index_jd_before_resume(cloud, monkeypatch)
    assert cloud["sfn"].started == []
    v = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())
    assert cloud["sfn"].started == [(ARN, sid, {"user_id": "user-a", "session_id": sid, "index_version": v})]
    session = store.get_session("user-a", sid)
    assert session["index_version"] == v
    # It took this version as its first, so there is nothing to refresh to.
    assert "pending_index_version" not in session


def test_resume_finishing_keeps_a_waiting_session_on_its_own_version(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch, index_version=1)
    cloud["ddb"].Table("SessionState").update_item(
        Key={"user_id": "user-a", "session_id": sid}, UpdateExpression="SET index_status = :r", ExpressionAttributeValues={":r": "ready"}
    )
    upload_resume(cloud)
    v2 = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v2}/cv.txt"), Ctx())
    assert cloud["sfn"].started == [(ARN, sid, {"user_id": "user-a", "session_id": sid, "index_version": 1})]
    assert store.get_session("user-a", sid)["index_version"] == 1


def test_resume_finishing_skips_sessions_already_provisioning_or_not_indexed(cloud, monkeypatch):
    started = _index_jd_before_resume(cloud, monkeypatch)
    cloud["ddb"].Table("SessionState").update_item(
        Key={"user_id": "user-a", "session_id": started},
        UpdateExpression="SET tab_status = :t",
        ExpressionAttributeValues={":t": {"technical": "provisioning"}},
    )
    indexing = json.loads(handlers.create_session(api_event("user-a", {"jd_text": read("jd_backend.txt")}), None)["body"])["session_id"]
    v = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())
    assert cloud["sfn"].started == []
    assert store.get_session("user-a", indexing)["index_status"] == "indexing"


def test_resume_finishing_treats_an_existing_run_as_started(cloud, monkeypatch):
    sid = _index_jd_before_resume(cloud, monkeypatch)
    cloud["sfn"].started.append((ARN, sid, {}))  # the run already exists
    v = upload_resume(cloud)
    assert handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx()) == {"ok": True}
    assert len(cloud["sfn"].started) == 1
    assert store.get_profile("user-a")[f"index_status_v{v}"] == "ready"


def test_resume_finishing_never_fails_when_starting_breaks(cloud, monkeypatch):
    _index_jd_before_resume(cloud, monkeypatch)
    cloud["sfn"].fail = RuntimeError("throttled")
    v = upload_resume(cloud)
    assert handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx()) == {"ok": True}
    assert store.get_profile("user-a")[f"index_status_v{v}"] == "ready"


def test_resume_finishing_starts_only_this_users_sessions(cloud, monkeypatch):
    other = _index_jd_before_resume(cloud, monkeypatch, user="user-b")
    mine = _index_jd_before_resume(cloud, monkeypatch, user="user-a")
    v = upload_resume(cloud, user="user-a")
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())
    assert [name for _, name, _ in cloud["sfn"].started] == [mine]
    assert store.get_session("user-b", other)["index_version"] == 0


def test_resume_finishing_without_the_state_machine_starts_nothing(cloud, monkeypatch):
    _index_jd_before_resume(cloud, monkeypatch)
    monkeypatch.delenv("PROVISION_STATE_MACHINE_ARN")
    v = upload_resume(cloud)
    handlers.index_document(s3_event(f"user-a/resume/v{v}/cv.txt"), Ctx())
    assert cloud["sfn"].started == []


def test_index_version_is_never_moved_once_set(cloud, monkeypatch):
    sid = _jd_session(cloud, monkeypatch, index_version=2)
    assert store.set_index_version_if_unset("user-a", sid, 5) == 2
    assert store.get_session("user-a", sid)["index_version"] == 2
