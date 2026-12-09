"""POST /sessions/{id}/tabs/{tab}/retry wiring."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import tenancy  # noqa: E402


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _statements(template, role_prefix):
    out = []
    for res in template.find_resources("AWS::IAM::Policy").values():
        roles = [r.get("Ref", "") for r in res["Properties"].get("Roles", [])]
        if any(r.startswith(role_prefix) for r in roles):
            out += _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    return out


def _retry_methods(template):
    out = []
    for method in template.find_resources("AWS::ApiGateway::Method").values():
        if method["Properties"]["HttpMethod"] == "POST" and "RetryTabFn" in json.dumps(method["Properties"]["Integration"]):
            out.append(method)
    return out


def test_retry_route_is_a_lambda_behind_the_authorizer(templates):
    methods = _retry_methods(templates["api"])
    assert len(methods) == 1
    props = methods[0]["Properties"]
    assert props["Integration"]["Type"] == "AWS_PROXY"
    assert props["AuthorizationType"] == "COGNITO_USER_POOLS"
    assert "Authorizer" in json.dumps(props["AuthorizerId"])


def test_retry_function_uses_the_retry_handler_and_the_fixed_machine_name(templates):
    fns = templates["api"].find_resources("AWS::Lambda::Function")
    fn = next(f for lid, f in fns.items() if lid.startswith("RetryTabFn"))
    assert fn["Properties"]["Handler"] == "provisioning.handlers.retry_tab_route"
    env = fn["Properties"]["Environment"]["Variables"]
    assert {"SESSION_TABLE", "TENANT_ROLE_ARN", "PROVISION_STATE_MACHINE_ARN"} <= set(env)
    assert "-ProvisionSession" in json.dumps(env["PROVISION_STATE_MACHINE_ARN"])


def test_retry_role_can_only_start_provision_session(templates):
    starts = [s for s in _statements(templates["api"], "RetryTabRole") if "states:StartExecution" in _as_list(s["Action"])]
    assert len(starts) == 1
    assert _as_list(starts[0]["Action"]) == ["states:StartExecution"]
    resource = json.dumps(starts[0]["Resource"])
    assert ":stateMachine:" in resource and "-ProvisionSession" in resource and "*" not in resource


def test_retry_role_can_only_describe_provision_session_executions(templates):
    describes = [s for s in _statements(templates["api"], "RetryTabRole") if "states:DescribeExecution" in _as_list(s["Action"])]
    assert len(describes) == 1
    assert _as_list(describes[0]["Action"]) == ["states:DescribeExecution"]
    resource = json.dumps(describes[0]["Resource"])
    assert ":execution:" in resource and "-ProvisionSession:*" in resource


def test_retry_tenant_role_reads_one_session_row_only(templates):
    tenant = _statements(templates["api"], "RetryTabTenantRole")
    dynamo = [s for s in tenant if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))]
    assert [_as_list(s["Action"]) for s in dynamo] == [["dynamodb:GetItem"]]
    assert "dynamodb:LeadingKeys" in json.dumps(dynamo[0]["Condition"])


def test_retry_roles_have_the_boundary_and_no_new_exception(templates):
    found = 0
    for lid, res in templates["api"].find_resources("AWS::IAM::Role").items():
        if lid.startswith(("RetryTabRole", "RetryTabTenantRole")):
            assert "PermissionsBoundary" in res["Properties"], lid
            found += 1
    assert found == 2
    assert not any(name.startswith("RetryTab") for name in tenancy.ROLE_EXCEPTIONS)


def test_list_sessions_route_reads_only_the_history_index_for_the_caller(templates):
    template = templates["api"]
    fns = template.find_resources("AWS::Lambda::Function")
    fn = next(f for lid, f in fns.items() if lid.startswith("ListSessionsFn"))
    assert fn["Properties"]["Handler"] == "ingestion.handlers.list_sessions"
    methods = [
        m for m in template.find_resources("AWS::ApiGateway::Method").values()
        if m["Properties"]["HttpMethod"] == "GET" and "ListSessionsFn" in json.dumps(m["Properties"]["Integration"])
    ]
    assert len(methods) == 1 and methods[0]["Properties"]["AuthorizationType"] == "COGNITO_USER_POOLS"
    dynamo = [
        s for s in _statements(template, "ListSessionsTenantRole")
        if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))
    ]
    assert [_as_list(s["Action"]) for s in dynamo] == [["dynamodb:Query"]]
    assert "${aws:PrincipalTag/user_id}" in json.dumps(dynamo[0]["Condition"])
    assert "user_id-last_active_at-index" in json.dumps(dynamo[0]["Resource"])
