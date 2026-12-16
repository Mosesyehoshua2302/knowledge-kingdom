"""Tool gateway stack (spec 3.4): gateway auth, one Lambda target, narrow roles, secret handling."""
import json

import pytest
from conftest import ENV, make_app
from stacks import build_app


def _one(template, type_):
    found = template.find_resources(type_)
    assert len(found) == 1, f"{type_}: {len(found)}"
    return next(iter(found.items()))


def _statements(template, role_prefix):
    """Allow statements of every policy attached to roles whose logical id starts with `role_prefix`."""
    out = []
    for res in template.find_resources("AWS::IAM::Policy").values():
        roles = [r["Ref"] for r in res["Properties"]["Roles"]]
        if any(r.startswith(role_prefix) for r in roles):
            stmts = res["Properties"]["PolicyDocument"]["Statement"]
            out += [s for s in (stmts if isinstance(stmts, list) else [stmts]) if s["Effect"] == "Allow"]
    return out


def _actions(stmts):
    out = []
    for s in stmts:
        out += s["Action"] if isinstance(s["Action"], list) else [s["Action"]]
    return out


def test_gateway_uses_iam_auth_and_mcp(templates):
    _, gateway = _one(templates["tools"], "AWS::BedrockAgentCore::Gateway")
    props = gateway["Properties"]
    assert props["AuthorizerType"] == "AWS_IAM"
    assert props["ProtocolType"] == "MCP"
    assert "KmsKeyArn" in props
    # The name pattern allows hyphens and no underscores.
    assert props["Name"] == "interview-coach-dev-tools"
    # dev only
    assert props["ExceptionLevel"] == "DEBUG"


def test_debug_errors_only_in_dev():
    from aws_cdk.assertions import Template

    stacks = build_app(make_app(env_name="prod"), env=ENV, nag=False)
    props = _one(Template.from_stack(stacks["tools"]), "AWS::BedrockAgentCore::Gateway")[1]["Properties"]
    assert "ExceptionLevel" not in props


def test_one_target_and_it_is_lambda(templates):
    _, target = _one(templates["tools"], "AWS::BedrockAgentCore::GatewayTarget")
    props = target["Properties"]
    assert props["Name"] == "web-search"
    mcp = props["TargetConfiguration"]["Mcp"]
    assert list(mcp) == ["Lambda"]
    tools = mcp["Lambda"]["ToolSchema"]["InlinePayload"]
    assert [t["Name"] for t in tools] == ["web_search"]
    schema = tools[0]["InputSchema"]
    assert schema["Required"] == ["query"]
    assert set(schema["Properties"]) == {"query", "max_results"}
    assert props["CredentialProviderConfigurations"] == [{"CredentialProviderType": "GATEWAY_IAM_ROLE"}]


def test_gateway_role_invokes_only_the_function(templates):
    t = templates["tools"]
    stmts = _statements(t, "GatewayRole")
    invoke = [s for s in stmts if "lambda:InvokeFunction" in _actions([s])]
    assert len(invoke) == 1
    resource = invoke[0]["Resource"]
    assert "WebSearchFunction" in json.dumps(resource)
    # No other service is reachable from this role besides the key it needs for the encrypted gateway.
    assert {a.split(":")[0] for a in _actions(stmts)} == {"lambda", "kms"}


def test_gateway_trust_is_scoped_to_agentcore_and_this_account(templates):
    _, role = next((k, v) for k, v in templates["tools"].find_resources("AWS::IAM::Role").items() if k.startswith("GatewayRole"))
    stmt = role["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert stmt["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert "aws:SourceAccount" in stmt["Condition"]["StringEquals"]
    assert "aws:SourceArn" in stmt["Condition"]["ArnLike"]
    assert "PermissionsBoundary" in role["Properties"]


def test_secret_uses_the_stack_key_and_holds_no_value(templates):
    _, secret = _one(templates["tools"], "AWS::SecretsManager::Secret")
    props = secret["Properties"]
    assert "KmsKeyId" in props
    assert "SecretString" not in props
    assert "GenerateSecretString" not in props
    # A failed first create must clean up the secret; plain Retain left an orphan with a fixed name.
    assert secret["DeletionPolicy"] == "RetainExceptOnCreate"
    assert secret["UpdateReplacePolicy"] == "Retain"
    # The first name is held by an orphaned secret that is scheduled for deletion.
    assert props["Name"] == "interview-coach-dev/tavily-api-key-v2"


def test_lambda_has_no_data_or_model_access(templates):
    t = templates["tools"]
    actions = _actions(_statements(t, "WebSearchFunctionRole"))
    services = {a.split(":")[0] for a in actions}
    assert services <= {"secretsmanager", "kms", "logs"}, services
    assert not [a for a in actions if a.startswith(("dynamodb:", "s3:", "bedrock:", "bedrock-agentcore:"))]
    _, fn = _one(t, "AWS::Lambda::Function")
    env = fn["Properties"]["Environment"]["Variables"]
    assert env["SEARCH_PROVIDER"] == "tavily"
    assert env["TAVILY_SEARCH_DEPTH"] == "basic"
    assert env["MAX_RESULTS"] == "5"
    assert fn["Properties"]["Timeout"] == 15
    # No reservation by default: a new account has too little concurrency to reserve any.
    assert "ReservedConcurrentExecutions" not in fn["Properties"]
    assert fn["Properties"]["Handler"] == "web_search.handler.handler"
    # Only a secret ARN reaches the function, never a key.
    assert "tvly" not in json.dumps(t.to_json())


def test_secret_is_readable_only_by_the_function_role(templates):
    t = templates["tools"]
    readers = []
    for res in t.find_resources("AWS::IAM::Policy").values():
        stmts = res["Properties"]["PolicyDocument"]["Statement"]
        for s in stmts if isinstance(stmts, list) else [stmts]:
            if "secretsmanager:GetSecretValue" in _actions([s]):
                assert "TavilySecret" in json.dumps(s["Resource"])
                readers += [r["Ref"] for r in res["Properties"]["Roles"]]
    assert len(readers) == 1 and readers[0].startswith("WebSearchFunctionRole")
    # No resource policy opens the secret to anyone else.
    assert not t.find_resources("AWS::SecretsManager::ResourcePolicy")


def test_outputs_and_exposed_attributes(built):
    _, stacks, templates = built
    outputs = set(templates["tools"].to_json()["Outputs"])
    assert {"GatewayArn", "GatewayIdentifier", "GatewayUrl", "TavilySecretArn"} <= outputs
    # The agents stack reads the gateway ARN and URL, so CDK adds two cross-stack exports.
    assert all(o.startswith("ExportsOutput") for o in outputs - {"GatewayArn", "GatewayIdentifier", "GatewayUrl", "TavilySecretArn"})
    assert stacks["tools"].gateway_arn and stacks["tools"].gateway_id and stacks["tools"].gateway_url


def test_config_defaults_and_overrides():
    from aws_cdk.assertions import Template
    from config import load_config

    cfg = load_config(make_app())
    assert cfg.technical_validation is False
    assert cfg.search_concurrency == 0
    on = load_config(make_app(technical_validation="true", search_concurrency=3))
    assert on.technical_validation is True and on.search_concurrency == 3
    stacks = build_app(make_app(search_concurrency=3), env=ENV, nag=False)
    fn = _one(Template.from_stack(stacks["tools"]), "AWS::Lambda::Function")[1]
    assert fn["Properties"]["ReservedConcurrentExecutions"] == 3
    with pytest.raises(ValueError, match="search_concurrency"):
        load_config(make_app(search_concurrency=-1))
