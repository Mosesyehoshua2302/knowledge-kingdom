"""Req 5, 8 and 9: encryption, least privilege and user_id scoping."""
import aws_cdk as cdk
import pytest
from aws_cdk import aws_iam as iam
from aws_cdk.assertions import Template

import iam_helpers
import tenancy
from conftest import ENV, make_app
from stacks import build_app
from stacks.data import SESSION_HISTORY_INDEX


@pytest.mark.parametrize("name", ["security", "identity", "data", "storage", "knowledge", "tools", "agents", "api", "provisioning", "ingestion", "voice", "grading", "hosting"])
def test_every_stack_is_user_scoped(templates, name):
    assert tenancy.check_template(templates[name].to_json()) == []


def test_every_table_encrypted_with_cmk_and_pitr(templates):
    count = 0
    for name in ("data", "api"):
        for logical_id, res in templates[name].find_resources("AWS::DynamoDB::Table").items():
            p = res["Properties"]
            assert p["SSESpecification"]["SSEEnabled"] is True, logical_id
            assert p["SSESpecification"]["SSEType"] == "KMS", logical_id
            assert "KMSMasterKeyId" in p["SSESpecification"], logical_id
            assert p["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is True, logical_id
            count += 1
    assert count == 4


def test_bucket_blocks_public_access_and_uses_cmk(templates):
    buckets = templates["storage"].find_resources("AWS::S3::Bucket")
    assert len(buckets) == 1
    p = next(iter(buckets.values()))["Properties"]
    assert p["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    rule = p["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]["ServerSideEncryptionByDefault"]
    assert rule["SSEAlgorithm"] == "aws:kms"
    assert "KMSMasterKeyID" in rule


def _role_stack(grant):
    """A throwaway stack that grants a role access to the real tables and bucket."""
    app = make_app()
    stacks = build_app(app, env=ENV, nag=False)
    stack = cdk.Stack(app, "RoleTest", env=ENV)
    role = iam_helpers.new_role(
        stack, "AgentRole", iam.ServicePrincipal("bedrock-agentcore.amazonaws.com"), stacks["security"].boundary
    )
    grant(role, stacks)
    return Template.from_stack(stack).to_json()


def test_tenant_helpers_pass_the_check():
    def grant(role, s):
        iam_helpers.grant_tenant_table(
            role, s["data"].session_state, iam_helpers.TABLE_READ + iam_helpers.TABLE_WRITE, [SESSION_HISTORY_INDEX]
        )
        iam_helpers.grant_tenant_objects(role, s["storage"].bucket, iam_helpers.OBJECT_READ, "resume/*")
        iam_helpers.grant_key(role, s["security"].key, ["kms:Decrypt"])

    template = _role_stack(grant)
    assert tenancy.check_template(template) == []
    role = next(iter(Template.from_json(template).find_resources("AWS::IAM::Role").values()))
    assert "PermissionsBoundary" in role["Properties"]


def test_unscoped_table_grant_fails_the_check():
    template = _role_stack(lambda role, s: s["data"].session_state.grant_read_data(role))
    assert tenancy.check_template(template) != []


def test_unscoped_bucket_grant_fails_the_check():
    template = _role_stack(lambda role, s: s["storage"].bucket.grant_read(role))
    assert tenancy.check_template(template) != []


def test_table_without_user_id_key_fails_the_check():
    template = {
        "Resources": {
            "Orphan": {
                "Type": "AWS::DynamoDB::Table",
                "Properties": {"KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}]},
            }
        }
    }
    assert tenancy.check_template(template) == ["Orphan: partition key is id, not user_id"]


def test_helpers_reject_wildcards_and_missing_reasons():
    app = make_app()
    stacks = build_app(app, env=ENV, nag=False)
    stack = cdk.Stack(app, "Neg", env=ENV)
    role = iam.Role(stack, "R", assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"))
    with pytest.raises(ValueError):
        iam_helpers.grant_tenant_table(role, stacks["data"].user_profile, ["dynamodb:*"])
    with pytest.raises(ValueError):
        iam_helpers.grant_service_objects(role, stacks["storage"].bucket, ["s3:GetObject"], reason=" ")
