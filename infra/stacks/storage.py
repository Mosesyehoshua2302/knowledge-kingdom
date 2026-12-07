import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from constructs import Construct

from config import Config
from nag import acknowledge

AUDIO_TAG_KEY = "retention"
AUDIO_TAG_VALUE = "audio-30d"
AUDIO_RETENTION_DAYS = 30


class StorageStack(cdk.Stack):
    """One bucket for resumes, JDs, audio and KB chunk files. Every key carries the user id.

    Layout: `{user_id}/resume/...`, `{user_id}/jd/{session_id}/...`,
    `{user_id}/audio/{session_id}/{card_id}/...`. Chunk files written by
    ingestion for the Knowledge Base sit under `chunks/{user_id}/...`.

    A lifecycle prefix cannot match the `audio/` segment after a user id, so
    audio expiry is tag based. Uploads under `*/audio/*` must carry the tag
    `retention=audio-30d` or the bucket policy rejects them.
    """

    def __init__(self, scope: Construct, construct_id: str, *, cfg: Config, key: kms.IKey, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.bucket = s3.Bucket(
            self,
            "Documents",
            encryption=s3.BucketEncryption.KMS,
            encryption_key=key,
            bucket_key_enabled=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            # No versioning: deleting a profile must remove the files, and
            # index versions are separate keys managed by ingestion.
            versioned=False,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            # Uploads start indexing through an EventBridge rule (IngestionStack).
            event_bridge_enabled=True,
            removal_policy=cdk.RemovalPolicy.RETAIN,
            # The browser posts recorded answers straight to a presigned S3 form, so the web
            # app's origins may POST here. The form's signed policy still decides what is accepted.
            cors=[
                s3.CorsRule(
                    allowed_methods=[s3.HttpMethods.POST],
                    allowed_origins=cfg.browser_origins,
                    allowed_headers=["*"],
                    max_age=3000,
                )
            ]
            if cfg.browser_origins
            else None,
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expire-audio",
                    enabled=True,
                    expiration=cdk.Duration.days(AUDIO_RETENTION_DAYS),
                    tag_filters={AUDIO_TAG_KEY: AUDIO_TAG_VALUE},
                ),
                s3.LifecycleRule(
                    id="abort-incomplete-uploads",
                    enabled=True,
                    abort_incomplete_multipart_upload_after=cdk.Duration.days(1),
                ),
            ],
        )

        self.bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="DenyUntaggedAudio",
                effect=iam.Effect.DENY,
                principals=[iam.AnyPrincipal()],
                actions=["s3:PutObject"],
                resources=[self.bucket.arn_for_objects("*/audio/*")],
                conditions={"StringNotEquals": {f"s3:RequestObjectTag/{AUDIO_TAG_KEY}": AUDIO_TAG_VALUE}},
            )
        )

        # event_bridge_enabled adds CDK's bucket-notifications custom resource.
        for child in self.node.children:
            if child.node.id.startswith("BucketNotificationsHandler"):
                acknowledge(
                    child,
                    "AwsSolutions-IAM4",
                    "CDK's bucket-notifications custom resource uses AWSLambdaBasicExecutionRole. It only turns on EventBridge delivery at deploy time.",
                )
        acknowledge(
            self.bucket,
            "AwsSolutions-S1",
            "Server access logs are not needed in v1. Object-level activity can be added through CloudTrail data events if required.",
        )
