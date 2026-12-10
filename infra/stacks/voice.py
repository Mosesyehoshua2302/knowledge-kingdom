"""Voice answer loop (spec 06).

`VoiceApi` holds the four API-facing Lambdas and lives in ApiStack, so the REST methods
can point at them. `VoiceStack` holds the EvaluateAnswer state machine, its step
Lambdas and the rule that starts it when a recording lands in S3.
"""
import hashlib
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

import iam_helpers
from bundling import LocalBundler
from config import Config
from nag import acknowledge

from .provisioning import AGENT_TASK_TIMEOUT, QUICK_TASK_TIMEOUT, RETRY_ERRORS

REPO = Path(__file__).resolve().parents[2]
VOICE_DIR = REPO / "services" / "voice"
PROVISIONING_DIR = REPO / "services" / "provisioning"
SHARED_DIR = REPO / "agents" / "shared"
RUNTIME = lambda_.Runtime.PYTHON_3_12

# Recordings are `{user_id}/audio/{session_id}/{card_id}/{attempt_id}.{ext}`. The rule only
# matches the two recording extensions, with no wildcard: `*/audio/*/*/*` would be rejected as
# too complex, like the ingestion rule was. ParseUpload checks the exact layout and the
# attempt record, and skips anything else (Polly files are .mp3, transcripts .json).
AUDIO_SUFFIXES = [".webm", ".wav"]
POLL_SECONDS = 5


def _source_hash() -> str:
    digest = hashlib.sha256()
    for root in (VOICE_DIR, PROVISIONING_DIR, SHARED_DIR):
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.relative_to(root).parts:
                digest.update(str(path.relative_to(root.parent)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def voice_code() -> lambda_.Code:
    """One asset for every voice function. Handlers are `voice.handlers.<name>`.
    It carries services/provisioning too, because the pipeline reuses its WebSocket notify code.
    """
    bundler = LocalBundler(
        VOICE_DIR / "requirements.txt",
        trees={"voice": VOICE_DIR, "provisioning": PROVISIONING_DIR, "agents/shared": SHARED_DIR},
        files={"agents/__init__.py": ""},
    )
    return lambda_.Code.from_asset(
        str(VOICE_DIR),
        asset_hash_type=cdk.AssetHashType.CUSTOM,
        asset_hash=_source_hash(),
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=bundler, command=["false"]),
    )


def voice_function(scope, fn_id: str, handler: str, role: iam.Role, env: dict, timeout: cdk.Duration, memory: int = 256):
    log_group = logs.LogGroup(scope, f"{fn_id}Logs", retention=logs.RetentionDays.ONE_MONTH)
    log_group.grant_write(role)
    fn = lambda_.Function(
        scope,
        fn_id,
        runtime=RUNTIME,
        architecture=lambda_.Architecture.ARM_64,
        code=voice_code(),
        handler=f"voice.handlers.{handler}",
        role=role,
        environment=env,
        timeout=timeout,
        memory_size=memory,
        log_group=log_group,
    )
    acknowledge(
        fn,
        "AwsSolutions-L1",
        "Python 3.12 is the project runtime (specs/README.md assumptions). Move all functions together when that changes.",
    )
    return fn


class VoiceApi(Construct):
    """submit_answer, request_hint, submit_tab, list_cards and delete_audio.

    Each function has its own handler role and tenant role. A request assumes the tenant role
    with the caller's Cognito `sub` as the `user_id` tag, so IAM limits S3 and DynamoDB to
    that user's own keys and items.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        key: kms.IKey,
        bucket: s3.IBucket,
        user_profile: dynamodb.ITable,
        session_state: dynamodb.ITable,
        boundary: iam.IManagedPolicy,
    ) -> None:
        super().__init__(scope, construct_id)
        stack = cdk.Stack.of(self)
        principal = iam.ServicePrincipal("lambda.amazonaws.com")
        base_env = {
            "DOCS_BUCKET": bucket.bucket_name,
            "SESSION_TABLE": session_state.table_name,
            "USER_PROFILE_TABLE": user_profile.table_name,
        }
        s3_reason = "Object grants end in '*' under ${aws:PrincipalTag/user_id}/<folder>/, so each request reaches only its own user's files."

        def pair(name: str):
            role = iam_helpers.new_role(stack, f"{name}Role", principal, boundary)
            tenant = iam_helpers.new_tenant_role(stack, f"{name}TenantRole", role, boundary)
            return role, tenant

        def make(name: str, handler: str, role, tenant, seconds: int):
            fn = voice_function(
                stack, f"{name}Fn", handler, role, {**base_env, "TENANT_ROLE_ARN": tenant.role_arn}, cdk.Duration.seconds(seconds)
            )
            acknowledge(role, "AwsSolutions-IAM5", "Only log writes, which end in ':*' because Lambda names the log streams.")
            return fn

        # POST /sessions/{id}/cards/{card_id}/answer: signs an upload form for the user's own audio folder.
        role, tenant = pair("Answer")
        iam_helpers.grant_tenant_table(tenant, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_tenant_objects(tenant, bucket, ["s3:PutObject", "s3:PutObjectTagging"], "audio/*")
        iam_helpers.grant_key(tenant, key, ["kms:GenerateDataKey", "kms:Decrypt"])
        acknowledge(tenant, "AwsSolutions-IAM5", s3_reason)
        self.submit_answer = make("Answer", "submit_answer", role, tenant, 30)

        # POST /sessions/{id}/cards/{card_id}/hint
        role, tenant = pair("Hint")
        iam_helpers.grant_tenant_table(tenant, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_key(tenant, key, ["kms:GenerateDataKey", "kms:Decrypt"])
        self.request_hint = make("Hint", "request_hint", role, tenant, 15)

        # POST /sessions/{id}/tabs/{tab}/submit: locks one tab of the user's own session and scores it in code.
        role, tenant = pair("SubmitTab")
        iam_helpers.grant_tenant_table(tenant, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_key(tenant, key, ["kms:GenerateDataKey", "kms:Decrypt"])
        self.submit_tab = make("SubmitTab", "submit_tab", role, tenant, 15)
        # GET /sessions/{id}/tabs/{tab}/cards (with optional Polly prompt audio)
        role, tenant = pair("Cards")
        iam_helpers.grant_tenant_table(tenant, session_state, ["dynamodb:GetItem"])
        iam_helpers.grant_tenant_table(tenant, user_profile, ["dynamodb:GetItem"])
        iam_helpers.grant_tenant_objects(tenant, bucket, ["s3:GetObject", "s3:PutObject"], "tts/*")
        iam_helpers.grant_key(tenant, key, ["kms:GenerateDataKey", "kms:Decrypt"])
        tenant.add_to_principal_policy(iam.PolicyStatement(actions=["polly:SynthesizeSpeech"], resources=["*"]))
        acknowledge(
            tenant,
            "AwsSolutions-IAM5",
            s3_reason + " Polly's SynthesizeSpeech has no resource-level permissions, so it is granted on '*'.",
        )
        self.list_cards = make("Cards", "list_cards", role, tenant, 60)

        # Delete recordings on request. No route yet; spec 09 (DELETE /profile) and session delete call it.
        role, tenant = pair("DeleteAudio")
        iam_helpers.grant_tenant_objects(tenant, bucket, ["s3:DeleteObject"], "audio/*")
        iam_helpers.grant_tenant_objects(tenant, bucket, ["s3:DeleteObject"], "transcripts/*")
        acknowledge(tenant, "AwsSolutions-IAM5", s3_reason)
        self.delete_audio = make("DeleteAudio", "delete_audio", role, tenant, 120)


class VoiceStack(cdk.Stack):
    """EvaluateAnswer: Transcribe, evaluate with the owning specialist, apply, notify."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        bucket: s3.IBucket,
        user_profile: dynamodb.ITable,
        session_state: dynamodb.ITable,
        connections: dynamodb.ITable,
        ws_api_id: str,
        ws_stage: str,
        invoke_agent: lambda_.IFunction,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        role = iam_helpers.new_role(self, "VoiceRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        reason = (
            "Runs EvaluateAnswer steps for whichever user recorded the answer. user_id and session_id come from the "
            "audio object key and the attempt row it matches, never from a model."
        )
        iam_helpers.grant_service_table(role, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"], reason)
        iam_helpers.grant_service_table(role, user_profile, ["dynamodb:GetItem"], "Reads the user's Polly voice preference.")
        iam_helpers.grant_service_table(
            role,
            connections,
            ["dynamodb:Query", "dynamodb:DeleteItem"],
            "Finds one user's open sockets through the user_id-index GSI and removes dead ones.",
            index_names=["user_id-index"],
        )
        # Transcribe reads the recording and writes its output with this role's credentials.
        iam_helpers.grant_service_objects(role, bucket, ["s3:GetObject"], reason, "*/audio/*")
        iam_helpers.grant_service_objects(role, bucket, ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], reason, "*/transcripts/*")
        iam_helpers.grant_service_objects(role, bucket, ["s3:GetObject", "s3:PutObject"], reason, "*/tts/*")
        iam_helpers.grant_service_list(role, bucket, ["*/tts/*"], "Lets the Polly cache check tell a missing file from a denied one.")
        iam_helpers.grant_key(role, key, ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey", "kms:DescribeKey"])
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob"],
                resources=[f"arn:{self.partition}:transcribe:{self.region}:{self.account}:transcription-job/*"],
            )
        )
        role.add_to_principal_policy(iam.PolicyStatement(actions=["polly:SynthesizeSpeech"], resources=["*"]))
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["execute-api:ManageConnections"],
                resources=[f"arn:{self.partition}:execute-api:{self.region}:{self.account}:{ws_api_id}/{ws_stage}/POST/@connections/*"],
            )
        )
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "System role: object grants use '*' for the user id because it serves every user, and isolation is in code "
            "(keys and rows are built from the verified ids in the upload event). Transcription job names are generated per "
            "attempt, so that grant ends in '/*'. SynthesizeSpeech has no resource-level permissions. Log grants end in ':*'. "
            "@connections/* is the WebSocket callback path for any connection id.",
        )
        env = {
            "DOCS_BUCKET": bucket.bucket_name,
            "SESSION_TABLE": session_state.table_name,
            "USER_PROFILE_TABLE": user_profile.table_name,
            "CONNECTIONS_TABLE": connections.table_name,
            "WS_ENDPOINT": f"https://{ws_api_id}.execute-api.{self.region}.{self.url_suffix}/{ws_stage}",
            "KMS_KEY_ARN": key.key_arn,
        }

        def fn(fn_id: str, handler: str, seconds: int = 30):
            return voice_function(self, fn_id, handler, role, env, cdk.Duration.seconds(seconds))

        self.parse_upload = fn("ParseUploadFn", "parse_upload")
        self.start_transcription = fn("StartTranscriptionFn", "start_transcription")
        self.check_transcription = fn("CheckTranscriptionFn", "check_transcription")
        self.fetch_transcript = fn("FetchTranscriptFn", "fetch_transcript")
        self.load_card = fn("LoadCardFn", "load_card")
        self.apply_result = fn("ApplyResultFn", "apply_result")
        self.notify_result = fn("NotifyResultFn", "notify_result", 60)
        self.fail_attempt = fn("FailAttemptFn", "fail_attempt")
        self._build_state_machine(cfg, key, bucket, invoke_agent, boundary)

    def _invoke(self, state_id: str, fn: lambda_.IFunction, payload: dict, result_path: str, timeout=QUICK_TASK_TIMEOUT):
        task = tasks.LambdaInvoke(
            self,
            state_id,
            lambda_function=fn,
            payload=sfn.TaskInput.from_object(payload),
            payload_response_only=True,
            retry_on_service_exceptions=False,
            result_path=result_path,
            task_timeout=sfn.Timeout.duration(timeout),
        )
        task.add_retry(errors=RETRY_ERRORS, max_attempts=2, backoff_rate=2, interval=cdk.Duration.seconds(2))
        return task

    def _build_state_machine(self, cfg: Config, key: kms.IKey, bucket: s3.IBucket, invoke_agent, boundary) -> None:
        J = sfn.JsonPath
        ids = {"user_id": J.string_at("$.user_id"), "session_id": J.string_at("$.session_id"), "attempt_id": J.string_at("$.attempt_id")}
        with_card = {**ids, "card_id": J.string_at("$.card_id")}

        handled = sfn.Succeed(self, "AttemptFailedAndRecorded")
        stuck = sfn.Fail(self, "AttemptNotRecorded", error="AttemptNotRecorded", cause="The failure could not be written to the attempt")
        fail_tx = self._invoke("FailTranscription", self.fail_attempt, {**ids, "stage": "transcription", "state": J.object_at("$")}, J.DISCARD)
        fail_ev = self._invoke("FailEvaluation", self.fail_attempt, {**ids, "stage": "evaluation", "state": J.object_at("$")}, J.DISCARD)
        for task in (fail_tx, fail_ev):
            task.add_catch(stuck, errors=["States.ALL"], result_path=J.DISCARD)
            task.next(handled)

        parse = self._invoke("ParseUpload", self.parse_upload, {"detail": J.object_at("$.detail")}, "$")
        parse.add_catch(
            sfn.Fail(self, "UploadNotUnderstood", error="UploadNotUnderstood", cause="The upload event could not be read"),
            errors=["States.ALL"],
            result_path=J.DISCARD,
        )
        start = self._invoke(
            "StartTranscription",
            self.start_transcription,
            {**with_card, "media_format": J.string_at("$.media_format"), "audio_key": J.string_at("$.audio_key")},
            "$.job",
        )
        wait = sfn.Wait(self, "WaitForTranscribe", time=sfn.WaitTime.duration(cdk.Duration.seconds(POLL_SECONDS)))
        check = self._invoke("CheckTranscription", self.check_transcription, {**ids, "job": J.object_at("$.job")}, "$.job")
        fetch = self._invoke("FetchTranscript", self.fetch_transcript, with_card, "$.transcript")
        load = self._invoke("LoadCard", self.load_card, ids, "$.loaded")
        evaluate = self._invoke(
            "Evaluate",
            invoke_agent,
            {
                "agent": J.string_at("$.loaded.agent"),
                "payload": {
                    "user_id": J.string_at("$.user_id"),
                    "session_id": J.string_at("$.session_id"),
                    "action": "evaluate",
                    "card": J.object_at("$.loaded.card"),
                    "transcript": J.string_at("$.transcript.text"),
                },
            },
            "$.result",
            AGENT_TASK_TIMEOUT,
        )
        apply = self._invoke(
            "ApplyResult",
            self.apply_result,
            {**ids, "agent": J.string_at("$.loaded.agent"), "result": J.object_at("$.result")},
            "$.applied",
        )
        notify = self._invoke("NotifyResult", self.notify_result, ids, J.DISCARD, cdk.Duration.seconds(90))
        done = sfn.Succeed(self, "Done")
        # The result is already stored, so a failed notification must not fail the attempt.
        notify.add_catch(done, errors=["States.ALL"], result_path=J.DISCARD)

        for task in (start, check, fetch):
            task.add_catch(fail_tx, errors=["States.ALL"], result_path="$.error")
        for task in (load, evaluate, apply):
            task.add_catch(fail_ev, errors=["States.ALL"], result_path="$.error")

        parse.next(
            sfn.Choice(self, "HasUpload")
            .when(sfn.Condition.boolean_equals("$.skip", True), sfn.Succeed(self, "NothingToDo"))
            .otherwise(start)
        )
        start.next(wait)
        wait.next(check)
        check.next(
            sfn.Choice(self, "TranscribeFinished")
            .when(sfn.Condition.boolean_equals("$.job.failed", True), fail_tx)
            .when(sfn.Condition.boolean_equals("$.job.done", True), fetch)
            .otherwise(wait)
        )
        fetch.next(sfn.Choice(self, "HasTranscript").when(sfn.Condition.boolean_equals("$.transcript.ok", True), load).otherwise(fail_tx))
        load.next(evaluate)
        evaluate.next(apply)
        apply.next(
            sfn.Choice(self, "WasApplied")
            .when(sfn.Condition.boolean_equals("$.applied.applied", True), notify)
            .otherwise(sfn.Succeed(self, "AlreadySettled"))
        )
        notify.next(done)

        log_group = logs.LogGroup(self, "StateMachineLogs", retention=logs.RetentionDays.ONE_MONTH, encryption_key=key)
        sm_role = iam_helpers.new_role(self, "EvaluateMachineRole", iam.ServicePrincipal("states.amazonaws.com"), boundary)
        self.state_machine = sfn.StateMachine(
            self,
            "EvaluateAnswer",
            state_machine_name=f"{cfg.prefix}-EvaluateAnswer",
            definition_body=sfn.DefinitionBody.from_chainable(parse),
            role=sm_role,
            timeout=cdk.Duration.minutes(20),
            tracing_enabled=True,
            # Execution data holds transcripts, so it stays out of the logs.
            logs=sfn.LogOptions(destination=log_group, level=sfn.LogLevel.ALL, include_execution_data=False),
        )
        acknowledge(
            sm_role,
            "AwsSolutions-IAM5",
            "Invoke grants cover each function's versions (':*'). Log delivery and X-Ray actions do not support resource-level ARNs.",
        )
        # Starts one execution per .webm or .wav upload. ParseUpload ends the run early for anything that is not a recording we asked for.
        rule_role = iam_helpers.new_role(self, "AudioRuleRole", iam.ServicePrincipal("events.amazonaws.com"), boundary)
        self.state_machine.grant_start_execution(rule_role)
        self.rule = events.Rule(
            self,
            "AudioUploaded",
            event_pattern=events.EventPattern(
                source=["aws.s3"],
                detail_type=["Object Created"],
                detail={"bucket": {"name": [bucket.bucket_name]}, "object": {"key": [{"suffix": x} for x in AUDIO_SUFFIXES]}},
            ),
            targets=[targets.SfnStateMachine(self.state_machine, role=rule_role)],
        )
