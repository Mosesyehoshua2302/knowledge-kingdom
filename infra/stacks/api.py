import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from constructs import Construct

import iam_helpers
from config import Config
from nag import acknowledge

from .deletion import DeletionApi
from .grading import GradingApi
from .ingestion import IngestionApi
from .provisioning import provisioning_function
from .voice import VoiceApi

S = dynamodb.AttributeType.STRING
# REST stage name. The web app's CloudFront distribution routes /v1/* here.
STAGE = "v1"

# (method, path) from tech.md 2.4. Routes without an integration return 501
# until their spec adds one.
ROUTES = [
    ("POST", "profile/resume"),
    ("DELETE", "profile"),
    ("POST", "sessions"),
    ("GET", "sessions"),
    ("PATCH", "sessions/{id}"),
    ("GET", "sessions/{id}/focus"),
    ("DELETE", "sessions/{id}"),
    ("GET", "sessions/{id}/tabs/{tab}/cards"),
    ("POST", "sessions/{id}/cards/{card_id}/answer"),
    ("POST", "sessions/{id}/cards/{card_id}/hint"),
    ("POST", "sessions/{id}/tabs/{tab}/retry"),
    ("POST", "sessions/{id}/tabs/{tab}/submit"),
    ("POST", "sessions/{id}/index-refresh"),
    ("POST", "sessions/{id}/grade"),
    ("GET", "sessions/{id}/grades"),
]


def _stub() -> apigw.MockIntegration:
    return apigw.MockIntegration(
        request_templates={"application/json": '{"statusCode": 501}'},
        integration_responses=[
            apigw.IntegrationResponse(
                status_code="501",
                response_templates={"application/json": '{"message": "not implemented"}'},
            )
        ],
    )


class ApiStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        user_pool: cognito.IUserPool,
        user_pool_client: cognito.IUserPoolClient,
        bucket: s3.IBucket,
        user_profile: dynamodb.ITable,
        session_state: dynamodb.ITable,
        grading_history: dynamodb.ITable,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.ingestion = IngestionApi(
            self,
            "Ingestion",
            cfg=cfg,
            key=key,
            bucket=bucket,
            user_profile=user_profile,
            session_state=session_state,
            boundary=boundary,
        )
        self.voice = VoiceApi(
            self, "Voice", key=key, bucket=bucket, user_profile=user_profile, session_state=session_state, boundary=boundary
        )
        # POST /sessions/{id}/grade starts GradeSession; GET /sessions/{id}/grades lists the stored grades.
        # POST /sessions/{id}/grade: starts GradeSession for the caller's own session.
        self.grading = GradingApi(
            self, "Grading", cfg=cfg, key=key, session_state=session_state, grading_history=grading_history, boundary=boundary
        )
        # DELETE /profile: starts DeleteProfile for the caller. The user id comes from the Cognito claims only.
        # DELETE /sessions/{id}: flags one session and starts DeleteSession for it.
        self.deletion = DeletionApi(self, "Deletion", cfg=cfg, key=key, session_state=session_state, boundary=boundary)
        # PATCH /sessions/{id}: change the mode and/or the title. Assumes a tenant role per request, like the upload handlers.
        patch_role = iam_helpers.new_role(self, "SessionPatchRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        patch_tenant = iam_helpers.new_tenant_role(self, "SessionPatchTenantRole", patch_role, boundary)
        iam_helpers.grant_tenant_table(patch_tenant, session_state, ["dynamodb:GetItem", "dynamodb:UpdateItem"])
        iam_helpers.grant_key(patch_tenant, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        provision_arn = f"arn:{self.partition}:states:{self.region}:{self.account}:stateMachine:{cfg.prefix}-ProvisionSession"
        self.patch_session = provisioning_function(
            self,
            "PatchSessionFn",
            "patch_session",
            patch_role,
            {
                "SESSION_TABLE": session_state.table_name,
                "TENANT_ROLE_ARN": patch_tenant.role_arn,
                "PROVISION_STATE_MACHINE_ARN": provision_arn,
            },
            cdk.Duration.seconds(30),
            256,
        )
        # A focus pick releases the waiting ProvisionSession build with SendTaskSuccess. Per the AWS Service
        # Authorization Reference (Step Functions) the action has no resource type, so the grant has to be "*".
        # The token is a secret kept on the user's own row, and the handler only uses the one it read from that row.
        patch_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:SendTaskSuccess"], resources=["*"]))
        # A changed pick on a built tab starts a one-tab ProvisionSession run (rebuild).
        patch_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:StartExecution"], resources=[provision_arn]))
        acknowledge(
            patch_role,
            "AwsSolutions-IAM5",
            "Log writes end in ':*' because Lambda names the log streams. states:SendTaskSuccess does not support resource-level "
            "permissions (AWS Service Authorization Reference, Step Functions), so it is granted on '*'. The handler only sends "
            "the task token stored on the caller's own session row.",
        )
        # GET /sessions/{id}/focus: reads one session row of the caller. Read-only.
        focus_role = iam_helpers.new_role(self, "FocusReadRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        focus_tenant = iam_helpers.new_tenant_role(self, "FocusReadTenantRole", focus_role, boundary)
        iam_helpers.grant_tenant_table(focus_tenant, session_state, ["dynamodb:GetItem"])
        iam_helpers.grant_key(focus_tenant, key, ["kms:Decrypt"])
        self.get_focus = provisioning_function(
            self,
            "GetFocusFn",
            "get_focus",
            focus_role,
            {"SESSION_TABLE": session_state.table_name, "TENANT_ROLE_ARN": focus_tenant.role_arn},
            cdk.Duration.seconds(30),
            256,
        )
        acknowledge(focus_role, "AwsSolutions-IAM5", "Only log writes, which end in ':*' because Lambda names the log streams.")
        # POST /sessions/{id}/tabs/{tab}/retry: starts ProvisionSession for one failed tab. The ARN comes from the
        # fixed state machine name in ProvisioningStack, because ApiStack is built first and an import would be a cycle.
        retry_role = iam_helpers.new_role(self, "RetryTabRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        retry_tenant = iam_helpers.new_tenant_role(self, "RetryTabTenantRole", retry_role, boundary)
        iam_helpers.grant_tenant_table(retry_tenant, session_state, ["dynamodb:GetItem"])
        iam_helpers.grant_key(retry_tenant, key, ["kms:Decrypt"])
        retry_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:StartExecution"], resources=[provision_arn]))
        # Stalled-tab check: is the session's own first run still going? Reads that machine's executions only.
        executions_arn = f"arn:{self.partition}:states:{self.region}:{self.account}:execution:{cfg.prefix}-ProvisionSession:*"
        retry_role.add_to_principal_policy(iam.PolicyStatement(actions=["states:DescribeExecution"], resources=[executions_arn]))
        self.retry_tab = provisioning_function(
            self,
            "RetryTabFn",
            "retry_tab_route",
            retry_role,
            {
                "SESSION_TABLE": session_state.table_name,
                "TENANT_ROLE_ARN": retry_tenant.role_arn,
                "PROVISION_STATE_MACHINE_ARN": provision_arn,
            },
            cdk.Duration.seconds(30),
            256,
        )
        acknowledge(
            retry_role,
            "AwsSolutions-IAM5",
            "Log writes end in ':*' because Lambda names the log streams. DescribeExecution covers the executions of one "
            "state machine, whose names are session ids.",
        )
        integrations = {
            ("POST", "profile/resume"): apigw.LambdaIntegration(self.ingestion.resume_upload),
            ("DELETE", "profile"): apigw.LambdaIntegration(self.deletion.start_deletion),
            ("POST", "sessions"): apigw.LambdaIntegration(self.ingestion.create_session),
            ("GET", "sessions"): apigw.LambdaIntegration(self.ingestion.list_sessions),
            ("PATCH", "sessions/{id}"): apigw.LambdaIntegration(self.patch_session),
            ("GET", "sessions/{id}/focus"): apigw.LambdaIntegration(self.get_focus),
            ("DELETE", "sessions/{id}"): apigw.LambdaIntegration(self.deletion.start_session_deletion),
            ("GET", "sessions/{id}/tabs/{tab}/cards"): apigw.LambdaIntegration(self.voice.list_cards),
            ("POST", "sessions/{id}/cards/{card_id}/answer"): apigw.LambdaIntegration(self.voice.submit_answer),
            ("POST", "sessions/{id}/cards/{card_id}/hint"): apigw.LambdaIntegration(self.voice.request_hint),
            ("POST", "sessions/{id}/tabs/{tab}/retry"): apigw.LambdaIntegration(self.retry_tab),
            ("POST", "sessions/{id}/tabs/{tab}/submit"): apigw.LambdaIntegration(self.voice.submit_tab),
            ("POST", "sessions/{id}/index-refresh"): apigw.LambdaIntegration(self.ingestion.index_refresh),
            ("POST", "sessions/{id}/grade"): apigw.LambdaIntegration(self.grading.start_grade),
            ("GET", "sessions/{id}/grades"): apigw.LambdaIntegration(self.grading.list_grades),
        }

        # WebSocket connections, one row per open socket.
        self.connections = dynamodb.Table(
            self,
            "Connections",
            table_name=f"{cfg.prefix}-Connections",
            partition_key=dynamodb.Attribute(name="connection_id", type=S),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.CUSTOMER_MANAGED,
            encryption_key=key,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            time_to_live_attribute="ttl",
            deletion_protection=True,
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        # Find a user's open sockets to push a notification.
        self.connections.add_global_secondary_index(
            index_name="user_id-index",
            partition_key=dynamodb.Attribute(name="user_id", type=S),
            projection_type=dynamodb.ProjectionType.KEYS_ONLY,
        )

        # REST API
        access_logs = logs.LogGroup(self, "RestAccessLogs", retention=logs.RetentionDays.ONE_MONTH)
        self.rest_api = apigw.RestApi(
            self,
            "RestApi",
            rest_api_name=f"{cfg.prefix}-api",
            cloud_watch_role=True,
            endpoint_types=[apigw.EndpointType.REGIONAL],
            deploy_options=apigw.StageOptions(
                stage_name=STAGE,
                logging_level=apigw.MethodLoggingLevel.INFO,
                access_log_destination=apigw.LogGroupLogDestination(access_logs),
                access_log_format=apigw.AccessLogFormat.json_with_standard_fields(
                    caller=False,
                    http_method=True,
                    ip=True,
                    protocol=True,
                    request_time=True,
                    resource_path=True,
                    response_length=True,
                    status=True,
                    user=False,
                ),
                throttling_rate_limit=50,
                throttling_burst_limit=100,
            ),
        )
        self.authorizer = apigw.CognitoUserPoolsAuthorizer(
            self,
            "Authorizer",
            cognito_user_pools=[user_pool],
            identity_source="method.request.header.Authorization",
        )
        validator = self.rest_api.add_request_validator(
            "Validator", validate_request_body=True, validate_request_parameters=True
        )
        for method, path in ROUTES:
            resource = self.rest_api.root
            for part in path.split("/"):
                resource = resource.get_resource(part) or resource.add_resource(part)
            integration = integrations.get((method, path))
            resource.add_method(
                method,
                integration or _stub(),
                authorizer=self.authorizer,
                authorization_type=apigw.AuthorizationType.COGNITO,
                request_validator=validator,
                method_responses=None if integration else [apigw.MethodResponse(status_code="501")],
            )

        # WebSocket API for /notifications. $connect runs a Lambda authorizer that checks the
        # Cognito token in the `token` query parameter and passes user_id on to the connect handler.
        self.ws_api = apigwv2.CfnApi(
            self,
            "WebSocketApi",
            name=f"{cfg.prefix}-notifications",
            protocol_type="WEBSOCKET",
            route_selection_expression="$request.body.action",
        )
        ws_role = iam_helpers.new_role(self, "WsHandlerRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary)
        iam_helpers.grant_service_table(
            ws_role,
            self.connections,
            ["dynamodb:PutItem", "dynamodb:DeleteItem"],
            "Connection rows are keyed by connection id. user_id comes from the verified token in the authorizer context.",
        )
        iam_helpers.grant_key(ws_role, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        ws_env = {"CONNECTIONS_TABLE": self.connections.table_name}
        auth_env = {
            "COGNITO_REGION": self.region,
            "COGNITO_USER_POOL_ID": user_pool.user_pool_id,
            "COGNITO_APP_CLIENT_ID": user_pool_client.user_pool_client_id,
        }
        ws_timeout = cdk.Duration.seconds(10)
        self.ws_authorize = provisioning_function(self, "WsAuthorizeFn", "ws_authorize", ws_role, auth_env, ws_timeout, 256)
        self.ws_connect = provisioning_function(self, "WsConnectFn", "ws_connect", ws_role, ws_env, ws_timeout, 256)
        self.ws_disconnect = provisioning_function(self, "WsDisconnectFn", "ws_disconnect", ws_role, ws_env, ws_timeout, 256)
        acknowledge(ws_role, "AwsSolutions-IAM5", "Only log writes, which end in ':*' because Lambda names the log streams.")

        def lambda_uri(fn: lambda_.IFunction) -> str:
            return f"arn:{self.partition}:apigateway:{self.region}:lambda:path/2015-03-31/functions/{fn.function_arn}/invocations"

        def allow_gateway(fn_id: str, fn: lambda_.IFunction, source: str) -> lambda_.CfnPermission:
            return lambda_.CfnPermission(
                self,
                fn_id,
                action="lambda:InvokeFunction",
                function_name=fn.function_name,
                principal="apigateway.amazonaws.com",
                source_arn=f"arn:{self.partition}:execute-api:{self.region}:{self.account}:{self.ws_api.ref}/{source}",
            )

        ws_authorizer = apigwv2.CfnAuthorizer(
            self,
            "WsAuthorizer",
            api_id=self.ws_api.ref,
            authorizer_type="REQUEST",
            name="cognito-token",
            authorizer_uri=lambda_uri(self.ws_authorize),
            identity_source=["route.request.querystring.token"],
        )
        allow_gateway("WsAuthorizePermission", self.ws_authorize, f"authorizers/{ws_authorizer.ref}")
        routes = []
        for route_key, fn, perm_id, source in (
            ("$connect", self.ws_connect, "WsConnectPermission", "*/$connect"),
            ("$disconnect", self.ws_disconnect, "WsDisconnectPermission", "*/$disconnect"),
        ):
            name = "Connect" if route_key == "$connect" else "Disconnect"
            integration = apigwv2.CfnIntegration(
                self,
                f"Ws{name}Integration",
                api_id=self.ws_api.ref,
                integration_type="AWS_PROXY",
                integration_uri=lambda_uri(fn),
            )
            route = apigwv2.CfnRoute(
                self,
                f"{name}Route",
                api_id=self.ws_api.ref,
                route_key=route_key,
                authorization_type="CUSTOM" if route_key == "$connect" else "NONE",
                authorizer_id=ws_authorizer.ref if route_key == "$connect" else None,
                target=f"integrations/{integration.ref}",
            )
            allow_gateway(perm_id, fn, source)
            if route_key == "$disconnect":
                acknowledge(
                    route,
                    "AwsSolutions-APIG4",
                    "API Gateway invokes $disconnect for a socket that already passed the $connect authorizer, and does not allow "
                    "an authorizer on this route. The handler only deletes the row for that connection id.",
                )
            routes.append(route)
        ws_logs = logs.LogGroup(self, "WsAccessLogs", retention=logs.RetentionDays.ONE_MONTH)
        self.ws_stage = apigwv2.CfnStage(
            self,
            "WebSocketStage",
            api_id=self.ws_api.ref,
            stage_name="notifications",
            auto_deploy=True,
            access_log_settings=apigwv2.CfnStage.AccessLogSettingsProperty(
                destination_arn=ws_logs.log_group_arn,
                format='{"requestId":"$context.requestId","routeKey":"$context.routeKey","status":"$context.status","connectionId":"$context.connectionId"}',
            ),
            default_route_settings=apigwv2.CfnStage.RouteSettingsProperty(
                throttling_rate_limit=50, throttling_burst_limit=100
            ),
        )
        for route in routes:
            self.ws_stage.node.add_dependency(route)
        # Access logging needs the account-level CloudWatch role set by the REST API.
        account = self.rest_api.node.try_find_child("Account")
        if account is not None:
            self.ws_stage.node.add_dependency(account)

        acknowledge(
            self.rest_api.deployment_stage,
            "AwsSolutions-APIG3",
            "WAF is not attached in v1. The API sits behind Cognito auth and stage throttling. Add a web ACL before a public launch.",
        )
        acknowledge(
            self.rest_api,
            "AwsSolutions-IAM4",
            "API Gateway's account-level CloudWatch role uses the AWS managed policy, which is the documented setup.",
        )
