"""EvaluateAnswer definition and the voice wiring (spec 06)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import asl_runner  # noqa: E402
import tenancy  # noqa: E402
from stacks.api import ROUTES  # noqa: E402
from stacks.provisioning import RETRY_ERRORS  # noqa: E402
from stacks.security import BOUNDARY_ACTIONS  # noqa: E402
from stacks.storage import AUDIO_TAG_KEY, AUDIO_TAG_VALUE  # noqa: E402
from stacks.voice import AUDIO_SUFFIXES  # noqa: E402

SERVICE_COMMON = Path(__file__).resolve().parents[2] / "services" / "voice" / "common.py"


def _as_list(v):
    return v if isinstance(v, list) else [v]


@pytest.fixture(scope="module")
def definition(templates):
    return asl_runner.definition_from_template(templates["voice"].to_json(), "EvaluateAnswer")


def _tasks(definition):
    return [(n, s) for n, s in definition["States"].items() if s["Type"] == "Task"]


def _statements(template, role_prefix=None):
    out = []
    for res in template.find_resources("AWS::IAM::Policy").values():
        roles = [r.get("Ref", "") for r in res["Properties"].get("Roles", [])]
        if role_prefix and not any(r.startswith(role_prefix) for r in roles):
            continue
        out += _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    return out


def test_flow_order(definition):
    s = definition["States"]
    assert definition["StartAt"] == "ParseUpload"
    assert s["ParseUpload"]["Next"] == "HasUpload"
    assert s["StartTranscription"]["Next"] == "WaitForTranscribe"
    assert s["WaitForTranscribe"]["Next"] == "CheckTranscription"
    assert s["TranscribeFinished"]["Default"] == "WaitForTranscribe"
    assert [c["Next"] for c in s["TranscribeFinished"]["Choices"]] == ["FailTranscription", "FetchTranscript"]
    assert s["HasTranscript"]["Default"] == "FailTranscription"
    assert s["LoadCard"]["Next"] == "Evaluate" and s["Evaluate"]["Next"] == "ApplyResult"
    assert s["WasApplied"]["Choices"][0]["Next"] == "NotifyResult"


def test_every_task_has_a_catch_retry_and_timeout(definition):
    for name, state in _tasks(definition):
        assert state.get("Catch"), name
        assert state["TimeoutSeconds"] > 0, name
        assert state["Retry"][0]["ErrorEquals"] == RETRY_ERRORS, name


def test_failures_go_to_the_right_handler(definition):
    s = definition["States"]
    for name in ("StartTranscription", "CheckTranscription", "FetchTranscript"):
        assert s[name]["Catch"][0]["Next"] == "FailTranscription"
    for name in ("LoadCard", "Evaluate", "ApplyResult"):
        assert s[name]["Catch"][0]["Next"] == "FailEvaluation"
    assert s["FailTranscription"]["Parameters"]["stage"] == "transcription"
    assert s["FailEvaluation"]["Parameters"]["stage"] == "evaluation"
    # The result is stored before the notification, so a failed notify ends the run quietly.
    assert s["NotifyResult"]["Catch"][0]["Next"] == "Done"


def test_evaluate_reuses_invoke_agent_with_scope_from_the_state(definition):
    evaluate = definition["States"]["Evaluate"]
    assert "InvokeAgentFn" in evaluate["Resource"]
    payload = evaluate["Parameters"]["payload"]
    assert payload["action"] == "evaluate"
    assert payload["user_id.$"] == "$.user_id" and payload["session_id.$"] == "$.session_id"
    assert evaluate["Parameters"]["agent.$"] == "$.loaded.agent"


def test_execution_data_stays_out_of_the_logs(templates):
    machine = next(iter(templates["voice"].find_resources("AWS::StepFunctions::StateMachine").values()))["Properties"]
    assert machine["LoggingConfiguration"]["IncludeExecutionData"] is False
    assert machine["TracingConfiguration"] == {"Enabled": True}


def test_rule_starts_the_machine_for_recording_extensions_only(templates):
    rule = next(iter(templates["voice"].find_resources("AWS::Events::Rule").values()))["Properties"]
    assert rule["EventPattern"]["detail"]["object"]["key"] == [{"suffix": x} for x in AUDIO_SUFFIXES]

    def matches(key):
        return any(key.endswith(x) for x in AUDIO_SUFFIXES)

    assert matches("u1/audio/s1/exp-0001/abc.webm") and matches("u1/audio/s1/exp-0001/abc.wav")
    for key in ("u1/resume/v3/cv.pdf", "u1/jd/s1/jd.txt", "chunks/u1/resume-v3/x.txt", "u1/tts/s1/c.mp3", "u1/transcripts/s1/c/a.json"):
        assert not matches(key), key


def test_rule_suffixes_match_the_service_upload_types():
    text = SERVICE_COMMON.read_text()
    for suffix in AUDIO_SUFFIXES:
        ext = suffix.lstrip(".")
        assert f'("{ext}", "{ext}")' in text, ext


def test_audio_tag_matches_the_service():
    text = SERVICE_COMMON.read_text()
    assert f'AUDIO_TAG_KEY = "{AUDIO_TAG_KEY}"' in text and f'AUDIO_TAG_VALUE = "{AUDIO_TAG_VALUE}"' in text


def test_answer_hint_and_cards_routes_call_lambda_and_no_route_was_added(templates):
    # the ten from the first build plus the approved tab retry and grades list routes (tech.md 2.4)
    assert len(ROUTES) == 15
    methods = templates["api"].find_resources("AWS::ApiGateway::Method")
    proxied = [m for m in methods.values() if m["Properties"]["Integration"]["Type"] == "AWS_PROXY"]
    # the grade route joined in spec 08, then tab retry, then the session list, grades list and index refresh in spec 09,
    # then DELETE /profile, then tab submit
    assert len(proxied) == 15
    assert sum(1 for m in methods.values() if m["Properties"]["HttpMethod"] != "OPTIONS") == len(ROUTES)


def test_answer_tenant_role_writes_only_the_callers_audio(templates):
    stmts = _statements(templates["api"], "AnswerTenantRole")
    puts = [s for s in stmts if "s3:PutObject" in _as_list(s["Action"])]
    assert len(puts) == 1
    assert "${aws:PrincipalTag/user_id}/audio/*" in json.dumps(puts[0]["Resource"])
    assert "s3:PutObjectTagging" in _as_list(puts[0]["Action"])
    assert not any("s3:GetObject" in _as_list(s["Action"]) for s in stmts)


def test_submit_tab_tenant_role_reads_and_updates_only_the_callers_rows(templates):
    stmts = _statements(templates["api"], "SubmitTabTenantRole")
    actions = sorted(a for s in stmts for a in _as_list(s["Action"]))
    assert actions == ["dynamodb:GetItem", "dynamodb:UpdateItem", "kms:Decrypt", "kms:GenerateDataKey"]
    table = [s for s in stmts if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))]
    assert table and all(
        s["Condition"] == {"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["${aws:PrincipalTag/user_id}"]}} for s in table
    )


def test_submit_route_calls_its_own_function(templates):
    methods = templates["api"].find_resources("AWS::ApiGateway::Method")
    uris = [json.dumps(m["Properties"]["Integration"].get("Uri")) for m in methods.values() if m["Properties"]["HttpMethod"] == "POST"]
    assert any("SubmitTabFn" in u for u in uris)


def test_hint_tenant_role_has_no_s3(templates):
    stmts = _statements(templates["api"], "HintTenantRole")
    assert not any(a.startswith("s3:") for s in stmts for a in _as_list(s["Action"]))


def test_voice_role_actions_fit_the_boundary_and_it_is_a_listed_exception(templates):
    actions = {a for s in _statements(templates["voice"]) for a in _as_list(s["Action"])}
    assert {"transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob", "polly:SynthesizeSpeech"} <= actions
    for action in actions:
        assert action in BOUNDARY_ACTIONS or f"{action.split(':')[0]}:*" in BOUNDARY_ACTIONS, action
    assert tenancy.ROLE_EXCEPTIONS["VoiceRole"].strip()


def test_voice_role_cannot_touch_resumes_jds_or_chunks(templates):
    for s in _statements(templates["voice"], "VoiceRole"):
        if any(a.startswith("s3:") and a != "s3:ListBucket" for a in _as_list(s["Action"])):
            text = json.dumps(s["Resource"])
            assert any(f"/{folder}/*" in text for folder in ("audio", "transcripts", "tts")), text
            assert "resume" not in text and "/jd/" not in text and "chunks" not in text


def test_every_voice_role_has_the_boundary(templates):
    for name in ("voice", "api"):
        for lid, res in templates[name].find_resources("AWS::IAM::Role").items():
            if lid.startswith(("Answer", "Hint", "Cards", "DeleteAudio", "VoiceRole", "EvaluateMachineRole", "AudioRuleRole")):
                assert "PermissionsBoundary" in res["Properties"], lid
