"""Profile deletion (spec 09): DELETE /profile and the DeleteProfile state machine.

`DeletionApi` holds the start Lambda and lives in ApiStack, so the REST method can point at it.
ApiStack is built before DeletionStack, so the Lambda gets the state machine ARN from its fixed
name instead of an import, which would make a stack cycle.

`DeletionStack` holds the worker Lambdas and the state machine. Every step is safe to run again,
so each task retries. The Cognito user is not deleted in v1.
"""
import hashlib
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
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

REPO = Path(__file__).resolve().parents[2]
DELETION_DIR = REPO / "services" / "deletion"
VOICE_DIR = REPO / "services" / "voice"
SHARED_DIR = REPO / "agents" / "shared"
RUNTIME = lambda_.Runtime.PYTHON_3_12

# Machines whose running executions are stopped first: provisioning, grading and answer evaluation.
STOPPED_MACHINES = ("ProvisionSession", "GradeSession", "EvaluateAnswer")

# A step that fails for any reason is tried again, because every step only removes what is left.
STEP_RETRY = dict(errors=["States.ALL"], max_attempts=3, backoff_rate=2, interval=cdk.Duration.seconds(5))
STEP_TIMEOUT = cdk.Duration.seconds(330)
# EvaluateAnswer polls Transcribe for up to ten minutes (120 polls, 5 seconds apart). One more minute covers a
# StartTranscription call that was mid-flight when the run was stopped.
TRANSCRIBE_WAIT = cdk.Duration.minutes(11)
LAMBDA_TIMEOUT = cdk.Duration.seconds(300)


def state_machine_name(cfg: Config) -> str:
    return f"{cfg.prefix}-DeleteProfile"


def session_state_machine_name(cfg: Config) -> str:
    return f"{cfg.prefix}-DeleteSession"


def _source_hash() -> str:
    digest = hashlib.sha256()
    for root in (DELETION_DIR, VOICE_DIR, SHARED_DIR):
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.relative_to(root).parts:
                digest.update(str(path.relative_to(root.parent)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def deletion_code() -> lambda_.Code:
    """One asset for every deletion function. Handlers are `deletion.handlers.<name>`.

    It carries services/voice for `audio.delete_audio` and agents/shared, which voice imports.
    """
    bundler = LocalBundler(
        DELETION_DIR / "requirements.txt",
        trees={"deletion": DELETION_DIR, "voice": VOICE_DIR, "agents/shared": SHARED_DIR},
        files={"agents/__init__.py": ""},
    )
    return lambda_.Code.from_asset(
        str(DELETION_DIR),
        asset_hash_type=cdk.AssetHashType.CUSTOM,
        asset_hash=_source_hash(),
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=bundler, command=["false"]),
    )


def deletion_function(scope, fn_id: str, handler: str, role: iam.Role, env: dict, timeout: cdk.Duration):
    log_group = logs.LogGroup(scope, f"{fn_id}Logs", retention=logs.RetentionDays.ONE_MONTH)
    log_group.grant_write(role)
    fn = lambda_.Function(
        scope,
        fn_id,
        runtime=RUNTIME,
        architecture=lambda_.Architecture.ARM_64,
        code=deletion_code(),
        handler=f"deletion.handlers.{handler}",
        role=role,
        environment=env,
        timeout=timeout,
        memory_size=256,
        log_group=log_group,
    )
    acknowledge(
        fn,
        "AwsSolutions-L1",
        "Python 3.12 is the project runtime (specs/README.md assumptions). Move all functions together when that changes.",
    )
    return fn


class DeletionApi(Construct):
    """DELETE /profile. Starts the DeleteProfile run for the caller. No data access of its own."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        session_state: dynamodb.ITable,
        boundary: iam.IManagedPolicy,
    ) -> None:
        super().__init__(scope, construct_id)
        stack = cdk.Stack.of(self)
        role = iam_helpers.new_role(stack, "DeleteStartRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        machine = f"arn:{stack.partition}:states:{stack.region}:{stack.account}:stateMachine:{state_machine_name(cfg)}"
        runs = f"arn:{stack.partition}:states:{stack.region}:{stack.account}:execution:{state_machine_name(cfg)}:*"
        role.add_to_principal_policy(iam.PolicyStatement(actions=["states:StartExecution"], resources=[machine]))
        # A repeat request looks up the run it already started.
        role.add_to_principal_policy(iam.PolicyStatement(actions=["states:DescribeExecution"], resources=[runs]))
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Log writes end in ':*' because Lambda names the log streams. The execution grant covers runs of the one "
            "DeleteProfile machine, whose names are a hash of the user id.",
        )
        self.start_deletion = deletion_function(
            stack, "StartDeletionFn", "start_deletion", role, {"DELETE_STATE_MACHINE_ARN": machine}, cdk.Duration.seconds(30)
        )

        # DELETE /sessions/{id}: flags the caller's own session row under a tenant role, then starts DeleteSession.
        session_role = iam_helpers.new_role(stack, "DeleteSessionStartRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        session_tenant = iam_helpers.new_tenant_role(stack, "DeleteSessionStartTenantRole", session_role, boundary)
        iam_helpers.grant_tenant_table(session_tenant, session_state, ["dynamodb:UpdateItem"])
        iam_helpers.grant_key(session_tenant, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        session_machine = (
            f"arn:{stack.partition}:states:{stack.region}:{stack.account}:stateMachine:{session_state_machine_name(cfg)}"
        )
        session_runs = (
            f"arn:{stack.partition}:states:{stack.region}:{stack.account}:execution:{session_state_machine_name(cfg)}:*"
        )
        session_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:StartExecution"], resources=[session_machine]))
        session_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:DescribeExecution"], resources=[session_runs]))
        acknowledge(
            session_role,
            "AwsSolutions-IAM5",
            "Log writes end in ':*' because Lambda names the log streams. The execution grant covers runs of the one "
            "DeleteSession machine, whose names are a hash of the user id and session id.",
        )
        self.start_session_deletion = deletion_function(
            stack,
            "StartSessionDeletionFn",
            "start_session_deletion",
            session_role,
            {
                "DELETE_SESSION_STATE_MACHINE_ARN": session_machine,
                "SESSION_TABLE": session_state.table_name,
                "TENANT_ROLE_ARN": session_tenant.role_arn,
            },
            cdk.Duration.seconds(30),
        )


class DeletionStack(cdk.Stack):
    """DeleteProfile: stop running work, remove rows, files, vectors and sockets, then record it."""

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
        grading_history: dynamodb.ITable,
        connections: dynamodb.ITable,
        knowledge_base_id: str,
        data_source_id: str,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        role = iam_helpers.new_role(self, "DeletionWorkerRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        reason = (
            "Runs for whichever user asked to delete their data. user_id comes from the execution input that start_deletion "
            "built from the Cognito claims, never from a model. Every query, key and prefix is built from it."
        )
        iam_helpers.grant_service_table(role, session_state, ["dynamodb:Query", "dynamodb:DeleteItem"], reason)
        iam_helpers.grant_service_table(role, grading_history, ["dynamodb:Query", "dynamodb:DeleteItem"], reason)
        iam_helpers.grant_service_table(role, user_profile, ["dynamodb:DeleteItem"], reason)
        iam_helpers.grant_service_table(
            role,
            connections,
            ["dynamodb:Query", "dynamodb:DeleteItem"],
            "Finds one user's open sockets through the user_id-index GSI and removes them.",
            index_names=["user_id-index"],
        )
        iam_helpers.grant_service_list(role, bucket, ["*"], reason)
        iam_helpers.grant_service_objects(role, bucket, ["s3:DeleteObject"], reason)
        iam_helpers.grant_key(role, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        kb_arn = f"arn:{self.partition}:bedrock:{self.region}:{self.account}:knowledge-base/{knowledge_base_id}"
        role.add_to_principal_policy(iam.PolicyStatement(actions=["bedrock:StartIngestionJob"], resources=[kb_arn]))
        machines = [f"arn:{self.partition}:states:{self.region}:{self.account}:stateMachine:{cfg.prefix}-{n}" for n in STOPPED_MACHINES]
        runs = [f"arn:{self.partition}:states:{self.region}:{self.account}:execution:{cfg.prefix}-{n}:*" for n in STOPPED_MACHINES]
        role.add_to_principal_policy(iam.PolicyStatement(actions=["states:ListExecutions"], resources=machines))
        role.add_to_principal_policy(iam.PolicyStatement(actions=["states:DescribeExecution", "states:StopExecution"], resources=runs))
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Log grants end in ':*' because Lambda names the streams. Object deletes and listing cover the whole documents "
            "bucket because the key prefix is the user id, which is only known at run time. Execution grants cover runs of "
            "the three named machines, which the worker stops only when the run's input names the same user.",
        )
        env = {
            "DOCS_BUCKET": bucket.bucket_name,
            "SESSION_TABLE": session_state.table_name,
            "GRADING_TABLE": grading_history.table_name,
            "USER_PROFILE_TABLE": user_profile.table_name,
            "CONNECTIONS_TABLE": connections.table_name,
            "KNOWLEDGE_BASE_ID": knowledge_base_id,
            "DATA_SOURCE_ID": data_source_id,
            "WORKFLOW_ARNS": ",".join(machines),
        }
        self.role = role
        self.fns = {
            name: deletion_function(self, f"{pascal}Fn", name, role, env, LAMBDA_TIMEOUT)
            for name, pascal in (
                ("stop_executions", "StopExecutions"),
                ("delete_rows", "DeleteRows"),
                ("delete_files", "DeleteFiles"),
                ("delete_vectors", "DeleteVectors"),
                ("delete_connections", "DeleteConnections"),
                ("record_completion", "RecordCompletion"),
                ("record_failure", "RecordFailure"),
            )
        }
        self._build_state_machine(cfg, key, boundary)
        self._build_session_machine(cfg, key, boundary)

    def _task(self, state_id: str, name: str, payload: dict, result_path) -> tasks.LambdaInvoke:
        task = tasks.LambdaInvoke(
            self,
            state_id,
            lambda_function=self.fns[name],
            payload=sfn.TaskInput.from_object(payload),
            payload_response_only=True,
            retry_on_service_exceptions=False,
            result_path=result_path,
            task_timeout=sfn.Timeout.duration(STEP_TIMEOUT),
        )
        return task

    def _build_state_machine(self, cfg: Config, key: kms.IKey, boundary) -> None:
        J = sfn.JsonPath
        who = {"user_id": J.string_at("$.user_id")}
        steps = [
            self._task("StopExecutions", "stop_executions", who, "$.stop"),
            self._task("DeleteRows", "delete_rows", who, "$.rows"),
            self._task("DeleteFiles", "delete_files", who, "$.files"),
            self._task("DeleteVectors", "delete_vectors", who, "$.vectors"),
            self._task("DeleteConnections", "delete_connections", who, "$.sockets"),
        ]
        # The failure record carries no input, so no user data reaches it.
        failed = self._task("RecordFailure", "record_failure", {}, J.DISCARD)
        failed.next(sfn.Fail(self, "DeletionFailed", error="DeletionFailed", cause="A deletion step did not finish"))
        done = self._task(
            "RecordCompletion",
            "record_completion",
            {
                "counts": {
                    "stopped": J.number_at("$.stop.stopped"),
                    "sessions": J.number_at("$.rows.sessions"),
                    "grades": J.number_at("$.rows.grades"),
                    "profile": J.number_at("$.rows.profile"),
                    "files": J.number_at("$.files.files"),
                    "chunks": J.number_at("$.vectors.chunks"),
                    "connections": J.number_at("$.sockets.connections"),
                }
            },
            J.DISCARD,
        )
        done.add_retry(**STEP_RETRY)
        done.add_catch(failed, errors=["States.ALL"], result_path=J.DISCARD)
        for step in steps:
            if step.id == "DeleteVectors":
                # A sync may already be running. Wait and try again, for about ten minutes.
                step.add_retry(errors=["ResyncBusy"], max_attempts=8, backoff_rate=1.5, interval=cdk.Duration.seconds(30))
            step.add_retry(**STEP_RETRY)
            step.add_catch(failed, errors=["States.ALL"], result_path=J.DISCARD)
        chain = sfn.Chain.start(steps[0])
        for step in steps[1:]:
            chain = chain.next(step)
        chain = chain.next(done).next(sfn.Succeed(self, "Done"))
        failed.add_catch(sfn.Fail(self, "DeletionFailedUnrecorded", error="DeletionFailed", cause="A deletion step did not finish"), errors=["States.ALL"], result_path=J.DISCARD)

        log_group = logs.LogGroup(self, "StateMachineLogs", retention=logs.RetentionDays.ONE_MONTH, encryption_key=key)
        sm_role = iam_helpers.new_role(self, "DeleteMachineRole", iam.ServicePrincipal("states.amazonaws.com"), boundary)
        self.state_machine = sfn.StateMachine(
            self,
            "DeleteProfile",
            state_machine_name=state_machine_name(cfg),
            definition_body=sfn.DefinitionBody.from_chainable(chain),
            role=sm_role,
            timeout=cdk.Duration.minutes(30),
            tracing_enabled=True,
            # The input holds the user id, so execution data stays out of the logs.
            logs=sfn.LogOptions(destination=log_group, level=sfn.LogLevel.ALL, include_execution_data=False),
        )
        acknowledge(
            sm_role,
            "AwsSolutions-IAM5",
            "Invoke grants cover each function's versions (':*'). Log delivery and X-Ray actions do not support resource-level ARNs.",
        )

    def _build_session_machine(self, cfg: Config, key: kms.IKey, boundary) -> None:
        """DeleteSession: the same step functions as DeleteProfile, scoped to one session.

        Every step gets user_id and session_id. The rows go last, so the session row with its deleting flag
        lasts until everything else is gone and a repeat request still finds the run. No sockets or profile row.
        """
        J = sfn.JsonPath
        who = {"user_id": J.string_at("$.user_id"), "session_id": J.string_at("$.session_id")}
        stop, files, sweep, vectors, rows = steps = [
            self._task("SessionStopExecutions", "stop_executions", who, "$.stop"),
            self._task("SessionDeleteFiles", "delete_files", who, "$.files"),
            # Same step again after the wait, for transcripts a stopped answer run's Transcribe job wrote late.
            self._task("SessionSweepFiles", "delete_files", who, "$.sweep"),
            self._task("SessionDeleteVectors", "delete_vectors", who, "$.vectors"),
            self._task("SessionDeleteRows", "delete_rows", who, "$.rows"),
        ]
        # The failure record carries no input, so no user data reaches it.
        failed = self._task("SessionRecordFailure", "record_failure", {"kind": "session"}, J.DISCARD)
        failed.next(sfn.Fail(self, "SessionDeletionFailed", error="DeletionFailed", cause="A deletion step did not finish"))
        done = self._task(
            "SessionRecordCompletion",
            "record_completion",
            {
                "kind": "session",
                "counts": {
                    "stopped": J.number_at("$.stop.stopped"),
                    "sessions": J.number_at("$.rows.sessions"),
                    "grades": J.number_at("$.rows.grades"),
                    "files": J.number_at("$.files.files"),
                    "late_files": J.number_at("$.sweep.files"),
                    "chunks": J.number_at("$.vectors.chunks"),
                },
            },
            J.DISCARD,
        )
        done.add_retry(**STEP_RETRY)
        done.add_catch(failed, errors=["States.ALL"], result_path=J.DISCARD)
        for step in steps:
            if step.id == "SessionDeleteVectors":
                step.add_retry(errors=["ResyncBusy"], max_attempts=8, backoff_rate=1.5, interval=cdk.Duration.seconds(30))
            step.add_retry(**STEP_RETRY)
            step.add_catch(failed, errors=["States.ALL"], result_path=J.DISCARD)
        # Stopping an answer run does not stop its Transcribe job, which can still write a transcript after
        # SessionDeleteFiles. Wait until that job can no longer write, then clear the session's files again.
        # The row keeps its deleting flag through the wait, so the session stays hidden and a repeat is a 202.
        wait = sfn.Wait(self, "SessionWaitForTranscribe", time=sfn.WaitTime.duration(TRANSCRIBE_WAIT))
        no_late = sfn.Pass(self, "SessionNoLateFiles", result=sfn.Result.from_object({"files": 0}), result_path="$.sweep")
        wait.next(sweep)
        sweep.next(vectors)
        no_late.next(vectors)
        answered = (
            sfn.Choice(self, "SessionAnswerStopped")
            .when(sfn.Condition.boolean_equals("$.stop.answers", True), wait)
            .otherwise(no_late)
        )
        stop.next(files).next(answered)
        vectors.next(rows).next(done).next(sfn.Succeed(self, "SessionDone"))
        chain = sfn.Chain.start(stop)
        failed.add_catch(
            sfn.Fail(self, "SessionDeletionFailedUnrecorded", error="DeletionFailed", cause="A deletion step did not finish"),
            errors=["States.ALL"],
            result_path=J.DISCARD,
        )
        log_group = logs.LogGroup(self, "SessionMachineLogs", retention=logs.RetentionDays.ONE_MONTH, encryption_key=key)
        sm_role = iam_helpers.new_role(self, "DeleteSessionMachineRole", iam.ServicePrincipal("states.amazonaws.com"), boundary)
        self.session_state_machine = sfn.StateMachine(
            self,
            "DeleteSession",
            state_machine_name=session_state_machine_name(cfg),
            definition_body=sfn.DefinitionBody.from_chainable(chain),
            role=sm_role,
            # Room for the Transcribe wait plus the sync retries.
            timeout=cdk.Duration.minutes(45),
            tracing_enabled=True,
            # The input holds the user and session ids, so execution data stays out of the logs.
            logs=sfn.LogOptions(destination=log_group, level=sfn.LogLevel.ALL, include_execution_data=False),
        )
        acknowledge(
            sm_role,
            "AwsSolutions-IAM5",
            "Invoke grants cover each function's versions (':*'). Log delivery and X-Ray actions do not support resource-level ARNs.",
        )
