"""AgentCore Runtime deployments, one runtime per entry in AGENTS.

Each agent ships as a code zip (see bundling.py), not a container, so a single
`cdk deploy` can create it. To add a specialist later, add one AgentSpec and
an agents/<name> folder with an agent.py (build_app) and a requirements.txt.
"""
from dataclasses import dataclass
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3_assets as s3_assets
from constructs import Construct

import iam_helpers
from bundling import agent_bundler
from config import Config
from nag import acknowledge

AGENTS_DIR = Path(__file__).resolve().parents[2] / "agents"
ENTRY_POINT = "main.py"
RUNTIME = "PYTHON_3_12"
PRINCIPAL = "bedrock-agentcore.amazonaws.com"
# Prefixes AWS puts in front of a base model id to make an inference profile id.
PROFILE_PREFIXES = ("us.", "eu.", "apac.", "au.", "jp.", "ca.", "global.")


@dataclass(frozen=True)
class AgentSpec:
    name: str
    # Actions on this agent's own SessionState rows. Reached only through the tenant role.
    session_actions: tuple[str, ...]
    uses_model: bool = False
    uses_knowledge_base: bool = False
    # Environment variable the agent reads its Bedrock model id from.
    model_env: str = "PROFILER_MODEL_ID"
    # Actions on the user's own GradingHistory rows, through the tenant role. Empty means no access.
    grading_actions: tuple[str, ...] = ()
    # Checks the text it writes with the guardrail (bedrock:ApplyGuardrail on that guardrail only).
    uses_guardrail: bool = False
    # Gateway tools this agent may call. Empty means no gateway access.
    gateway_tools: tuple[str, ...] = ()


AGENTS = [
    AgentSpec("profiler", ("dynamodb:GetItem", "dynamodb:UpdateItem"), uses_model=True, uses_knowledge_base=True),
    AgentSpec("router", ("dynamodb:GetItem", "dynamodb:UpdateItem")),
    # Reads the session row (index version, mode) and the resume index. It writes no state: WriteTab stores its cards.
    AgentSpec(
        "experience_auditor",
        ("dynamodb:GetItem",),
        uses_model=True,
        uses_knowledge_base=True,
        model_env="EXPERIENCE_MODEL_ID",
        uses_guardrail=True,
    ),
    # The other three specialists read the session row (mode) and the session's JD. They write
    # nothing either: WriteTab stores their cards and the company brief.
    AgentSpec(
        "technical",
        ("dynamodb:GetItem",),
        uses_model=True,
        uses_knowledge_base=True,
        model_env="TECHNICAL_MODEL_ID",
        uses_guardrail=True,
        gateway_tools=("web_search",),
    ),
    AgentSpec(
        "behavioral",
        ("dynamodb:GetItem",),
        uses_model=True,
        uses_knowledge_base=True,
        model_env="BEHAVIORAL_MODEL_ID",
        uses_guardrail=True,
    ),
    AgentSpec(
        "company_researcher",
        ("dynamodb:GetItem",),
        uses_model=True,
        uses_knowledge_base=True,
        model_env="COMPANY_MODEL_ID",
        uses_guardrail=True,
    ),
    # Reads the session row and the user's last grades. It writes nothing: WriteGrade stores the grade.
    AgentSpec(
        "grading",
        ("dynamodb:GetItem",),
        uses_model=True,
        model_env="GRADING_MODEL_ID",
        grading_actions=("dynamodb:Query",),
        uses_guardrail=True,
    ),
]


def runtime_name(cfg: Config, spec: AgentSpec) -> str:
    """AgentCore names allow letters, digits and underscores only (max 48)."""
    return f"{cfg.prefix}_{spec.name}".replace("-", "_")


def _pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def _asset_excludes(spec: AgentSpec) -> list[str]:
    others = [d.name for d in AGENTS_DIR.iterdir() if d.is_dir() and d.name not in ("shared", spec.name)]
    return ["tests", "__pycache__", "*.pyc", *others]


class AgentsStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        key: kms.IKey,
        session_state: dynamodb.ITable,
        grading_history: dynamodb.ITable,
        knowledge_base_id: str,
        boundary: iam.IManagedPolicy,
        guardrail_arn: str,
        guardrail_id: str,
        guardrail_version: str,
        gateway_arn: str,
        gateway_url: str,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.runtimes: dict[str, agentcore.CfnRuntime] = {}
        self.execution_roles: dict[str, iam.Role] = {}
        self.tenant_roles: dict[str, iam.Role] = {}
        self._guardrail = (guardrail_arn, guardrail_id, guardrail_version)
        self._gateway = (gateway_arn, gateway_url)

        for spec in AGENTS:
            self._add_agent(cfg, spec, key, session_state, grading_history, knowledge_base_id, boundary)

        self.runtime_arns = {name: rt.attr_agent_runtime_arn for name, rt in self.runtimes.items()}

    def _add_agent(self, cfg, spec, key, session_state, grading_history, knowledge_base_id, boundary) -> None:
        pascal = _pascal(spec.name)
        name = runtime_name(cfg, spec)

        asset = s3_assets.Asset(
            self,
            f"{pascal}Code",
            path=str(AGENTS_DIR),
            exclude=_asset_excludes(spec),
            bundling=cdk.BundlingOptions(
                image=cdk.DockerImage.from_registry("public.ecr.aws/sam/build-python3.12"),
                local=agent_bundler(AGENTS_DIR, spec.name),
                command=["false"],
            ),
        )

        role = self._execution_role(cfg, spec, name, pascal, boundary)
        tenant = iam_helpers.new_tenant_role(self, f"{pascal}TenantRole", role, boundary)
        iam_helpers.grant_tenant_table(tenant, session_state, list(spec.session_actions))
        if spec.grading_actions:
            iam_helpers.grant_tenant_table(tenant, grading_history, list(spec.grading_actions))
        iam_helpers.grant_key(tenant, key, ["kms:Decrypt", "kms:GenerateDataKey"])
        if spec.uses_knowledge_base:
            role.add_to_principal_policy(
                iam.PolicyStatement(
                    actions=["bedrock:Retrieve"],
                    resources=[f"arn:{self.partition}:bedrock:{self.region}:{self.account}:knowledge-base/{knowledge_base_id}"],
                )
            )

        env = {"SESSION_TABLE": session_state.table_name, "TENANT_ROLE_ARN": tenant.role_arn}
        if spec.grading_actions:
            env["GRADING_TABLE"] = grading_history.table_name
        if spec.uses_knowledge_base:
            env["KNOWLEDGE_BASE_ID"] = knowledge_base_id
        if spec.uses_model:
            env[spec.model_env] = cfg.model_id
        if spec.uses_guardrail:
            arn, guardrail_id, version = self._guardrail
            role.add_to_principal_policy(iam.PolicyStatement(actions=["bedrock:ApplyGuardrail"], resources=[arn]))
            env["GUARDRAIL_ID"] = guardrail_id
            env["GUARDRAIL_VERSION"] = version
        if spec.gateway_tools:
            arn, url = self._gateway
            role.add_to_principal_policy(iam.PolicyStatement(actions=["bedrock-agentcore:InvokeGateway"], resources=[arn]))
            env["TOOL_GATEWAY_URL"] = url
            env["TOOL_GATEWAY_TOOLS"] = ",".join(spec.gateway_tools)
            env["TECHNICAL_VALIDATION"] = "on" if cfg.technical_validation else "off"
            env["VALIDATION_MAX_RESULTS"] = "5"
            env["VALIDATION_MAX_SEARCHES_PER_CARD"] = "3"
            env["VALIDATION_CONCURRENCY"] = "4"
            env["VALIDATION_MAX_ATTEMPTS"] = "2"

        runtime = agentcore.CfnRuntime(
            self,
            f"{pascal}Runtime",
            agent_runtime_name=name,
            description=f"Interview Coach {spec.name} agent ({cfg.env_name})",
            role_arn=role.role_arn,
            agent_runtime_artifact=agentcore.CfnRuntime.AgentRuntimeArtifactProperty(
                code_configuration=agentcore.CfnRuntime.CodeConfigurationProperty(
                    code=agentcore.CfnRuntime.CodeProperty(
                        s3=agentcore.CfnRuntime.S3LocationProperty(
                            bucket=asset.s3_bucket_name, prefix=asset.s3_object_key
                        )
                    ),
                    entry_point=[ENTRY_POINT],
                    runtime=RUNTIME,
                )
            ),
            network_configuration=agentcore.CfnRuntime.NetworkConfigurationProperty(network_mode="PUBLIC"),
            protocol_configuration="HTTP",
            environment_variables=env,
        )
        # The role's policy must exist before AgentCore checks the role.
        runtime.node.add_dependency(role)
        self.runtimes[spec.name] = runtime
        self.execution_roles[spec.name] = role
        self.tenant_roles[spec.name] = tenant

    def _execution_role(self, cfg, spec, name, pascal, boundary) -> iam.Role:
        """Execution role. Statements follow the "direct deploy" and "Runtime execution role"
        examples in the AgentCore runtime permissions page, narrowed to this agent."""
        trust = iam.ServicePrincipal(PRINCIPAL).with_conditions(
            {
                "StringEquals": {"aws:SourceAccount": self.account},
                "ArnLike": {"aws:SourceArn": f"arn:{self.partition}:bedrock-agentcore:{self.region}:{self.account}:*"},
            }
        )
        role = iam_helpers.new_role(self, f"{pascal}RuntimeRole", trust, boundary)
        part, region, account = self.partition, self.region, self.account
        log_groups = f"arn:{part}:logs:{region}:{account}:log-group:/aws/bedrock-agentcore/runtimes"
        directory = f"arn:{part}:bedrock-agentcore:{region}:{account}:workload-identity-directory/default"

        def allow(actions, resources, conditions=None):
            role.add_to_principal_policy(iam.PolicyStatement(actions=actions, resources=resources, conditions=conditions))

        allow(["logs:DescribeLogStreams", "logs:CreateLogGroup"], [f"{log_groups}/*"])
        allow(["logs:PutResourcePolicy"], [f"{log_groups}/{name}-*"])
        allow(["logs:DescribeLogGroups"], [f"arn:{part}:logs:{region}:{account}:log-group:*"])
        allow(["logs:CreateLogStream", "logs:PutLogEvents"], [f"{log_groups}/*:log-stream:*"])
        allow(
            ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"],
            ["*"],
        )
        allow(["cloudwatch:PutMetricData"], ["*"], {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}})
        allow(
            [
                "bedrock-agentcore:GetWorkloadAccessToken",
                "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
                "bedrock-agentcore:GetWorkloadAccessTokenForUserId",
            ],
            [directory, f"{directory}/workload-identity/{name}-*"],
        )
        if spec.uses_model:
            allow(["bedrock:InvokeModel"], self._model_resources(cfg.model_id))

        acknowledge(
            role,
            "AwsSolutions-IAM5",
            "Wildcards follow the AgentCore runtime permissions page: log groups and streams the runtime creates under "
            "/aws/bedrock-agentcore/runtimes, X-Ray and CloudWatch actions that have no resource ARNs (metrics are limited "
            "to the bedrock-agentcore namespace), and this runtime's own workload identities.",
        )
        return role

    def _model_resources(self, model_id: str) -> list[str]:
        """The profile (if the id is one) and the base model it routes to, in any region."""
        base = model_id
        resources = []
        for prefix in PROFILE_PREFIXES:
            if model_id.startswith(prefix):
                base = model_id[len(prefix):]
                resources.append(f"arn:{self.partition}:bedrock:{self.region}:{self.account}:inference-profile/{model_id}")
                break
        resources.append(f"arn:{self.partition}:bedrock:*::foundation-model/{base}")
        return resources
