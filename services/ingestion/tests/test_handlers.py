"""Tasks 3 and 4: upload handlers (Req 1, 2, 6)."""
import base64
import json

import pytest
from conftest import api_event, file_body, keys

from fixtures.builders import make_pdf, read, resume_lines
from ingestion import handlers, store


def call(fn, event):
    out = fn(event, None)
    return out["statusCode"], json.loads(out["body"])


def test_resume_upload_stores_and_bumps_version(cloud):
    pdf = make_pdf(resume_lines())
    status, body = call(handlers.resume_upload, api_event("user-a", file_body("My CV.pdf", pdf), "google_123"))
    assert status == 202
    assert body == {"resume_version": 1, "status": "indexing"}
    assert keys(cloud["s3"]) == ["user-a/resume/v1/My_CV.pdf"]

    status, body = call(handlers.resume_upload, api_event("user-a", file_body("cv.txt", b"Skills\nGo")))
    assert body["resume_version"] == 2
    assert keys(cloud["s3"], "user-a/resume/v2/") == ["user-a/resume/v2/cv.txt"]

    profile = store.get_profile("user-a")
    assert profile["resume_version"] == 2
    assert profile["resume_s3_key"] == "user-a/resume/v2/cv.txt"
    assert profile["index_status_v2"] == "indexing"
    assert profile["identity_provider"] == "google"


@pytest.mark.parametrize(
    "body,status",
    [
        ({"filename": "cv.exe", "content_base64": "YQ=="}, 415),
        ({"filename": "cv.txt", "content_base64": ""}, 422),
        ({"filename": "cv.pdf", "content_base64": base64.b64encode(b"junk").decode()}, 422),
        ({"filename": "cv.txt", "content_base64": base64.b64encode(b"a" * (4 * 1024 * 1024 + 1)).decode()}, 413),
        ({"content_base64": "YQ=="}, 400),
    ],
)
def test_resume_upload_rejects_and_writes_nothing(cloud, body, status):
    code, out = call(handlers.resume_upload, api_event("user-a", body))
    assert code == status
    assert out["error"]
    assert keys(cloud["s3"]) == []
    assert store.get_profile("user-a") == {}


def test_resume_without_headings_is_accepted(cloud):
    status, body = call(
        handlers.resume_upload, api_event("user-a", file_body("cv.txt", read("resume_no_headings.txt").encode()))
    )
    assert status == 202
    assert body["resume_version"] == 1
    assert keys(cloud["s3"]) == ["user-a/resume/v1/cv.txt"]


def test_resume_with_only_whitespace_is_422_and_writes_nothing(cloud):
    status, body = call(handlers.resume_upload, api_event("user-a", file_body("cv.txt", b"  \n\n \t")))
    assert status == 422
    assert keys(cloud["s3"]) == []
    assert store.get_profile("user-a") == {}


def test_handlers_assume_the_tenant_role(cloud, monkeypatch):
    from ingestion import aws

    seen = []
    real = aws.use_tenant

    def spy(user_id):
        seen.append(user_id)
        real(user_id)

    monkeypatch.setenv("TENANT_ROLE_ARN", "arn:aws:iam::123456789012:role/tenant")
    monkeypatch.setattr(aws, "use_tenant", spy)
    code, _ = call(handlers.resume_upload, api_event("user-a", file_body("cv.txt", b"Skills\nGo")))
    assert code == 202
    assert seen == ["user-a"]
    assert aws._session is not None  # moto STS issued scoped credentials


def test_missing_identity_is_401(cloud):
    code, _ = call(handlers.resume_upload, {"requestContext": {}, "body": "{}"})
    assert code == 401


def test_invalid_json_is_400(cloud):
    event = api_event("user-a", {})
    event["body"] = "{not json"
    assert call(handlers.resume_upload, event)[0] == 400


def test_create_session_from_text(cloud):
    code, body = call(handlers.create_session, api_event("user-a", {"jd_text": read("jd_backend.txt")}))
    assert code == 202
    sid = body["session_id"]
    assert body["job_title"] == "Senior Backend Engineer"
    assert body["company"] == "Northwind Health"
    assert keys(cloud["s3"]) == [f"user-a/jd/{sid}/jd.txt"]
    row = store.get_session("user-a", sid)
    assert row["jd_s3_key"] == f"user-a/jd/{sid}/jd.txt"
    assert row["index_status"] == "indexing"
    assert row["index_version"] == 0  # no resume indexed yet
    assert row["mode"] == "learning"
    assert row["last_active_at"]


def test_create_session_from_file_pins_current_resume_version(cloud):
    store.bump_resume_version("user-a")
    store.mark_resume_ready("user-a", 1)
    data = read("jd_no_company.txt").encode()
    code, body = call(handlers.create_session, api_event("user-a", file_body("jd.txt", data)))
    assert code == 202
    assert body["company"] == ""  # Profiler decides later
    assert store.get_session("user-a", body["session_id"])["index_version"] == 1


def test_create_session_explicit_fields_win(cloud):
    event = api_event("user-a", {"jd_text": read("jd_backend.txt"), "job_title": "Staff Engineer", "company": "NW"})
    _, body = call(handlers.create_session, event)
    assert (body["job_title"], body["company"]) == ("Staff Engineer", "NW")


@pytest.mark.parametrize("body", [{"jd_text": "   "}, {"jd_text": 7}, {"filename": "jd.png", "content_base64": "YQ=="}, {}])
def test_create_session_rejects_and_writes_nothing(cloud, body):
    code, out = call(handlers.create_session, api_event("user-a", body))
    assert 400 <= code < 500
    assert out["error"]
    assert keys(cloud["s3"]) == []
    assert cloud["ddb"].Table("SessionState").scan()["Items"] == []
