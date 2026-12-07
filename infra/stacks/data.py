import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_kms as kms
from constructs import Construct

from config import Config

S = dynamodb.AttributeType.STRING

SESSION_HISTORY_INDEX = "user_id-last_active_at-index"


class DataStack(cdk.Stack):
    """The three state tables from tech.md 2.1. Keys must match that document."""

    def __init__(self, scope: Construct, construct_id: str, *, cfg: Config, key: kms.IKey, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        def table(logical_id: str, **props) -> dynamodb.Table:
            return dynamodb.Table(
                self,
                logical_id,
                table_name=f"{cfg.prefix}-{logical_id}",
                billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
                encryption=dynamodb.TableEncryption.CUSTOMER_MANAGED,
                encryption_key=key,
                point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                    point_in_time_recovery_enabled=True
                ),
                deletion_protection=True,
                removal_policy=cdk.RemovalPolicy.RETAIN,
                **props,
            )

        self.user_profile = table("UserProfile", partition_key=dynamodb.Attribute(name="user_id", type=S))

        self.session_state = table(
            "SessionState",
            partition_key=dynamodb.Attribute(name="user_id", type=S),
            sort_key=dynamodb.Attribute(name="session_id", type=S),
        )
        # Session history list, newest first.
        self.session_state.add_global_secondary_index(
            index_name=SESSION_HISTORY_INDEX,
            partition_key=dynamodb.Attribute(name="user_id", type=S),
            sort_key=dynamodb.Attribute(name="last_active_at", type=S),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        self.grading_history = table(
            "GradingHistory",
            partition_key=dynamodb.Attribute(name="user_id", type=S),
            sort_key=dynamodb.Attribute(name="graded_at", type=S),
        )
