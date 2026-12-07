"""Web app hosting (spec 07): private bucket, CloudFront with OAC, /v1 pass-through, config outputs."""
import pytest
from aws_cdk.assertions import Match, Template

from conftest import ENV, make_app
from stacks import build_app


def test_site_bucket_is_private(templates):
    t = templates["hosting"]
    t.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }
        },
    )
    t.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)
    t.resource_count_is("AWS::CloudFront::CloudFrontOriginAccessIdentity", 0)


def test_bucket_policy_only_lets_this_distribution_read(templates):
    t = templates["hosting"]
    policies = t.find_resources("AWS::S3::BucketPolicy")
    statements = [s for p in policies.values() for s in p["Properties"]["PolicyDocument"]["Statement"]]
    reads = [s for s in statements if s.get("Effect") == "Allow"]
    assert len(reads) == 1
    assert reads[0]["Principal"] == {"Service": "cloudfront.amazonaws.com"}
    assert reads[0]["Action"] == "s3:GetObject"
    assert "AWS:SourceArn" in reads[0]["Condition"]["StringEquals"]


def test_api_behaviour_is_uncached_and_forwards_auth(templates):
    t = templates["hosting"]
    dist = next(iter(t.find_resources("AWS::CloudFront::Distribution").values()))["Properties"]["DistributionConfig"]
    (api,) = dist["CacheBehaviors"]
    assert api["PathPattern"] == "/v1/*"
    assert api["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"  # Managed-CachingDisabled
    assert api["OriginRequestPolicyId"] == "b689b0a8-53d0-40ab-baf2-68738e2966ac"  # Managed-AllViewerExceptHostHeader
    assert set(api["AllowedMethods"]) >= {"GET", "POST", "PATCH", "DELETE", "OPTIONS"}
    assert api["ViewerProtocolPolicy"] == "https-only"
    assert dist["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"
    assert dist["DefaultRootObject"] == "index.html"


def test_security_headers(templates):
    t = templates["hosting"]
    policy = next(iter(t.find_resources("AWS::CloudFront::ResponseHeadersPolicy").values()))["Properties"]
    security = policy["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"]
    assert security["FrameOptions"]["FrameOption"] == "DENY"
    assert security["StrictTransportSecurity"]["AccessControlMaxAgeSec"] == 31536000
    csp = str(security["ContentSecurityPolicy"]["ContentSecurityPolicy"])
    assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    # A wildcard is valid only as the first label of a host source, so "*.s3.*.region" would match nothing.
    for source in csp.replace(";", " ").split():
        host = source.split("://", 1)[-1]
        assert "*" not in host.split(".", 1)[-1], f"mid-host wildcard in {source}"
    assert "https://*.s3.us-east-1.amazonaws.com" in csp or "https://*.s3." in csp


@pytest.mark.parametrize(
    "name", ["Region", "WebUrl", "ApiBaseUrl", "WebSocketUrl", "UserPoolId", "UserPoolClientId", "CognitoDomain", "SiteBucketName", "DistributionId"]
)
def test_outputs_for_the_frontend_build(templates, name):
    templates["hosting"].has_output(name, {})


def test_callback_urls_default_to_localhost(templates):
    templates["identity"].has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {"CallbackURLs": ["http://localhost:5173/"], "LogoutURLs": ["http://localhost:5173/"]},
    )


def test_web_origin_adds_callback_logout_and_cors():
    app = make_app(web_origin="https://d111111abcdef8.cloudfront.net/")
    stacks = build_app(app, env=ENV, nag=False)
    Template.from_stack(stacks["identity"]).has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {
            "CallbackURLs": ["http://localhost:5173/", "https://d111111abcdef8.cloudfront.net/"],
            "LogoutURLs": ["http://localhost:5173/", "https://d111111abcdef8.cloudfront.net/"],
        },
    )
    Template.from_stack(stacks["storage"]).has_resource_properties(
        "AWS::S3::Bucket",
        {
            "CorsConfiguration": {
                "CorsRules": [
                    Match.object_like(
                        {
                            "AllowedMethods": ["POST"],
                            "AllowedOrigins": ["http://localhost:5173", "https://d111111abcdef8.cloudfront.net"],
                        }
                    )
                ]
            }
        },
    )


def test_bad_web_origin_fails():
    with pytest.raises(ValueError, match="web_origin"):
        build_app(make_app(web_origin="d111.cloudfront.net"), env=ENV, nag=False)


def test_documents_bucket_cors_is_post_only(templates):
    t = templates["storage"]
    bucket = next(
        b for b in t.find_resources("AWS::S3::Bucket").values() if "CorsConfiguration" in b["Properties"]
    )
    (rule,) = bucket["Properties"]["CorsConfiguration"]["CorsRules"]
    assert rule["AllowedMethods"] == ["POST"]
    assert rule["AllowedOrigins"] == ["http://localhost:5173"]
