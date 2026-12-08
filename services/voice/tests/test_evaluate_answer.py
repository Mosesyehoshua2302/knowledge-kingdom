"""Run the real EvaluateAnswer definition with stubbed Transcribe and specialist, on moto S3 and DynamoDB.

The definition comes from the infra snapshot (infra/tests/snapshots/voice.json), which the
infra tests keep in step with the CDK code.
"""
import json
from pathlib import Path

import pytest

import asl_runner
from asl_runner import Runner, TaskError
from provisioning import handlers as prov
from voice import handlers, store
from voice.common import OWNER
from voice.tests.helpers import BUCKET, api_event, evaluation, follow_card, row, sent_to, set_mode

SNAPSHOT = Path(__file__).resolve().parents[3] / "infra" / "tests" / "snapshots" / "voice.json"
GOOD = {"content_type": "audio/webm", "size_bytes": 1000, "duration_seconds": 30}
ALL_SPECIALISTS = tuple(OWNER.values())


@pytest.fixture(scope="module")
def definition():
    return asl_runner.definition_from_template(json.loads(SNAPSHOT.read_text()), "EvaluateAnswer")


class Specialist:
    """Stands in for invoke_agent. All four specialists are 'deployed' unless told otherwise."""

    def __init__(self, outcome="cleared", deployed=ALL_SPECIALISTS):
        self.outcome = outcome
        self.deployed = set(deployed)
        self.calls = []

    def __call__(self, event):
        self.calls.append(event)
        agent, payload = event["agent"], event["payload"]
        if agent not in self.deployed:
            # The real invoke_agent raises AgentNotDeployed, and Lambda reports the class name as the error.
            with pytest.raises(prov.AgentNotDeployed):
                prov._runtime_arn(agent)
            raise TaskError("AgentNotDeployed", f"no runtime is deployed for agent {agent!r}")
        assert payload["action"] == "evaluate" and payload["transcript"]
        card = payload["card"]
        follow = follow_card(card["card_id"]) if self.outcome == "follow_up" else None
        return evaluation(card["card_id"], self.outcome, follow_up=follow)


def machine(definition, specialist):
    return Runner(
        definition,
        {
            "ParseUploadFn": handlers.parse_upload,
            "StartTranscriptionFn": handlers.start_transcription,
            "CheckTranscriptionFn": handlers.check_transcription,
            "FetchTranscriptFn": handlers.fetch_transcript,
            "LoadCardFn": handlers.load_card,
            "interview-coach-dev-provisioning:ExportsOutputFnGetAttInvokeAgentFn": specialist,
            "ApplyResultFn": handlers.apply_result,
            "NotifyResultFn": handlers.notify_result,
            "FailAttemptFn": handlers.fail_attempt,
        },
    )


def upload(cloud, user="user-a", card_id="exp-0001", size=1000):
    """Ask for an upload form, put the file where it says, and return the S3 event."""
    out = handlers.submit_answer(api_event(user, {"id": "s1", "card_id": card_id}, GOOD), None)
    body = json.loads(out["body"])
    key = body["upload"]["fields"]["key"]
    cloud["s3"].put_object(Bucket=BUCKET, Key=key, Body=b"\x1a\x45" * 10, Tagging="retention=audio-30d")
    event = {"detail-type": "Object Created", "source": "aws.s3",
             "detail": {"bucket": {"name": BUCKET}, "object": {"key": key, "size": size}}}
    return body["attempt_id"], event


def test_learning_answer_end_to_end(definition, cloud):
    specialist = Specialist("follow_up")
    attempt_id, event = upload(cloud)
    machine(definition, specialist).run(event)
    item = row(cloud)
    attempt = item["attempts"][attempt_id]
    assert attempt["status"] == "applied" and attempt["transcript"].startswith("I led the migration")
    assert attempt["evaluation"]["outcome"] == "follow_up"
    assert item["flashcards"][0]["status"] == "in_progress"
    assert item["flashcards"][-1]["card_id"] == "exp-0001-f1"
    assert item["topic_coverage"]["migration"]["agent"] == "experience_auditor"
    # Transcribe was asked for en-US, the user's own output key, and our KMS key.
    job = cloud["transcribe"].started[0]
    assert job["LanguageCode"] == "en-US" and job["MediaFormat"] == "webm"
    assert job["OutputKey"] == f"user-a/transcripts/s1/exp-0001/{attempt_id}.json"
    assert job["Media"]["MediaFileUri"] == f"s3://{BUCKET}/user-a/audio/s1/exp-0001/{attempt_id}.webm"
    # The raw Transcribe output is removed once the text is stored.
    listed = cloud["s3"].list_objects_v2(Bucket=BUCKET, Prefix="user-a/transcripts/").get("Contents", [])
    assert listed == []
    # The specialist got the card without the tab tag and with the scope from the key.
    call = specialist.calls[0]
    assert call["agent"] == "experience_auditor"
    assert call["payload"]["user_id"] == "user-a" and "tab" not in call["payload"]["card"]
    events = sent_to(cloud, "user-a")
    assert [e["type"] for e in events] == ["evaluation_ready"]
    ready = events[0]
    assert ready["status"] == "evaluated" and ready["feedback"] and ready["feedback_audio_url"]
    assert ready["follow_up_card"]["prompt_audio_url"]
    assert sent_to(cloud, "user-b") == []


def test_grill_answer_sends_only_an_acknowledgement_and_no_polly(definition, cloud):
    set_mode(cloud, "grill")
    attempt_id, event = upload(cloud)
    machine(definition, Specialist("cleared")).run(event)
    [ready] = sent_to(cloud, "user-a")
    assert ready == {"type": "evaluation_ready", "session_id": "s1", "card_id": "exp-0001", "attempt_id": attempt_id, "status": "received"}
    assert cloud["polly"].calls == []
    stored = row(cloud)["attempts"][attempt_id]["evaluation"]
    assert stored["feedback"] and stored["feedback_deferred"] is True


def test_repeated_upload_event_runs_once(definition, cloud):
    specialist = Specialist("cleared")
    attempt_id, event = upload(cloud)
    machine(definition, specialist).run(event)
    machine(definition, specialist).run(event)  # S3 or EventBridge delivered it twice
    assert len(specialist.calls) == 1 and len(cloud["transcribe"].started) == 1
    assert row(cloud)["streak"]["experience"] == 1


def test_apply_step_run_twice_counts_once(definition, cloud):
    attempt_id, event = upload(cloud)
    runner = machine(definition, Specialist("cleared"))
    runner.run(event)
    apply_event = next(e for name, e in runner.calls if name == "ApplyResultFn")
    assert handlers.apply_result(apply_event) == {"applied": False, "reason": "already_applied"}
    assert row(cloud)["streak"]["experience"] == 1


def test_empty_transcript_keeps_the_card_open_and_tells_the_user(definition, cloud):
    cloud["transcribe"].text = "   "
    attempt_id, event = upload(cloud)
    machine(definition, Specialist()).run(event)
    item = row(cloud)
    assert item["attempts"][attempt_id]["status"] == "failed_transcription"
    assert item["attempts"][attempt_id]["reason"] == "empty_transcript"
    assert item["flashcards"][0]["status"] == "in_progress"
    [failed] = sent_to(cloud, "user-a")
    assert failed["type"] == "evaluation_failed" and failed["reason"] == "empty_transcript" and failed["message"]
    # The user can record again and the first attempt is still on record.
    cloud["transcribe"].text = "I picked the strangler pattern."
    second, event2 = upload(cloud)
    machine(definition, Specialist()).run(event2)
    item = row(cloud)
    assert item["attempts"][attempt_id]["status"] == "failed_transcription"
    assert item["attempts"][second]["status"] == "applied" and item["flashcards"][0]["status"] == "cleared"


def test_transcribe_failure(definition, cloud):
    cloud["transcribe"].status = "FAILED"
    attempt_id, event = upload(cloud)
    machine(definition, Specialist()).run(event)
    item = row(cloud)
    assert item["attempts"][attempt_id]["status"] == "failed_transcription"
    assert item["attempts"][attempt_id]["reason"] == "transcription_failed"
    assert item["flashcards"][0]["status"] == "in_progress"
    assert [e["type"] for e in sent_to(cloud, "user-a")] == ["evaluation_failed"]


def test_transcribe_that_never_finishes_gives_up(definition, cloud, monkeypatch):
    monkeypatch.setattr(handlers, "MAX_POLLS", 3)
    cloud["transcribe"].in_progress_polls = None
    attempt_id, event = upload(cloud)
    machine(definition, Specialist()).run(event)
    assert row(cloud)["attempts"][attempt_id]["status"] == "failed_transcription"
    assert cloud["transcribe"].polls == 3


def test_start_error_is_a_transcription_failure(definition, cloud, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("throttled")

    monkeypatch.setattr(cloud["transcribe"], "start_transcription_job", broken)
    attempt_id, event = upload(cloud)
    machine(definition, Specialist()).run(event)
    assert row(cloud)["attempts"][attempt_id]["status"] == "failed_transcription"


def test_recording_longer_than_three_minutes_is_rejected_after_transcription(definition, cloud):
    cloud["transcribe"].end_time = 240.0
    attempt_id, event = upload(cloud)
    specialist = Specialist()
    machine(definition, specialist).run(event)
    assert row(cloud)["attempts"][attempt_id]["reason"] == "too_long"
    assert specialist.calls == []


def test_oversized_object_is_rejected_without_transcribing(definition, cloud):
    attempt_id, event = upload(cloud, size=11 * 1024 * 1024)
    machine(definition, Specialist()).run(event)
    assert row(cloud)["attempts"][attempt_id]["reason"] == "too_large"
    assert cloud["transcribe"].started == []


def _make_first_card(cloud, card_id, tab):
    cards = row(cloud)["flashcards"]
    cards[0] = {**cards[0], "card_id": card_id, "card_type": tab, "tab": tab}
    cloud["sessions"].update_item(
        Key={"user_id": "user-a", "session_id": "s1"}, UpdateExpression="SET flashcards = :c", ExpressionAttributeValues={":c": cards}
    )


@pytest.mark.parametrize("card_id, tab", [("tech-0001", "technical"), ("beh-0001", "behavioral"), ("co-0001", "company")])
def test_every_card_type_reaches_its_deployed_specialist(definition, cloud, card_id, tab):
    _make_first_card(cloud, card_id, tab)
    specialist = Specialist("cleared")
    attempt_id, event = upload(cloud, card_id=card_id)
    machine(definition, specialist).run(event)
    assert [c["agent"] for c in specialist.calls] == [OWNER[tab]]
    item = row(cloud)
    assert item["attempts"][attempt_id]["status"] == "applied"
    assert item["flashcards"][0]["status"] == "cleared"


def test_specialist_not_deployed_is_a_clean_failed_attempt(definition, cloud, monkeypatch):
    # The Technical runtime ARN is missing from this deployment.
    deployed = tuple(a for a in ALL_SPECIALISTS if a != "technical")
    arns = {a: f"arn:aws:bedrock-agentcore:us-east-1:111111111111:runtime/{a}" for a in deployed}
    monkeypatch.setenv("AGENT_RUNTIME_ARNS", json.dumps(arns))
    _make_first_card(cloud, "tech-0001", "technical")
    attempt_id, event = upload(cloud, card_id="tech-0001")
    machine(definition, Specialist(deployed=deployed)).run(event)  # no exception: the machine ends in a Succeed state
    item = row(cloud)
    attempt = item["attempts"][attempt_id]
    assert attempt["status"] == "failed_evaluation" and attempt["reason"] == "specialist_unavailable"
    assert attempt["transcript"]  # kept for a manual retry
    assert item["flashcards"][0]["status"] == "in_progress"
    assert "streak" not in item or "technical" not in item["streak"]
    [failed] = sent_to(cloud, "user-a")
    assert failed["type"] == "evaluation_failed" and failed["reason"] == "specialist_unavailable"


def test_invalid_evaluation_is_a_failed_evaluation(definition, cloud):
    class Bad(Specialist):
        def __call__(self, event):
            return {**super().__call__(event), "score": 500}

    attempt_id, event = upload(cloud)
    machine(definition, Bad()).run(event)
    item = row(cloud)
    assert item["attempts"][attempt_id]["status"] == "failed_evaluation"
    assert item["flashcards"][0]["status"] == "in_progress" and "streak" not in item


def test_unknown_keys_and_forged_uploads_start_nothing(definition, cloud):
    specialist = Specialist()
    runner = machine(definition, specialist)
    for key in ("user-a/resume/v1/cv.pdf", "user-a/audio/s1/exp-0001/notanattempt.webm", "chunks/user-a/x.txt"):
        runner.run({"detail": {"bucket": {"name": BUCKET}, "object": {"key": key, "size": 10}}})
    # user-b writing under user-a's prefix cannot reuse user-b's attempt id either.
    attempt_b, event_b = upload(cloud, user="user-b")
    forged = event_b["detail"]["object"]["key"].replace("user-b/", "user-a/")
    runner.run({"detail": {"bucket": {"name": BUCKET}, "object": {"key": forged, "size": 10}}})
    runner.run({"detail": {"bucket": {"name": "other-bucket"}, "object": event_b["detail"]["object"]}})
    assert specialist.calls == [] and cloud["transcribe"].started == []
    assert "attempts" not in row(cloud, "user-a")
    assert row(cloud, "user-b")["attempts"][attempt_b]["status"] == "awaiting_upload"


def test_cross_user_runs_stay_in_their_own_rows(definition, cloud):
    a, event_a = upload(cloud, "user-a")
    b, event_b = upload(cloud, "user-b")
    machine(definition, Specialist("cleared")).run(event_a)
    machine(definition, Specialist("failed")).run(event_b)
    assert row(cloud, "user-a")["streak"]["experience"] == 1 and a not in row(cloud, "user-b")["attempts"]
    assert row(cloud, "user-b")["streak"]["experience"] == -1 and b not in row(cloud, "user-a")["attempts"]
    assert all(e["attempt_id"] == a for e in sent_to(cloud, "user-a"))
    assert all(e["attempt_id"] == b for e in sent_to(cloud, "user-b"))


def test_notification_failure_does_not_undo_the_result(definition, cloud, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("socket api down")

    monkeypatch.setattr(handlers.notify, "push_quietly", broken)
    attempt_id, event = upload(cloud)
    machine(definition, Specialist()).run(event)
    assert row(cloud)["attempts"][attempt_id]["status"] == "applied"


def test_store_attempt_helpers_need_both_ids(cloud):
    with pytest.raises(ValueError):
        store.get_attempt("", "s1", "a")
    with pytest.raises(ValueError):
        store.apply_result("user-a", "", "a", evaluation(), "x")
