"""DELETE /profile: scope comes from the Cognito claims, and a repeat request is the same 202."""
import hashlib
import json

import pytest

from deletion import handlers
from deletion.common import execution_name

from .conftest import DELETE_MACHINE


def event(user="user-a", body=None):
    out = {"requestContext": {"authorizer": {"claims": {"sub": user}}}}
    if body is not None:
        out["body"] = json.dumps(body)
    return out


def test_starts_one_run_for_the_caller(cloud):
    out = handlers.start_deletion(event("user-a"), None)
    assert out["statusCode"] == 202 and json.loads(out["body"]) == {"status": "deleting"}
    (run,) = cloud["steps"].started
    assert run["arn"] == DELETE_MACHINE and run["input"] == {"user_id": "user-a"}


def test_the_body_and_path_cannot_name_another_user(cloud):
    handlers.start_deletion({**event("user-a", {"user_id": "user-b"}), "pathParameters": {"id": "user-b"}}, None)
    assert [r["input"] for r in cloud["steps"].started] == [{"user_id": "user-a"}]


def test_the_execution_name_is_a_hash_not_the_user_id(cloud):
    handlers.start_deletion(event("user-a"), None)
    name = cloud["steps"].started[0]["name"]
    assert name == execution_name("user-a") and "user-a" not in name
    assert name == "del-" + hashlib.sha256(b"user-a").hexdigest()[:48] and len(name) <= 80


def test_a_repeat_request_while_running_is_the_same_202_and_starts_nothing(cloud):
    first = handlers.start_deletion(event("user-a"), None)
    again = handlers.start_deletion(event("user-a"), None)
    assert first["statusCode"] == again["statusCode"] == 202 and first["body"] == again["body"]
    assert len(cloud["steps"].started) == 1


def test_a_new_request_after_a_finished_run_starts_a_new_one(cloud):
    handlers.start_deletion(event("user-a"), None)
    run_arn = DELETE_MACHINE.replace(":stateMachine:", ":execution:") + ":" + execution_name("user-a")
    cloud["steps"].status[run_arn] = "SUCCEEDED"
    out = handlers.start_deletion(event("user-a"), None)
    assert out["statusCode"] == 202
    names = [r["name"] for r in cloud["steps"].started]
    assert len(names) == 2 and names[1].startswith(names[0] + "-")


@pytest.mark.parametrize("ev", [{}, {"requestContext": {}}, event(""), event("chunks"), event("a/b")])
def test_no_valid_claim_is_401_and_starts_nothing(cloud, ev):
    assert handlers.start_deletion(ev, None)["statusCode"] == 401
    assert cloud["steps"].started == []


def test_other_start_errors_are_500(cloud, monkeypatch):
    class Boom:
        def start_execution(self, **kwargs):
            raise RuntimeError("down")

    monkeypatch.setattr(handlers.aws, "stepfunctions", lambda: Boom())
    assert handlers.start_deletion(event(), None)["statusCode"] == 500
