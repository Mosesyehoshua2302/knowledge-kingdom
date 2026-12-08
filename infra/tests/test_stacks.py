"""Assertion tests per stack, plus a snapshot of each template."""
import json
import os
import re
from pathlib import Path

import pytest
from aws_cdk.assertions import Match

from conftest import ENV, make_app
from stacks import build_app

SNAPSHOTS = Path(__file__).parent / "snapshots"


def resources(template, type_):
    return template.find_resources(type_)


def keys(props):
    return {k["KeyType"]: k["AttributeName"] for k in props["KeySchema"]}


# 1. App produces every stack
def test_all_stacks_exist(built):
    _, stacks, _ = built
    assert set(stacks) == {"security", "identity", "data", "storage", "knowledge", "agents", "api", "provisioning", "ingestion", "voice", "grading", "deletion", "hosting"}


# 10. Env name and model id come from context
def test_context_drives_names_and_model():
    app = make_app(env_name="qa", model_id="test-model")
    stacks = build_app(app, env=ENV, nag=False)
    assert stacks["data"].stack_name == "interview-coach-qa-data"
    from aws_cdk.assertions import Template

    Template.from_stack(stacks["knowledge"]).has_resource_properties(
        "AWS::SSM::Parameter", {"Name": "/interview-coach-qa/model-id", "Value": "test-model"}
    )


def test_missing_model_id_fails():
    app = make_app(model_id="")
    with pytest.raises(ValueError, match="model_id"):
        build_app(app, env=ENV, nag=False)


# 5. Security
def test_kms_key_rotates(templates):
    t = templates["security"]
    t.has_resource_properties("AWS::KMS::Key", {"EnableKeyRotation": True})
    t.has_resource_properties("AWS::KMS::Alias", {"AliasName": "alias/interview-coach-dev"})


def test_key_allows_s3_vectors(templates):
    t = templates["security"]
    t.has_resource_properties(
        "AWS::KMS::Key",
        {
            "KeyPolicy": {
                "Statement": Match.array_with(
                    [Match.object_like({"Principal": {"Service": "indexing.s3vectors.amazonaws.com"}})]
                )
            }
        },
    )


# 2. Identity
def test_user_pool_and_client(templates):
    t = templates["identity"]
    t.resource_count_is("AWS::Cognito::UserPool", 1)
    t.has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {"AllowedOAuthFlows": ["code"], "GenerateSecret": False},
    )


def test_identity_providers_from_config():
    app = make_app(
        google={"client_id": "g-client", "secret_name": "ic/google"},
        oidc_providers=[
            {"name": "Yahoo", "issuer_url": "https://api.login.yahoo.com", "client_id": "y", "secret_name": "ic/yahoo"}
        ],
        saml_providers=[{"name": "Corp", "metadata_url": "https://idp.example.com/metadata.xml"}],
    )
    stacks = build_app(app, env=ENV, nag=False)
    from aws_cdk.assertions import Template

    t = Template.from_stack(stacks["identity"])
    t.has_resource_properties("AWS::Cognito::UserPoolIdentityProvider", {"ProviderType": "Google"})
    t.has_resource_properties("AWS::Cognito::UserPoolIdentityProvider", {"ProviderType": "OIDC", "ProviderName": "Yahoo"})
    t.has_resource_properties("AWS::Cognito::UserPoolIdentityProvider", {"ProviderType": "SAML", "ProviderName": "Corp"})
    t.has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {"SupportedIdentityProviders": Match.array_with(["Google", "Yahoo", "Corp"])},
    )
    # Secrets come from Secrets Manager, never plain text.
    body = json.dumps(t.to_json())
    assert "resolve:secretsmanager:ic/google" in body
    assert "resolve:secretsmanager:ic/yahoo" in body


# 3. Data (task 4.1)
def test_table_keys_match_tech_md(templates):
    tables = resources(templates["data"], "AWS::DynamoDB::Table")
    by_name = {v["Properties"]["TableName"].split("-")[-1]: v["Properties"] for v in tables.values()}
    assert keys(by_name["UserProfile"]) == {"HASH": "user_id"}
    assert keys(by_name["SessionState"]) == {"HASH": "user_id", "RANGE": "session_id"}
    assert keys(by_name["GradingHistory"]) == {"HASH": "user_id", "RANGE": "graded_at"}


def test_session_history_gsi(templates):
    tables = resources(templates["data"], "AWS::DynamoDB::Table")
    session = next(v["Properties"] for v in tables.values() if v["Properties"]["TableName"].endswith("SessionState"))
    gsis = session["GlobalSecondaryIndexes"]
    assert len(gsis) == 1
    assert keys(gsis[0]) == {"HASH": "user_id", "RANGE": "last_active_at"}


# 4. Storage
def test_bucket_lifecycle_and_tls(templates):
    t = templates["storage"]
    t.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "LifecycleConfiguration": {
                "Rules": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Id": "expire-audio",
                                "ExpirationInDays": 30,
                                "TagFilters": [{"Key": "retention", "Value": "audio-30d"}],
                            }
                        )
                    ]
                )
            }
        },
    )
    t.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [Match.object_like({"Effect": "Deny", "Condition": {"Bool": {"aws:SecureTransport": "false"}}})]
                )
            }
        },
    )


# 6. Knowledge base
def test_knowledge_base_on_s3_vectors(templates):
    t = templates["knowledge"]
    t.has_resource_properties("AWS::Bedrock::KnowledgeBase", {"StorageConfiguration": {"Type": "S3_VECTORS"}})
    t.has_resource_properties("AWS::S3Vectors::VectorBucket", {"EncryptionConfiguration": {"SseType": "aws:kms"}})
    t.has_resource_properties(
        "AWS::Bedrock::DataSource",
        {"ServerSideEncryptionConfiguration": {"KmsKeyArn": Match.any_value()}},
    )


def test_metadata_fields_stay_filterable(templates):
    from stacks.knowledge import FILTER_FIELDS

    index = next(iter(resources(templates["knowledge"], "AWS::S3Vectors::Index").values()))["Properties"]
    non_filterable = index["MetadataConfiguration"]["NonFilterableMetadataKeys"]
    assert set(FILTER_FIELDS) == {"user_id", "session_id", "source_type", "version"}
    assert not set(FILTER_FIELDS) & set(non_filterable)


# 7. API
def test_rest_routes_use_cognito(templates):
    methods = resources(templates["api"], "AWS::ApiGateway::Method")
    assert len(methods) == 12
    for m in methods.values():
        assert m["Properties"]["AuthorizationType"] == "COGNITO_USER_POOLS"
    templates["api"].has_resource_properties("AWS::ApiGateway::Authorizer", {"Type": "COGNITO_USER_POOLS"})


def test_websocket_api(templates):
    t = templates["api"]
    t.has_resource_properties("AWS::ApiGatewayV2::Api", {"ProtocolType": "WEBSOCKET"})
    t.has_resource_properties("AWS::ApiGatewayV2::Route", {"RouteKey": "$connect", "AuthorizationType": "CUSTOM"})
    t.has_resource_properties("AWS::ApiGatewayV2::Route", {"RouteKey": "$disconnect"})
    t.has_resource_properties(
        "AWS::ApiGatewayV2::Authorizer",
        {"AuthorizerType": "REQUEST", "IdentitySource": ["route.request.querystring.token"]},
    )
    t.has_resource_properties("AWS::ApiGatewayV2::Stage", {"StageName": "notifications"})
    t.has_resource_properties(
        "AWS::DynamoDB::Table",
        {"KeySchema": [{"AttributeName": "connection_id", "KeyType": "HASH"}], "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True}},
    )


# Snapshots. Set UPDATE_SNAPSHOTS=1 to rewrite them after an intended change.
def _mask_assets(template: dict) -> dict:
    """Lambda asset hashes change with every code edit; the snapshot ignores them."""
    text = re.sub(r'"[0-9a-f]{64}\.zip"', '"ASSET.zip"', json.dumps(template))
    return json.loads(text)


@pytest.mark.parametrize("name", ["security", "identity", "data", "storage", "knowledge", "agents", "api", "provisioning", "ingestion", "voice", "grading", "deletion", "hosting"])
def test_snapshot(templates, name):
    current = _mask_assets(templates[name].to_json())
    path = SNAPSHOTS / f"{name}.json"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not path.exists():
        SNAPSHOTS.mkdir(exist_ok=True)
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    assert current == json.loads(path.read_text())


# Spec 02: ingestion wiring
SERVICE_COMMON = Path(__file__).resolve().parents[2] / "services" / "ingestion" / "common.py"


def test_data_source_reads_only_chunks(templates):
    from stacks.knowledge import CHUNK_PREFIX

    templates["knowledge"].has_resource_properties(
        "AWS::Bedrock::DataSource",
        {
            "DataSourceConfiguration": {"S3Configuration": {"InclusionPrefixes": [CHUNK_PREFIX]}},
            "VectorIngestionConfiguration": {"ChunkingConfiguration": {"ChunkingStrategy": "NONE"}},
        },
    )
    # The service writes chunks under the same prefix.
    assert f'CHUNK_PREFIX = "{CHUNK_PREFIX}"' in SERVICE_COMMON.read_text()


def test_upload_rule_skips_audio_and_chunks(templates):
    from fnmatch import fnmatchcase

    from stacks.ingestion import UPLOAD_PATTERNS

    rule = next(iter(resources(templates["ingestion"], "AWS::Events::Rule").values()))["Properties"]
    assert rule["EventPattern"]["detail"]["object"]["key"] == [{"wildcard": p} for p in UPLOAD_PATTERNS]

    def matches(key):
        return any(fnmatchcase(key, p) for p in UPLOAD_PATTERNS)

    assert matches("u1/resume/v3/cv.pdf")
    assert matches("u1/jd/s1/jd.txt")
    assert not matches("u1/audio/s1/c1/a.webm")
    assert not matches("chunks/u1/resume-v3/experience/0/bullet/1.txt")
    assert not matches("chunks/u1/jd-s1/requirements/0.txt.metadata.json")


def test_upload_routes_call_lambda(templates):
    methods = resources(templates["api"], "AWS::ApiGateway::Method").values()
    proxied = [m for m in methods if m["Properties"]["Integration"]["Type"] == "AWS_PROXY"]
    # resume upload, create session, the mode change, the three voice routes (cards, answer, hint), retry, grade,
    # the session list, the grades list and the index refresh
    assert len(proxied) == 12  # the session list, the grades list and the index refresh joined in spec 09
    # those handlers plus delete_audio (no route yet) and the WebSocket authorizer, connect and disconnect
    templates["api"].resource_count_is("AWS::Lambda::Function", 16)


def test_tenant_role_needs_user_id_tag(templates):
    roles = resources(templates["api"], "AWS::IAM::Role")
    tenant = next(r for k, r in roles.items() if k.startswith("UploadTenantRole"))
    stmt = tenant["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert sorted(stmt["Action"]) == ["sts:AssumeRole", "sts:TagSession"]
    assert stmt["Condition"]["StringLike"] == {"aws:RequestTag/user_id": "?*"}
    assert stmt["Condition"]["ForAllValues:StringEquals"] == {"aws:TagKeys": ["user_id"]}


def test_indexer_queue_has_dlq(templates):
    t = templates["ingestion"]
    t.has_resource_properties(
        "AWS::SQS::Queue",
        {"RedrivePolicy": {"maxReceiveCount": 5, "deadLetterTargetArn": Match.any_value()}, "VisibilityTimeout": 1800},
    )
    t.has_resource_properties("AWS::Lambda::EventSourceMapping", {"BatchSize": 1})
