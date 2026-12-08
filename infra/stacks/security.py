import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from constructs import Construct

from config import Config
from nag import acknowledge

# Services the application roles may touch. Roles can be narrower, never wider.
BOUNDARY_ACTIONS = [
    "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
    "dynamodb:Query", "dynamodb:BatchGetItem", "dynamodb:BatchWriteItem",
    "s3:GetObject", "s3:PutObject", "s3:PutObjectTagging", "s3:DeleteObject", "s3:ListBucket",
    "kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt", "kms:DescribeKey",
    "bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Retrieve",
    "bedrock:ApplyGuardrail", "bedrock:StartIngestionJob", "bedrock:GetIngestionJob",
    "bedrock-agentcore:*",
    "transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob",
    "polly:SynthesizeSpeech",
    "execute-api:ManageConnections",
    "secretsmanager:GetSecretValue", "ssm:GetParameter",
    "logs:CreateLogStream", "logs:PutLogEvents", "logs:CreateLogGroup",
    "xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets",
    # AgentCore runtime execution roles (runtime permissions page).
    "logs:DescribeLogStreams", "logs:DescribeLogGroups", "logs:PutResourcePolicy", "cloudwatch:PutMetricData",
    # API handlers assume the tenant role; the indexer reads its queue and starts cleanup.
    "sts:AssumeRole", "sts:TagSession",
    "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility",
    "sqs:GetQueueAttributes", "sqs:GetQueueUrl",
    "lambda:InvokeFunction",
    # The indexer starts ProvisionSession.
    "states:StartExecution",
    # Profile deletion looks up a run, and stops the user's running work first.
    "states:DescribeExecution", "states:ListExecutions", "states:StopExecution",
    # The state machine role writes execution logs (log delivery is how Step Functions logs).
    "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
    "logs:ListLogDeliveries", "logs:DescribeResourcePolicies",
]


class SecurityStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: Config, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.key = kms.Key(
            self,
            "DataKey",
            alias=f"alias/{cfg.prefix}",
            description=f"Interview Coach ({cfg.env_name}) data key",
            enable_key_rotation=True,
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        # S3 Vectors needs its own grant on a customer key. Statement taken from
        # the S3 user guide, "Data protection and encryption in S3 Vectors".
        self.key.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowS3VectorsIndexing",
                principals=[iam.ServicePrincipal("indexing.s3vectors.amazonaws.com")],
                actions=["kms:Decrypt"],
                resources=["*"],
                conditions={
                    "ArnLike": {"aws:SourceArn": f"arn:{self.partition}:s3vectors:{self.region}:{self.account}:bucket/*"},
                    "StringEquals": {"aws:SourceAccount": self.account},
                    "ForAnyValue:StringEquals": {
                        "kms:EncryptionContextKeys": ["aws:s3vectors:arn", "aws:s3vectors:resource-id"]
                    },
                },
            )
        )

        # Step Functions execution logs are encrypted with this key.
        self.key.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowLogsEncryption",
                principals=[iam.ServicePrincipal(f"logs.{self.region}.amazonaws.com")],
                actions=["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"],
                resources=["*"],
                conditions={
                    "ArnLike": {
                        "kms:EncryptionContext:aws:logs:arn": f"arn:{self.partition}:logs:{self.region}:{self.account}:log-group:*"
                    }
                },
            )
        )
        # Ceiling for every application role. Nothing here grants access by
        # itself; it only caps what the per-role policies can allow.
        self.boundary = iam.ManagedPolicy(
            self,
            "RoleBoundary",
            managed_policy_name=f"{cfg.prefix}-role-boundary",
            statements=[
                iam.PolicyStatement(effect=iam.Effect.ALLOW, actions=BOUNDARY_ACTIONS, resources=["*"]),
                iam.PolicyStatement(
                    effect=iam.Effect.DENY,
                    actions=["iam:*", "organizations:*", "account:*"],
                    resources=["*"],
                ),
            ],
        )
        acknowledge(
            self.boundary,
            "AwsSolutions-IAM5",
            "Permissions boundary is a ceiling, not a grant. Resources are narrowed in each role's own policy.",
        )
