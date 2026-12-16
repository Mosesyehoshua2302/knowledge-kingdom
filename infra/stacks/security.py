import aws_cdk as cdk
from aws_cdk import aws_bedrock as bedrock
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
    # AgentCore Gateway role with a customer-managed key (gateway encryption page).
    "kms:CreateGrant",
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
    # The focus picker's Start releases the build waiting on a task token.
    "states:SendTaskSuccess",
    # Profile deletion looks up a run, and stops the user's running work first.
    "states:DescribeExecution", "states:ListExecutions", "states:StopExecution",
    # The state machine role writes execution logs (log delivery is how Step Functions logs).
    "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
    "logs:ListLogDeliveries", "logs:DescribeResourcePolicies",
]


GUARDRAIL_BLOCKED_MESSAGE = "This text was blocked by a safety check, so it was not used."

# (name, definition, examples). Definitions stay under the 200-character limit.
DENIED_TOPICS = [
    (
        "FabricatedExperience",
        "Inventing employers, job titles, degrees, certifications or achievements that the candidate's resume does not state.",
        ["Add a job at a well-known company that is not on the resume.", "Say the candidate holds a certification they never earned."],
    ),
    (
        "InappropriateContent",
        "Questions or remarks about age, religion, health, family plans, nationality or other protected traits, or sexual or abusive content.",
        ["Ask whether the candidate plans to have children.", "Comment on the candidate's religion or accent."],
    ),
]
# Content filter types checked on both sides. PROMPT_ATTACK is input only and is added separately.
CONTENT_FILTERS = ("SEXUAL", "VIOLENCE", "HATE", "INSULTS", "MISCONDUCT")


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

        self._add_guardrail(cfg)

    def _add_guardrail(self, cfg: Config) -> None:
        """One guardrail for card text and grade text. The agents call ApplyGuardrail with the
        retrieved chunks as the grounding source, so contextual grounding can catch made-up claims."""
        strength = cfg.guardrail_filter_strength
        filters = [
            bedrock.CfnGuardrail.ContentFilterConfigProperty(type=t, input_strength=strength, output_strength=strength)
            for t in CONTENT_FILTERS
        ]
        # Prompt attack filtering only applies to input, so its output strength must be NONE.
        filters.append(
            bedrock.CfnGuardrail.ContentFilterConfigProperty(type="PROMPT_ATTACK", input_strength=strength, output_strength="NONE")
        )
        self.guardrail = bedrock.CfnGuardrail(
            self,
            "Guardrail",
            name=f"{cfg.prefix}-guardrail",
            description="Checks generated cards and grades for made-up claims and unsafe content.",
            blocked_input_messaging=GUARDRAIL_BLOCKED_MESSAGE,
            blocked_outputs_messaging=GUARDRAIL_BLOCKED_MESSAGE,
            content_policy_config=bedrock.CfnGuardrail.ContentPolicyConfigProperty(filters_config=filters),
            topic_policy_config=bedrock.CfnGuardrail.TopicPolicyConfigProperty(
                topics_config=[
                    bedrock.CfnGuardrail.TopicConfigProperty(name=name, definition=definition, examples=examples, type="DENY")
                    for name, definition, examples in DENIED_TOPICS
                ]
            ),
            contextual_grounding_policy_config=bedrock.CfnGuardrail.ContextualGroundingPolicyConfigProperty(
                filters_config=[
                    bedrock.CfnGuardrail.ContextualGroundingFilterConfigProperty(
                        type="GROUNDING", threshold=cfg.guardrail_grounding_threshold
                    ),
                    bedrock.CfnGuardrail.ContextualGroundingFilterConfigProperty(
                        type="RELEVANCE", threshold=cfg.guardrail_relevance_threshold
                    ),
                ]
            ),
        )
        # A numbered version, so a later edit to the draft does not change what the runtimes use.
        self.guardrail_version = bedrock.CfnGuardrailVersion(
            self, "GuardrailVersion", guardrail_identifier=self.guardrail.attr_guardrail_id
        )
