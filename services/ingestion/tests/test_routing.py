"""Which upload events start indexing (the EventBridge rule only leaves out chunks/)."""
import json

import pytest
from conftest import BUCKET, Ctx, keys, s3_event

from ingestion import handlers
from ingestion.common import parse_upload_key


@pytest.mark.parametrize(
    "key, expected",
    [
        ("user-a/resume/v3/cv.pdf", {"kind": "resume", "user_id": "user-a", "version": 3}),
        ("user-b/resume/v1/cv.docx", {"kind": "resume", "user_id": "user-b", "version": 1}),
        ("user-a/jd/s-42/jd.txt", {"kind": "jd", "user_id": "user-a", "session_id": "s-42"}),
    ],
)
def test_real_upload_keys_are_routed(key, expected):
    assert parse_upload_key(key) == expected


@pytest.mark.parametrize(
    "key",
    [
        "chunks/user-a/resume-v3/experience/0/bullet/1.txt",
        "chunks/user-a/jd-s1/requirements/0.txt.metadata.json",
        "chunks/resume/v1/cv.txt",
        "user-a/audio/s1/exp-0001/att.webm",
        "user-a/tts/s1/exp-0001.mp3",
        "user-a/transcripts/s1/exp-0001/att.json",
        "user-a/resume/cv.pdf",
        "user-a/resume/vx/cv.pdf",
        "user-a/resume/v1/sub/cv.pdf",
        "user-a/jd/s1/sub/jd.txt",
        "user-a/jd/s 1/jd.txt",
        "a/user-a/resume/v1/cv.pdf",
        "user a/resume/v1/cv.pdf",
        "/resume/v1/cv.pdf",
        "",
        None,
    ],
)
def test_other_keys_are_ignored(key):
    assert parse_upload_key(key) is None


def _snapshot(cloud):
    ddb = cloud["ddb"]
    rows = [ddb.Table(t).scan()["Items"] for t in ("UserProfile", "SessionState")]
    return keys(cloud["s3"]), rows, list(cloud["bedrock"].started), list(cloud["sfn"].started), list(cloud["ws"].sent)


@pytest.mark.parametrize(
    "key",
    [
        "chunks/user-a/resume-v1/experience/0/bullet/1.txt",
        "user-a/audio/s1/exp-0001/att.webm",
        "user-a/tts/s1/exp-0001.mp3",
        "user-a/transcripts/s1/exp-0001/att.json",
        "user-a/resume/v1/extra/cv.txt",
    ],
)
def test_ignored_keys_do_nothing(cloud, key):
    before = _snapshot(cloud)
    assert handlers.index_document(s3_event(key), Ctx()) == {"ok": True}
    assert _snapshot(cloud) == before


def test_event_from_another_bucket_is_ignored(cloud):
    event = s3_event("user-a/resume/v1/cv.txt")
    body = json.loads(event["Records"][0]["body"])
    body["detail"]["bucket"]["name"] = BUCKET + "-other"
    event["Records"][0]["body"] = json.dumps(body)
    before = _snapshot(cloud)
    assert handlers.index_document(event, Ctx()) == {"ok": True}
    assert _snapshot(cloud) == before
