# 01 Infrastructure: requirements

Goal: a CDK app that defines every shared AWS resource. Synth and diff only; no deploy.

1. WHEN the CDK app is synthesized, THE SYSTEM SHALL produce stacks for identity, data, storage, knowledge base and API.
2. THE SYSTEM SHALL create a Cognito user pool with OIDC and SAML identity provider support, and map the federated subject to `user_id`.
3. THE SYSTEM SHALL create DynamoDB tables `UserProfile`, `SessionState` (with GSI `user_id` + `last_active_at`) and `GradingHistory` with keys exactly as in `tech.md` 2.1.
4. THE SYSTEM SHALL create one S3 bucket for resumes, JDs and audio, with public access blocked, TLS-only access, and keys prefixed by `user_id/`.
5. THE SYSTEM SHALL encrypt DynamoDB, S3 and the Knowledge Base source with a customer-managed KMS key with rotation enabled.
6. THE SYSTEM SHALL create a Bedrock Knowledge Base whose chunk metadata supports `user_id`, `session_id`, `source_type` and `version` filters.
7. THE SYSTEM SHALL create an API Gateway REST API protected by a Cognito authorizer, and a WebSocket API for `/notifications`.
8. THE SYSTEM SHALL give each Lambda and agent role only the table, bucket prefix and key actions it needs.
9. IF a stack resource is missing a `user_id`-scoped access path, THEN a cdk-nag or unit test SHALL fail the build.
10. THE SYSTEM SHALL take the environment name and model ID from CDK context, not code.
