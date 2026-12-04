"""Task 7: keep the two newest resume versions (Req 5)."""
from conftest import BUCKET, Ctx, keys, s3_event

from fixtures.builders import read
from ingestion import handlers, retention, store
from ingestion.common import resume_key


def test_versions_to_delete():
    assert retention.versions_to_delete([]) == []
    assert retention.versions_to_delete([1, 2]) == []
    assert retention.versions_to_delete([3, 1, 2]) == [1]
    assert retention.versions_to_delete([1, 2, 3, 4, 5]) == [1, 2, 3]


def _index_version(cloud, user, text):
    v = store.bump_resume_version(user)
    key = resume_key(user, v, "cv.txt")
    cloud["s3"].put_object(Bucket=BUCKET, Key=key, Body=text.encode())
    handlers.index_document(s3_event(key), Ctx())
    return v


def test_three_in_two_out(cloud):
    text = read("resume_basic.txt")
    for _ in range(3):
        _index_version(cloud, "user-a", text)
    # A second user's files must survive user-a's cleanup.
    _index_version(cloud, "user-b", text)
    cloud["s3"].put_object(Bucket=BUCKET, Key="user-a/audio/s1/c1/a.webm", Body=b"x")
    started_before = len(cloud["bedrock"].started)

    removed = handlers.cleanup({"user_id": "user-a"}, None)["removed"]

    assert removed == [1]
    s3 = cloud["s3"]
    assert keys(s3, "user-a/resume/") == ["user-a/resume/v2/cv.txt", "user-a/resume/v3/cv.txt"]
    assert keys(s3, "chunks/user-a/resume-v1/") == []
    assert keys(s3, "chunks/user-a/resume-v2/")
    assert keys(s3, "chunks/user-a/resume-v3/")
    assert keys(s3, "user-b/resume/") == ["user-b/resume/v1/cv.txt"]
    assert keys(s3, "chunks/user-b/resume-v1/")
    assert keys(s3, "user-a/audio/") == ["user-a/audio/s1/c1/a.webm"]
    # The re-sync removes the deleted chunks' vectors.
    assert len(cloud["bedrock"].started) == started_before + 1


def test_nothing_to_delete_skips_resync(cloud):
    _index_version(cloud, "user-a", read("resume_basic.txt"))
    before = len(cloud["bedrock"].started)
    assert handlers.cleanup({"user_id": "user-a"}, None)["removed"] == []
    assert len(cloud["bedrock"].started) == before


def test_cleanup_needs_user_id(cloud):
    import pytest

    with pytest.raises(ValueError):
        handlers.cleanup({}, None)
