"""POST /sessions/{id}/index-refresh wiring (spec 09 task 3)."""
import json


def _as_list(v):
    return v if isinstance(v, list) else [v]


def _statements(template, role_prefix):
    out = []
    for res in template.find_resources("AWS::IAM::Policy").values():
        roles = [r.get("Ref", "") for r in res["Properties"].get("Roles", [])]
        if any(r.startswith(role_prefix) for r in roles):
            out += _as_list(res["Properties"]["PolicyDocument"]["Statement"])
    return out


def test_refresh_route_is_a_lambda_behind_the_authorizer(templates):
    methods = [
        m for m in templates["api"].find_resources("AWS::ApiGateway::Method").values()
        if "IndexRefreshFn" in json.dumps(m["Properties"]["Integration"])
    ]
    assert len(methods) == 1
    props = methods[0]["Properties"]
    assert props["HttpMethod"] == "POST"
    assert props["Integration"]["Type"] == "AWS_PROXY"
    assert props["AuthorizationType"] == "COGNITO_USER_POOLS"


def test_refresh_function_uses_the_ingestion_handler(templates):
    fns = templates["api"].find_resources("AWS::Lambda::Function")
    fn = next(f for lid, f in fns.items() if lid.startswith("IndexRefreshFn"))
    assert fn["Properties"]["Handler"] == "ingestion.handlers.index_refresh"
    assert {"USER_PROFILE_TABLE", "SESSION_TABLE", "TENANT_ROLE_ARN"} <= set(fn["Properties"]["Environment"]["Variables"])


def test_refresh_tenant_role_is_scoped_to_the_callers_rows(templates):
    dynamo = [
        s for s in _statements(templates["api"], "IndexRefreshTenantRole")
        if any(a.startswith("dynamodb:") for a in _as_list(s["Action"]))
    ]
    assert sorted(sorted(_as_list(s["Action"])) for s in dynamo) == [
        ["dynamodb:GetItem"],
        ["dynamodb:GetItem", "dynamodb:UpdateItem"],
    ]
    for s in dynamo:
        assert "dynamodb:LeadingKeys" in json.dumps(s["Condition"])
    # The handler role itself never touches the tables; it only assumes the tenant role.
    handler = _statements(templates["api"], "IndexRefreshRole")
    assert not any(a.startswith("dynamodb:") for s in handler for a in _as_list(s["Action"]))
