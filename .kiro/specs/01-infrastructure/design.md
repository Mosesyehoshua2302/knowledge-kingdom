# 01 Infrastructure: design

## Stacks (`infra/`)

| Stack | Contents |
| --- | --- |
| `SecurityStack` | KMS key and alias, shared IAM boundary |
| `IdentityStack` | Cognito user pool, app client, IdP placeholders (Google, SAML), domain |
| `DataStack` | `UserProfile`, `SessionState`, `GradingHistory`; point-in-time recovery on |
| `StorageStack` | Documents bucket; lifecycle expires `audio/` objects after 30 days |
| `KnowledgeStack` | Bedrock Knowledge Base, S3 data source, chunking config |
| `ApiStack` | REST API, WebSocket API, Cognito authorizer, connection table for WebSocket IDs |

Stacks pass resources through constructor props. No cross-stack exports by name.

## Key decisions

- Access control is by `user_id` prefix (`s3:prefix`, DynamoDB `LeadingKeys` condition) where IAM can express it. Where it cannot (Knowledge Base queries), code enforces the filter in one shared helper in `agents/shared/`.
- The Cognito `sub` claim (or federated `identities` subject) becomes `user_id`. A pre-token-generation trigger is not needed in v1.
- WebSocket connections are stored in a small DynamoDB table (`connection_id`, `user_id`, TTL).
- IdP client IDs and secrets come from Secrets Manager or SSM, never from code.

## Testing

- Snapshot tests per stack (`aws_cdk.assertions`).
- cdk-nag AwsSolutions checks with documented suppressions.
- A test that every table has KMS encryption and PITR, and the bucket blocks public access.
