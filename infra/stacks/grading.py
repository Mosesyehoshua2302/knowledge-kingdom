"""Grading (spec 08): POST /sessions/{id}/grade and the GradeSession state machine.

`GradingApi` holds the start_grade Lambda and lives in ApiStack, so the REST method can
point at it. ApiStack is built before GradingStack, so the Lambda gets the state machine
ARN from its fixed name instead of an import, which would make a stack cycle.
`GradingStack` holds GradeSession and its WriteGrade and FailGrade steps.
"""
import hashlib
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

import iam_helpers
from bundling import LocalBundler
from config import Config
from nag import acknowledge

from .provisioning import AGENT_TASK_TIMEOUT, QUICK_TASK_TIMEOUT, RETRY_ERRORS

REPO = Path(__file__).resolve().parents[2]
GRADING_DIR = REPO / "services" / "grading"
PROVISIONING_DIR = REPO / "services" / "provisioning"
SHARED_DIR = REPO / "agents" / "shared"
RUNTIME = lambda_.Runtime.PYTHON_3_12


def state_machine_name(cfg: Config) -> str:
    return f"{cfg.prefix}-GradeSession"


def _source_hash() -> str:
    digest = hashlib.sha256()
    for root in (GRADING_DIR, PROVISIONING_DIR, SHARED_DIR):
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.relative_to(root).parts:
                digest.update(str(path.relative_to(root.parent)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def grading_code() -> lambda_.Code:
    """One asset for every grading function. Handlers are `grading.handlers.<name>`.
    It carries services/provisioning too, for the WebSocket notify and request helpers.
    """
    bundler = LocalBundler(
        GRADING_DIR / "requirements.txt",
        trees={"grading": GRADING_DIR, "provisioning": PROVISIONING_DIR, "agents/shared": SHARED_DIR},
        files={"agents/__init__.py": ""},
    )
    return lambda_.Code.from_asset(
        str(GRADING_DIR),
        asset_hash_type=cdk.AssetHashType.CUSTOM,
        asset_hash=_source_hash(),
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=bundler, command=["false"]),
    )


def grading_function(scope, fn_id: str, handler: str, role: iam.Role, env: dict, timeout: cdk.Duration):
    log_group = logs.LogGroup(scope, f"{fn_id}Logs", retention=logs.RetentionDays.ONE_MONTH)
    log_group.grant_write(role)
    fn = lambda_.Function(
        scope,
        fn_id,
        runtime=RUNTIME,
        architecture=lambda_.Architecture.ARM_64,
        code=grading_code(),
        handler=f"grading.handlers.{handler}",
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


class GradingApi(Construct):
    """start_grade and list_grades, each with its own handler role and tenant role.

    The tenant role is assumed per request with the caller's Cognito `sub` as the
    `user_id` tag, so the session check can only read that user's own row.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        session_state: dynamodb.ITable,
        grading_history: dynamodb.ITable,
        boundary: iam.IManagedPolicy,
    ) -> None:
        super().__init__(scope, construct_id)
        stack = cdk.Stack.of(self)
        role = iam_helpers.new_role(stack, "GradeStartRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        tenant = iam_helpers.new_tenant_role(stack, "GradeStartTenantRole", role, boundary)
        iam_helpers.grant_tenant_table(tenant, session_state, ["dynamodb:GetItem"])
        iam_helpers.grant_key(tenant, key, ["kms:Decrypt"])
        arn = f"arn:{stack.partition}:states:{stack.region}:{stack.account}:stateMachine:{state_machine_name(cfg)}"
        role.add_to_principal_policy(iam.PolicyStatement(actions=["states:StartExecution"], resources=[arn]))
        acknowledge(role, "AwsSolutions-IAM5", "Only log writes, which end in ':*' because Lambda names the log streams.")
        self.start_grade = grading_function(
            stack,
            "StartGradeFn",
            "start_grade",
            role,
            {
                "SESSION_TABLE": session_state.table_name,
                "TENANT_ROLE_ARN": tenant.role_arn,
                "GRADE_STATE_MACHINE_ARN": arn,
            },
            cdk.Duration.seconds(30),
        )

        # GET /sessions/{id}/grades: one session's stored grades and the trend, read under the caller's tenant role.
        list_role = iam_helpers.new_role(stack, "ListGradesRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        list_tenant = iam_helpers.new_tenant_role(stack, "ListGradesTenantRole", list_role, boundary)
        iam_helpers.grant_tenant_table(list_tenant, session_state, ["dynamodb:GetItem"])
        iam_helpers.grant_tenant_table(list_tenant, grading_history, ["dynamodb:Query"])
        iam_helpers.grant_key(list_tenant, key, ["kms:Decrypt"])
        acknowledge(list_role, "AwsSolutions-IAM5", "Only log writes, which end in ':*' because Lambda names the log streams.")
        self.list_grades = grading_function(
            stack,
            "ListGradesFn",
            "list_grades",
            list_role,
            {
                "SESSION_TABLE": session_state.table_name,
                "GRADING_TABLE": grading_history.table_name,
                "TENANT_ROLE_ARN": list_tenant.role_arn,
            },
            cdk.Duration.seconds(30),
        )


class GradingStack(cdk.Stack):
    """GradeSession: run the Grading Agent, store the grade once, tell the user."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        grading_history: dynamodb.ITable,
        connections: dynamodb.ITable,
        ws_api_id: str,
        ws_stage: str,
        invoke_agent: lambda_.IFunction,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        role = iam_helpers.new_role(self, "GradeRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        iam_helpers.grant_service_table(
            role,
            grading_history,
            ["dynamodb:PutItem", "dynamodb:Query"],
            "Writes the grade for whichever user started grading and reads that user's trend. user_id, session_id and "
            "graded_at come from the execution input, never from a model.",
        )
        iam_helpers.grant_service_table(
            role,
            connections,
            ["dynamodb:Query", "dynamodb:DeleteItem"],
            "Finds one user's open sockets through the user_id-index GSI and removes dead ones.",
            index_names=["user_id-index"],
        )
        iam_helpers.grant_key(role, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["execute-api:ManageConnections"],
                resources=[f"arn:{self.partition}:execute-api:{self.region}:{self.account}:{ws_api_id}/{ws_stage}/POST/@connections/*"],
            )
        )
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Log grants end in ':*' because Lambda names the streams. '@connections/*' is the WebSocket callback path for any "
            "connection id.",
        )
        env = {
            "GRADING_TABLE": grading_history.table_name,
            "CONNECTIONS_TABLE": connections.table_name,
            "WS_ENDPOINT": f"https://{ws_api_id}.execute-api.{self.region}.{self.url_suffix}/{ws_stage}",
        }
        self.role = role
        self.write_grade = grading_function(self, "WriteGradeFn", "write_grade", role, env, cdk.Duration.seconds(30))
        self.fail_grade = grading_function(self, "FailGradeFn", "fail_grade", role, env, cdk.Duration.seconds(30))
        self._build_state_machine(cfg, key, invoke_agent, boundary)

    def _invoke(self, state_id: str, fn: lambda_.IFunction, payload: dict, result_path, timeout=QUICK_TASK_TIMEOUT):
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

    def _build_state_machine(self, cfg: Config, key: kms.IKey, invoke_agent, boundary) -> None:
        J = sfn.JsonPath
        ids = {
            "user_id": J.string_at("$.user_id"),
            "session_id": J.string_at("$.session_id"),
            "graded_at": J.string_at("$.graded_at"),
        }
        grade = self._invoke(
            "GradeAgent",
            invoke_agent,
            {"agent": "grading", "payload": {"user_id": J.string_at("$.user_id"), "session_id": J.string_at("$.session_id")}},
            "$.result",
            AGENT_TASK_TIMEOUT,
        )
        write = self._invoke("WriteGrade", self.write_grade, {**ids, "result": J.object_at("$.result")}, J.DISCARD)
        fail = self._invoke("FailGrade", self.fail_grade, ids, J.DISCARD)
        failed = sfn.Succeed(self, "FailedAndNotified")
        # Even if the failure notice cannot be sent, the run ends: nothing was stored.
        fail.add_catch(failed, errors=["States.ALL"], result_path=J.DISCARD)
        fail.next(failed)
        for task in (grade, write):
            task.add_catch(fail, errors=["States.ALL"], result_path="$.error")
        grade.next(write)
        write.next(sfn.Succeed(self, "Done"))

        log_group = logs.LogGroup(self, "StateMachineLogs", retention=logs.RetentionDays.ONE_MONTH, encryption_key=key)
        sm_role = iam_helpers.new_role(self, "GradeMachineRole", iam.ServicePrincipal("states.amazonaws.com"), boundary)
        self.state_machine = sfn.StateMachine(
            self,
            "GradeSession",
            state_machine_name=state_machine_name(cfg),
            definition_body=sfn.DefinitionBody.from_chainable(grade),
            role=sm_role,
            timeout=cdk.Duration.minutes(15),
            tracing_enabled=True,
            # Grades carry feedback written about the user's answers, so execution data stays out of the logs.
            logs=sfn.LogOptions(destination=log_group, level=sfn.LogLevel.ALL, include_execution_data=False),
        )
        acknowledge(
            sm_role,
            "AwsSolutions-IAM5",
            "Invoke grants cover each function's versions (':*'). Log delivery and X-Ray actions do not support resource-level ARNs.",
        )
