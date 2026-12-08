import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_s3 as s3
from constructs import Construct

from config import Config
from nag import acknowledge

from .api import STAGE


def content_security_policy(region: str, url_suffix: str) -> str:
    """What the app may load. Everything it fetches is ours or an AWS endpoint in the deploy region."""
    # A CSP wildcard is only valid as the leftmost label, so this is "<region>.<suffix>" and callers add "*.s3." in front.
    aws = f"{region}.{url_suffix}"
    return "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            # React sets the progress bar's transform as an inline style.
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data:",
            "font-src 'self'",
            # REST API (same origin through /v1), the hosted UI token endpoint, the notifications
            # socket, and the presigned S3 form for recorded answers.
            f"connect-src 'self' https://*.auth.{region}.amazoncognito.com wss://*.execute-api.{region}.{url_suffix} "
            f"https://*.s3.{url_suffix} https://*.s3.{aws}",
            # Polly prompt and feedback audio are presigned S3 links. Recordings play back from blob: URLs.
            f"media-src 'self' blob: https://*.s3.{url_suffix} https://*.s3.{aws}",
            "frame-ancestors 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "object-src 'none'",
        ]
    )


class HostingStack(cdk.Stack):
    """The web app: a private S3 bucket behind CloudFront with Origin Access Control.

    `/v1/*` is passed through to the REST API, so the app calls its API on the same origin and
    needs no CORS on API Gateway. The stack outputs everything the deploy workflow writes into
    the app's `config.json`.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: Config,
        rest_api: apigw.RestApi,
        ws_api: apigwv2.CfnApi,
        ws_stage: apigwv2.CfnStage,
        user_pool: cognito.IUserPool,
        user_pool_client: cognito.IUserPoolClient,
        user_pool_domain: cognito.UserPoolDomain,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.bucket = s3.Bucket(
            self,
            "Site",
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            versioned=False,
            # Built files only. The pipeline can always publish them again.
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )

        headers = cloudfront.ResponseHeadersPolicy(
            self,
            "SecurityHeaders",
            response_headers_policy_name=f"{cfg.prefix}-web-headers",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=content_security_policy(self.region, self.url_suffix), override=True
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True
                ),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN, override=True
                ),
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=cdk.Duration.days(365), include_subdomains=True, override=True
                ),
            ),
            custom_headers_behavior=cloudfront.ResponseCustomHeadersBehavior(
                custom_headers=[
                    # The recorder needs the microphone on this origin only.
                    cloudfront.ResponseCustomHeader(
                        header="Permissions-Policy", value="microphone=(self), camera=(), geolocation=()", override=True
                    )
                ]
            ),
        )

        api_origin = origins.HttpOrigin(
            f"{rest_api.rest_api_id}.execute-api.{self.region}.{self.url_suffix}",
            protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            origin_ssl_protocols=[cloudfront.OriginSslPolicy.TLS_V1_2],
        )

        self.distribution = cloudfront.Distribution(
            self,
            "Distribution",
            comment=f"{cfg.prefix} web app",
            default_root_object="index.html",
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(self.bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
                response_headers_policy=headers,
                compress=True,
            ),
            additional_behaviors={
                # The stage is named v1, so the path passes through unchanged.
                f"/{STAGE}/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    # Never cache API responses. AllViewerExceptHostHeader forwards Authorization,
                    # which API Gateway needs, and drops Host, which it rejects.
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    response_headers_policy=headers,
                ),
            },
        )

        web = f"https://{self.distribution.distribution_domain_name}"
        outputs = {
            "Region": self.region,
            "WebUrl": web,
            "ApiBaseUrl": f"{web}/{STAGE}",
            "WebSocketUrl": f"wss://{ws_api.ref}.execute-api.{self.region}.{self.url_suffix}/{ws_stage.stage_name}",
            "UserPoolId": user_pool.user_pool_id,
            "UserPoolClientId": user_pool_client.user_pool_client_id,
            "CognitoDomain": user_pool_domain.base_url(),
            "SiteBucketName": self.bucket.bucket_name,
            "DistributionId": self.distribution.distribution_id,
        }
        for name, value in outputs.items():
            cdk.CfnOutput(self, name, value=value)

        acknowledge(
            self.bucket,
            "AwsSolutions-S1",
            "The bucket only holds the built web app. CloudFront is the one reader; object access logs add nothing in v1.",
        )
        acknowledge(
            self.distribution,
            "AwsSolutions-CFR1",
            "No geo restriction. The app is meant for users in any country.",
        )
        acknowledge(
            self.distribution,
            "AwsSolutions-CFR2",
            "WAF is not attached in v1, same as the REST stage. Add a web ACL before a public launch.",
        )
        acknowledge(
            self.distribution,
            "AwsSolutions-CFR3",
            "Standard access logs are off in v1. The REST stage keeps its own access logs for /v1 calls.",
        )
        acknowledge(
            self.distribution,
            "AwsSolutions-CFR4",
            "The distribution uses the default *.cloudfront.net certificate, which cannot be pinned to TLS 1.2. "
            "Set a custom domain and certificate to enforce TLSv1.2_2021 for viewers.",
        )
