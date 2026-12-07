# 01 Infrastructure: tasks

- [x] 1. Scaffold `infra/` CDK app (Python), context config for env name and model ID. _Req 10_
- [x] 2. SecurityStack: KMS key with rotation, alias. _Req 5_
- [x] 3. IdentityStack: user pool, app client, OIDC/SAML provider constructs fed by config. _Req 2_
- [x] 4. DataStack: three tables, GSI, PITR, KMS. _Req 3, 5_
  - [x] 4.1 Assertions test for keys and GSI
- [x] 5. StorageStack: bucket, block public access, TLS policy, audio lifecycle. _Req 4, 5_
- [x] 6. KnowledgeStack: Knowledge Base and data source with metadata fields. _Req 6_
- [x] 7. ApiStack: REST API with Cognito authorizer, WebSocket API, connection table. _Req 7_
- [x] 8. Least-privilege role helpers (per-Lambda, per-agent). _Req 8_
- [x] 9. cdk-nag and tenancy tests; fix or justify findings. _Req 9_
- [x] 10. Run `cdk synth` and `cdk diff` only. Do not deploy.
