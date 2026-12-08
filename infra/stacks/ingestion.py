"""Resume and JD ingestion (spec 02).

`IngestionApi` holds the two upload handlers and lives in ApiStack, so the
REST methods can point at them. `IngestionStack` holds the indexer, the
cleanup function, the upload event rule and its queue.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import aws_cdk as cdk
import jsii
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct

import iam_helpers
from config import Config
from nag import acknowledge
from .data import SESSION_HISTORY_INDEX

SERVICE_DIR = Path(__file__).resolve().parents[2] / "services" / "ingestion"
RUNTIME = lambda_.Runtime.PYTHON_3_12
CHUNK_PREFIX = "chunks/"
# The upload rule sends every new object except chunk files to the queue. A
# wildcard pattern like `*/resume/v*/*` was rejected as too complex on deploy,
# so the exact layout check lives in `parse_upload_key`. Leaving out `chunks/`
# here means the indexer's own writes can never come back to it.
UPLOAD_KEY_FILTER = [{"anything-but": {"prefix": CHUNK_PREFIX}}]
INDEXER_TIMEOUT = cdk.Duration.minutes(5)
MAX_RECEIVES = 5  # matches MAX_RECEIVES in services/ingestion/handlers.py


@jsii.implements(cdk.ILocalBundling)
class _LocalPip:
    """Bundle without Docker: pip-install requirements next to a copy of the package."""

    def try_bundle(self, output_dir: str, *args, **kwargs) -> bool:
        out = Path(output_dir)
        subprocess.run(
            [
                sys.executable, "-m", "pip", "install", "--quiet", "--no-deps",
                "--only-binary=:all:", "-r", str(SERVICE_DIR / "requirements.txt"), "-t", str(out),
            ],
            check=True,
        )
        shutil.copytree(
            SERVICE_DIR,
            out / "ingestion",
            ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "requirements.txt", "README.md"),
            dirs_exist_ok=True,
        )
        return True


def ingestion_code() -> lambda_.Code:
    """One asset for every ingestion function. Handlers are `ingestion.handlers.<name>`.

    Tests skip bundling (`aws:cdk:bundling-stacks: []`), so they hash the source only.
    """
    return lambda_.Code.from_asset(
        str(SERVICE_DIR),
        exclude=["tests", "__pycache__", "*.pyc", "README.md"],
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=_LocalPip(), command=["false"]),
    )


def _function(scope, fn_id: str, handler: str, role: iam.Role, env: dict, timeout, memory=512) -> lambda_.Function:
    log_group = logs.LogGroup(scope, f"{fn_id}Logs", retention=logs.RetentionDays.ONE_MONTH)
    log_group.grant_write(role)
    fn = lambda_.Function(
        scope,
        fn_id,
        runtime=RUNTIME,
        architecture=lambda_.Architecture.ARM_64,
        code=ingestion_code(),
        handler=f"ingestion.handlers.{handler}",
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


class IngestionApi(Construct):
    """POST /profile/resume and POST /sessions handlers.

    Each request assumes `tenant_role` with a `user_id` session tag, so S3 and
    DynamoDB access is limited by IAM to the caller's own keys and items.
    """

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
        boundary: iam.IManagedPolicy,
    ) -> None:
        super().__init__(scope, construct_id)
        principal = iam.ServicePrincipal("lambda.amazonaws.com")
        stack = cdk.Stack.of(self)
        self.handler_role = iam_helpers.new_role(stack, "UploadHandlerRole", principal, boundary)
        self.tenant_role = iam_helpers.new_tenant_role(stack, "UploadTenantRole", self.handler_role, boundary)

        iam_helpers.grant_tenant_table(self.tenant_role, user_profile, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_tenant_table(self.tenant_role, session_state, ["dynamodb:PutItem", "dynamodb:GetItem"])
        iam_helpers.grant_tenant_objects(self.tenant_role, bucket, ["s3:PutObject"], "resume/*")
        iam_helpers.grant_tenant_objects(self.tenant_role, bucket, ["s3:PutObject"], "jd/*")
        iam_helpers.grant_key(self.tenant_role, key, ["kms:GenerateDataKey", "kms:Decrypt"])
        acknowledge(
            self.tenant_role,
            "AwsSolutions-IAM5",
            "Object grants end in '*' under ${aws:PrincipalTag/user_id}/resume/ and /jd/, so each session reaches only its own user's files.",
        )

        env = {
            "DOCS_BUCKET": bucket.bucket_name,
            "USER_PROFILE_TABLE": user_profile.table_name,
            "SESSION_TABLE": session_state.table_name,
            "TENANT_ROLE_ARN": self.tenant_role.role_arn,
        }
        timeout = cdk.Duration.seconds(30)
        self.resume_upload = _function(stack, "ResumeUploadFn", "resume_upload", self.handler_role, env, timeout)
        self.create_session = _function(stack, "CreateSessionFn", "create_session", self.handler_role, env, timeout)
        acknowledge(
            self.handler_role,
            "AwsSolutions-IAM5",
            "Only log writes, which end in ':*' because Lambda names the log streams.",
        )
        # GET /sessions: reads the history index for the caller's own user_id and nothing else.
        self.list_role = iam_helpers.new_role(stack, "ListSessionsRole", principal, boundary)
        list_tenant = iam_helpers.new_tenant_role(stack, "ListSessionsTenantRole", self.list_role, boundary)
        iam_helpers.grant_tenant_table(
            list_tenant, session_state, ["dynamodb:Query"], index_names=[SESSION_HISTORY_INDEX]
        )
        iam_helpers.grant_key(list_tenant, key, ["kms:Decrypt"])
        self.list_sessions = _function(
            stack,
            "ListSessionsFn",
            "list_sessions",
            self.list_role,
            {"SESSION_TABLE": session_state.table_name, "TENANT_ROLE_ARN": list_tenant.role_arn},
            timeout,
        )
        acknowledge(
            self.list_role,
            "AwsSolutions-IAM5",
            "Only log writes, which end in ':*' because Lambda names the log streams.",
        )
        # POST /sessions/{id}/index-refresh: reads the caller's profile and moves one of their sessions to the newest index.
        self.refresh_role = iam_helpers.new_role(stack, "IndexRefreshRole", principal, boundary)
        refresh_tenant = iam_helpers.new_tenant_role(stack, "IndexRefreshTenantRole", self.refresh_role, boundary)
        iam_helpers.grant_tenant_table(refresh_tenant, user_profile, ["dynamodb:GetItem"])
        iam_helpers.grant_tenant_table(refresh_tenant, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_key(refresh_tenant, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        self.index_refresh = _function(
            stack,
            "IndexRefreshFn",
            "index_refresh",
            self.refresh_role,
            {
                "USER_PROFILE_TABLE": user_profile.table_name,
                "SESSION_TABLE": session_state.table_name,
                "TENANT_ROLE_ARN": refresh_tenant.role_arn,
            },
            timeout,
        )
        acknowledge(
            self.refresh_role,
            "AwsSolutions-IAM5",
            "Only log writes, which end in ':*' because Lambda names the log streams.",
        )


class IngestionStack(cdk.Stack):
    """Indexer and cleanup functions, fed by S3 upload events through a queue."""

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
        knowledge_base_id: str,
        data_source_id: str,
        state_machine_arn: str,
        provision_on_index: bool = False,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        principal = iam.ServicePrincipal("lambda.amazonaws.com")
        kb_arn = f"arn:{self.partition}:bedrock:{self.region}:{self.account}:knowledge-base/{knowledge_base_id}"
        start_job = iam.PolicyStatement(actions=["bedrock:StartIngestionJob"], resources=[kb_arn])

        # Cleanup: delete old resume versions, then re-sync the data source.
        cleanup_role = iam_helpers.new_role(self, "CleanupRole", principal, boundary)
        reason = "Runs for whichever user's resume just indexed; the user id comes from the indexer, not a caller."
        iam_helpers.grant_service_list(cleanup_role, bucket, ["*/resume/*", f"{CHUNK_PREFIX}*/resume-v*"], reason)
        iam_helpers.grant_service_objects(cleanup_role, bucket, ["s3:DeleteObject"], reason, "*/resume/*")
        iam_helpers.grant_service_objects(cleanup_role, bucket, ["s3:DeleteObject"], reason, f"{CHUNK_PREFIX}*")
        cleanup_role.add_to_principal_policy(start_job)
        common_env = {
            "DOCS_BUCKET": bucket.bucket_name,
            "KNOWLEDGE_BASE_ID": knowledge_base_id,
            "DATA_SOURCE_ID": data_source_id,
        }
        self.cleanup = _function(
            self, "CleanupFn", "cleanup", cleanup_role, common_env, cdk.Duration.minutes(2), memory=256
        )

        # Indexer: extract, split, write chunks, run the ingestion job, record the outcome.
        indexer_role = iam_helpers.new_role(self, "IndexerRole", principal, boundary)
        reason = "Handles upload events for every user; the user id is read from the object key."
        iam_helpers.grant_service_objects(indexer_role, bucket, ["s3:GetObject"], reason, "*/resume/*")
        iam_helpers.grant_service_objects(indexer_role, bucket, ["s3:GetObject"], reason, "*/jd/*")
        iam_helpers.grant_service_objects(indexer_role, bucket, ["s3:PutObject"], reason, f"{CHUNK_PREFIX}*")
        iam_helpers.grant_key(indexer_role, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        iam_helpers.grant_service_table(indexer_role, user_profile, ["dynamodb:UpdateItem"], reason)
        iam_helpers.grant_service_table(
            indexer_role, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"], reason
        )
        iam_helpers.grant_service_table(
            indexer_role,
            session_state,
            ["dynamodb:Query"],
            "Flags a user's older sessions with pending_index_version when nobody was online for reindex_ready. "
            "The query key is the user id from the uploaded object's key.",
            index_names=[SESSION_HISTORY_INDEX],
        )
        iam_helpers.grant_service_table(
            indexer_role,
            connections,
            ["dynamodb:Query", "dynamodb:DeleteItem"],
            "Finds a user's open sockets by the user_id-index GSI to push notifications.",
            index_names=["user_id-index"],
        )
        indexer_role.add_to_principal_policy(start_job)
        indexer_role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["bedrock:GetIngestionJob"],
                resources=[f"{kb_arn}"],
            )
        )
        indexer_role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["execute-api:ManageConnections"],
                resources=[
                    f"arn:{self.partition}:execute-api:{self.region}:{self.account}:{ws_api_id}/{ws_stage}/POST/@connections/*"
                ],
            )
        )
        # Off by default: with no specialists deployed, starting the machine would only produce failed tabs.
        # Leaving the grant and the ARN out also keeps this stack from depending on the provisioning stack.
        if provision_on_index:
            indexer_role.add_to_principal_policy(
                iam.PolicyStatement(actions=["states:StartExecution"], resources=[state_machine_arn])
            )
        provision_env = {"PROVISION_STATE_MACHINE_ARN": state_machine_arn} if provision_on_index else {}
        self.cleanup.grant_invoke(indexer_role)

        dlq = sqs.Queue(
            self,
            "UploadEventsDlq",
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
            retention_period=cdk.Duration.days(14),
        )
        self.queue = sqs.Queue(
            self,
            "UploadEvents",
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
            # AWS guidance for Lambda consumers: at least six times the function timeout.
            visibility_timeout=cdk.Duration.seconds(INDEXER_TIMEOUT.to_seconds() * 6),
            dead_letter_queue=sqs.DeadLetterQueue(queue=dlq, max_receive_count=MAX_RECEIVES),
        )
        acknowledge(
            dlq,
            "AwsSolutions-SQS3",
            "This queue is the dead-letter queue for UploadEvents.",
        )

        self.indexer = _function(
            self,
            "IndexerFn",
            "index_document",
            indexer_role,
            {
                **common_env,
                "USER_PROFILE_TABLE": user_profile.table_name,
                "SESSION_TABLE": session_state.table_name,
                "CONNECTIONS_TABLE": connections.table_name,
                "WS_ENDPOINT": f"https://{ws_api_id}.execute-api.{self.region}.{self.url_suffix}/{ws_stage}",
                "CLEANUP_FUNCTION": self.cleanup.function_name,
                **provision_env,
            },
            INDEXER_TIMEOUT,
            memory=1024,
        )
        self.indexer.add_event_source(sources.SqsEventSource(self.queue, batch_size=1))

        # S3 "Object Created" for anything but chunk files. The indexer ignores keys that are not a resume or JD upload.
        self.rule = events.Rule(
            self,
            "UploadCreated",
            event_pattern=events.EventPattern(
                source=["aws.s3"],
                detail_type=["Object Created"],
                detail={
                    "bucket": {"name": [bucket.bucket_name]},
                    "object": {"key": UPLOAD_KEY_FILTER},
                },
            ),
            targets=[targets.SqsQueue(self.queue)],
        )

        for role in (indexer_role, cleanup_role):
            acknowledge(
                role,
                "AwsSolutions-IAM5",
                "System role: object grants use '*' for the user id segment because it serves every user. "
                "Isolation is in code: every key is built from the user id in the event. "
                "Log grants end in ':*' because Lambda names the streams. The cleanup invoke grant covers the function's versions (':*'). "
                "@connections/* is the WebSocket callback path for any connection id.",
            )
