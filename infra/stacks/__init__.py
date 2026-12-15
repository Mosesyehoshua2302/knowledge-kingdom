import aws_cdk as cdk
from cdk_nag import AwsSolutionsChecks

from config import load_config

from .agents import AgentsStack
from .api import ApiStack
from .data import DataStack
from .deletion import DeletionStack
from .grading import GradingStack
from .hosting import HostingStack
from .identity import IdentityStack
from .ingestion import IngestionStack
from .knowledge import KnowledgeStack
from .provisioning import ProvisioningStack
from .security import SecurityStack
from .storage import StorageStack
from .tools import ToolsStack
from .voice import VoiceStack


def build_app(app: cdk.App, env: cdk.Environment | None = None, nag: bool = True) -> dict:
    """Create all stacks. Resources are passed through constructor props."""
    cfg = load_config(app)
    name = cfg.prefix

    security = SecurityStack(app, f"{name}-security", cfg=cfg, env=env)
    identity = IdentityStack(app, f"{name}-identity", cfg=cfg, env=env)
    data = DataStack(app, f"{name}-data", cfg=cfg, key=security.key, env=env)
    storage = StorageStack(app, f"{name}-storage", cfg=cfg, key=security.key, env=env)
    knowledge = KnowledgeStack(
        app, f"{name}-knowledge", cfg=cfg, key=security.key, bucket=storage.bucket, env=env
    )
    tools = ToolsStack(app, f"{name}-tools", cfg=cfg, key=security.key, boundary=security.boundary, env=env)
    agents = AgentsStack(
        app,
        f"{name}-agents",
        cfg=cfg,
        key=security.key,
        session_state=data.session_state,
        grading_history=data.grading_history,
        knowledge_base_id=knowledge.knowledge_base.attr_knowledge_base_id,
        boundary=security.boundary,
        guardrail_arn=security.guardrail.attr_guardrail_arn,
        guardrail_id=security.guardrail.attr_guardrail_id,
        guardrail_version=security.guardrail_version.attr_version,
        gateway_arn=tools.gateway_arn,
        gateway_url=tools.gateway_url,
        env=env,
    )
    api = ApiStack(
        app,
        f"{name}-api",
        cfg=cfg,
        key=security.key,
        user_pool=identity.user_pool,
        user_pool_client=identity.client,
        bucket=storage.bucket,
        user_profile=data.user_profile,
        session_state=data.session_state,
        grading_history=data.grading_history,
        boundary=security.boundary,
        env=env,
    )
    provisioning = ProvisioningStack(
        app,
        f"{name}-provisioning",
        cfg=cfg,
        key=security.key,
        session_state=data.session_state,
        connections=api.connections,
        ws_api_id=api.ws_api.ref,
        ws_stage=api.ws_stage.stage_name,
        runtime_arns=agents.runtime_arns,
        boundary=security.boundary,
        env=env,
    )
    voice = VoiceStack(
        app,
        f"{name}-voice",
        cfg=cfg,
        key=security.key,
        bucket=storage.bucket,
        user_profile=data.user_profile,
        session_state=data.session_state,
        connections=api.connections,
        ws_api_id=api.ws_api.ref,
        ws_stage=api.ws_stage.stage_name,
        invoke_agent=provisioning.invoke_agent,
        boundary=security.boundary,
        env=env,
    )
    grading = GradingStack(
        app,
        f"{name}-grading",
        cfg=cfg,
        key=security.key,
        grading_history=data.grading_history,
        connections=api.connections,
        ws_api_id=api.ws_api.ref,
        ws_stage=api.ws_stage.stage_name,
        invoke_agent=provisioning.invoke_agent,
        boundary=security.boundary,
        env=env,
    )
    ingestion = IngestionStack(
        app,
        f"{name}-ingestion",
        cfg=cfg,
        key=security.key,
        bucket=storage.bucket,
        user_profile=data.user_profile,
        session_state=data.session_state,
        connections=api.connections,
        ws_api_id=api.ws_api.ref,
        ws_stage=api.ws_stage.stage_name,
        knowledge_base_id=knowledge.knowledge_base.attr_knowledge_base_id,
        data_source_id=knowledge.data_source.attr_data_source_id,
        state_machine_arn=provisioning.state_machine.state_machine_arn,
        provision_on_index=cfg.provision_on_index,
        boundary=security.boundary,
        env=env,
    )
    deletion = DeletionStack(
        app,
        f"{name}-deletion",
        cfg=cfg,
        key=security.key,
        bucket=storage.bucket,
        user_profile=data.user_profile,
        session_state=data.session_state,
        grading_history=data.grading_history,
        connections=api.connections,
        knowledge_base_id=knowledge.knowledge_base.attr_knowledge_base_id,
        data_source_id=knowledge.data_source.attr_data_source_id,
        boundary=security.boundary,
        env=env,
    )
    hosting = HostingStack(
        app,
        f"{name}-hosting",
        cfg=cfg,
        rest_api=api.rest_api,
        ws_api=api.ws_api,
        ws_stage=api.ws_stage,
        user_pool=identity.user_pool,
        user_pool_client=identity.client,
        user_pool_domain=identity.domain,
        env=env,
    )

    stacks = {
        "security": security,
        "identity": identity,
        "data": data,
        "storage": storage,
        "knowledge": knowledge,
        "tools": tools,
        "agents": agents,
        "api": api,
        "provisioning": provisioning,
        "ingestion": ingestion,
        "voice": voice,
        "grading": grading,
        "deletion": deletion,
        "hosting": hosting,
    }
    if nag:
        cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app, verbose=True))
    return stacks
