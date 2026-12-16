"""Tool gateway: an AgentCore Gateway with one Lambda target, web search backed by Tavily.

The gateway uses AWS_IAM inbound auth, so a caller needs bedrock-agentcore:InvokeGateway on its ARN
(AgentsStack grants that to the Technical agent only). The Lambda sees no user data and no user_id.
The Tavily key lives in a secret that is created empty; the key is stored by hand (see infra/README.md).
"""
import hashlib
from pathlib import Path
import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct
import iam_helpers
from bundling import LocalBundler
from config import Config
from nag import acknowledge

REPO = Path(__file__).resolve().parents[2]
WEB_SEARCH_DIR = REPO / "services" / "tools" / "web_search"
SEARCH_TYPES = REPO / "agents" / "shared" / "search_types.py"
RUNTIME = lambda_.Runtime.PYTHON_3_12
PRINCIPAL = "bedrock-agentcore.amazonaws.com"
TARGET_NAME = "web-search"

# Spec 4.1. The name here is the bare tool name; over MCP the gateway shows `web-search___web_search`.
TOOL_NAME = "web_search"
TOOL_DESCRIPTION = (
    "Search curated, high-quality technical documentation sites for current information. Returns up to "
    "max_results results with title, url, published date when known, and a snippet."
)


def gateway_name(cfg: Config) -> str:
    """The CloudFormation pattern for a gateway name is letters, digits and single hyphens (max 48).
    Underscores are not allowed there, unlike runtime names."""
    return f"{cfg.prefix}-tools"


def _source_hash() -> str:
    digest = hashlib.sha256()
    for path in sorted(WEB_SEARCH_DIR.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(WEB_SEARCH_DIR)).encode())
            digest.update(path.read_bytes())
    digest.update(SEARCH_TYPES.read_bytes())
    return digest.hexdigest()


def web_search_code() -> lambda_.Code:
    """`web_search/` at the asset root with domains.json, plus the shared search types it imports.
    The handler string is `web_search.handler.handler`."""
    bundler = LocalBundler(
        WEB_SEARCH_DIR / "requirements.txt",
        trees={"web_search": WEB_SEARCH_DIR},
        files={
            "agents/__init__.py": "",
            "agents/shared/__init__.py": "",
            "agents/shared/search_types.py": SEARCH_TYPES.read_text(),
        },
    )
    return lambda_.Code.from_asset(
        str(WEB_SEARCH_DIR),
        asset_hash_type=cdk.AssetHashType.CUSTOM,
        asset_hash=_source_hash(),
        bundling=cdk.BundlingOptions(image=RUNTIME.bundling_image, local=bundler, command=["false"]),
    )


class ToolsStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        boundary: iam.IManagedPolicy,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Created empty on purpose: no value in code, context or the template. The key is stored out of band.
        self.secret = secretsmanager.CfnSecret(
            self,
            "TavilySecret",
            # "-v2": the first name is still reserved by a secret that is scheduled for deletion.
            name=f"{cfg.prefix}/tavily-api-key-v2",
            description="Tavily API key for the web search tool. Value is set by hand, never in code.",
            kms_key_id=key.key_arn,
        )
        # Kept if the stack is later deleted or the secret replaced, so the key is not lost. A failed first
        # create still deletes it: plain RETAIN left an orphan behind after the first failed deploy, and the
        # fixed name then blocked every later create.
        self.secret.apply_removal_policy(cdk.RemovalPolicy.RETAIN_ON_UPDATE_OR_DELETE)
        acknowledge(
            self.secret,
            "AwsSolutions-SMG4",
            "A third-party API key cannot be rotated by Secrets Manager. It is rotated by hand in Tavily and stored "
            "here every 90 days (infra/README.md).",
        )

        self.function = self._web_search_function(cfg, key, boundary)
        self._gateway(cfg, key, boundary)

        cdk.CfnOutput(self, "GatewayArn", value=self.gateway_arn)
        cdk.CfnOutput(self, "GatewayIdentifier", value=self.gateway_id)
        cdk.CfnOutput(self, "GatewayUrl", value=self.gateway_url)
        cdk.CfnOutput(self, "TavilySecretArn", value=self.secret.ref)

    def _web_search_function(self, cfg: Config, key: kms.IKey, boundary: iam.IManagedPolicy) -> lambda_.Function:
        role = iam_helpers.new_role(
            self, "WebSearchFunctionRole", iam.ServicePrincipal("lambda.amazonaws.com"), boundary
        )
        # Read the one secret, and decrypt it with the stack key. Nothing else.
        role.add_to_principal_policy(
            iam.PolicyStatement(actions=["secretsmanager:GetSecretValue"], resources=[self.secret.ref])
        )
        iam_helpers.grant_key(role, key, ["kms:Decrypt"])
        log_group = logs.LogGroup(self, "WebSearchLogs", retention=logs.RetentionDays.ONE_MONTH)
        log_group.grant_write(role)
        fn = lambda_.Function(
            self,
            "WebSearchFunction",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=web_search_code(),
            handler="web_search.handler.handler",
            role=role,
            environment={
                "SEARCH_PROVIDER": "tavily",
                "TAVILY_SECRET_ARN": self.secret.ref,
                "TAVILY_SEARCH_DEPTH": "basic",
                "MAX_RESULTS": "5",
            },
            timeout=cdk.Duration.seconds(15),
            memory_size=256,
            # Left unset when 0: reserving needs 10 executions to stay unreserved in the account.
            reserved_concurrent_executions=cfg.search_concurrency or None,
            log_group=log_group,
        )
        acknowledge(
            fn,
            "AwsSolutions-L1",
            "Python 3.12 is the project runtime (specs/README.md assumptions). Move all functions together when that changes.",
        )
        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Only log writes, which end in ':*' because Lambda names the log streams.",
        )
        return fn

    def _gateway(self, cfg: Config, key: kms.IKey, boundary: iam.IManagedPolicy) -> None:
        name = gateway_name(cfg)
        trust = iam.ServicePrincipal(PRINCIPAL).with_conditions(
            {
                "StringEquals": {"aws:SourceAccount": self.account},
                # The gateway id is the name plus a suffix, and the role has to exist before the gateway does.
                "ArnLike": {"aws:SourceArn": f"arn:{self.partition}:bedrock-agentcore:{self.region}:{self.account}:gateway/{name}-*"},
            }
        )
        role = iam_helpers.new_role(self, "GatewayRole", trust, boundary)
        role.add_to_principal_policy(
            iam.PolicyStatement(actions=["lambda:InvokeFunction"], resources=[self.function.function_arn])
        )
        # A gateway encrypted with a customer key needs these on the key (gateway encryption page of the developer guide).
        iam_helpers.grant_key(role, key, ["kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey"])
        role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["kms:CreateGrant"],
                resources=[key.key_arn],
                conditions={
                    "StringEquals": {"kms:ViaService": f"bedrock-agentcore.{self.region}.amazonaws.com"},
                    "ForAllValues:StringEquals": {"kms:GrantOperations": ["Decrypt", "GenerateDataKey"]},
                },
            )
        )

        gateway = agentcore.CfnGateway(
            self,
            "Gateway",
            name=name,
            description="Tools for the interview coach agents.",
            authorizer_type="AWS_IAM",
            protocol_type="MCP",
            role_arn=role.role_arn,
            kms_key_arn=key.key_arn,
            exception_level="DEBUG" if cfg.env_name == "dev" else None,
        )
        # The role's policy must exist before AgentCore checks the role.
        gateway.node.add_dependency(role)

        schema = agentcore.CfnGatewayTarget.SchemaDefinitionProperty
        target = agentcore.CfnGatewayTarget(
            self,
            "WebSearchTarget",
            gateway_identifier=gateway.ref,
            name=TARGET_NAME,
            description="Web search over curated technical documentation sites.",
            target_configuration=agentcore.CfnGatewayTarget.TargetConfigurationProperty(
                mcp=agentcore.CfnGatewayTarget.McpTargetConfigurationProperty(
                    lambda_=agentcore.CfnGatewayTarget.McpLambdaTargetConfigurationProperty(
                        lambda_arn=self.function.function_arn,
                        tool_schema=agentcore.CfnGatewayTarget.ToolSchemaProperty(
                            inline_payload=[
                                agentcore.CfnGatewayTarget.ToolDefinitionProperty(
                                    name=TOOL_NAME,
                                    description=TOOL_DESCRIPTION,
                                    input_schema=schema(
                                        type="object",
                                        properties={
                                            "query": schema(
                                                type="string",
                                                description="Plain search terms, at most 200 characters.",
                                            ),
                                            "max_results": schema(
                                                type="integer", description="1 to 5. Default 5."
                                            ),
                                        },
                                        required=["query"],
                                    ),
                                )
                            ]
                        ),
                    )
                )
            ),
            credential_provider_configurations=[
                agentcore.CfnGatewayTarget.CredentialProviderConfigurationProperty(
                    credential_provider_type="GATEWAY_IAM_ROLE"
                )
            ],
        )
        target.node.add_dependency(role)

        self.gateway_arn = gateway.attr_gateway_arn
        self.gateway_id = gateway.attr_gateway_identifier
        self.gateway_url = gateway.attr_gateway_url
