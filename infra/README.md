# Interview Coach infrastructure

CDK app (Python) for every shared AWS resource: KMS, Cognito, DynamoDB, S3, the Bedrock Knowledge Base, the API Gateway shell, and the ingestion functions from spec 02. It is synth and diff only for now. Nothing here has been deployed.

## Stacks

| Stack | What it holds |
| --- | --- |
| `interview-coach-<env>-security` | KMS key with rotation and alias, permissions boundary for app roles |
| `interview-coach-<env>-identity` | Cognito user pool, web client, Google/OIDC/SAML providers from config, hosted domain |
| `interview-coach-<env>-data` | `UserProfile`, `SessionState` (+ `user_id-last_active_at-index`), `GradingHistory` |
| `interview-coach-<env>-storage` | Documents bucket for resumes, JDs, audio and Knowledge Base chunk files. EventBridge delivery is on |
| `interview-coach-<env>-knowledge` | S3 Vectors bucket and index, Knowledge Base, S3 data source (`chunks/` only, no Bedrock chunking), model ID parameters |
| `interview-coach-<env>-api` | REST API with Cognito authorizer, WebSocket API for notifications, `Connections` table. `POST /profile/resume` and `POST /sessions` call the upload Lambdas; other routes are 501 stubs |
| `interview-coach-<env>-ingestion` | Upload event rule, queue and DLQ, indexer and cleanup Lambdas |

Stacks get resources through constructor arguments. CDK creates the cross-stack exports itself; none are named by hand.

## Configuration

Everything that changes per environment is CDK context, set in `cdk.json` or with `-c key=value`:

| Key | Meaning |
| --- | --- |
| `env_name` | Prefix for every resource name, e.g. `dev`, `prod` |
| `model_id` | Bedrock model for the agents. Written to SSM at `/interview-coach-<env>/model-id` |
| `embedding_model_id`, `embedding_dimensions` | Embedding model for the Knowledge Base (default Titan Text Embeddings v2, 1024) |
| `callback_urls`, `logout_urls` | Hosted UI redirect URLs for the web client |
| `domain_prefix` | Cognito domain prefix. Defaults to `interview-coach-<env>` |
| `google` | `{"client_id", "secret_name"}` |
| `oidc_providers` | List of `{"name", "issuer_url", "client_id", "secret_name"}`, e.g. Yahoo or an enterprise IdP |
| `saml_providers` | List of `{"name", "metadata_url"}` |

`secret_name` is a Secrets Manager secret holding the provider's client secret. Create the secret before deploying a stack that references it. Secrets never go in `cdk.json`.

With no provider configured, the client falls back to Cognito's own sign-in so the stack still synthesizes. Self sign-up stays off.

## Decisions worth knowing

**Vector store: Amazon S3 Vectors.** The spec only says "Bedrock Knowledge Bases". S3 Vectors is the simplest store Bedrock supports: no cluster or collection to size, no idle cost, and it is one CloudFormation resource pair. OpenSearch Serverless would add a collection, three security policies and a standing charge for a low-volume, per-user workload. Metadata keys are filterable by default in S3 Vectors, so `user_id`, `session_id`, `source_type` and `version` all work in query filters. `AMAZON_BEDROCK_TEXT` (the chunk text) and `chunk_id` are marked non-filterable. Confirm this choice before deploying; changing the store later means recreating the Knowledge Base.

**User id.** The Cognito `sub` is the `user_id`, including for federated users. There is no pre-token trigger in v1.

**Bucket layout.** Uploads start with the user id: `{user_id}/resume/v{n}/...`, `{user_id}/jd/{session_id}/...`, `{user_id}/audio/{session_id}/{card_id}/...`. Chunk files for the Knowledge Base go under `chunks/{user_id}/resume-v{n}/...` and `chunks/{user_id}/jd-{session_id}/...`, so the data source can include just `chunks/`. The `-` in `resume-v{n}` and `jd-{id}` keeps chunk writes from matching the upload event rule. A lifecycle rule can't match `audio/` after a variable user id, so audio expiry uses an object tag. Uploads under `*/audio/*` must send `x-amz-tagging: retention=audio-30d`; the bucket policy rejects them otherwise, and a lifecycle rule deletes tagged objects after 30 days. The presigned URL in spec 06 needs to include that tag. The bucket is not versioned, so deleting a profile really removes the files.

**Encryption.** One customer-managed key, rotation on, encrypts the tables, the documents bucket, the Knowledge Base data source and the vector bucket. The key policy grants `kms:Decrypt` to `indexing.s3vectors.amazonaws.com`, as the S3 user guide ("Data protection and encryption in S3 Vectors") requires for a customer key.

**WebSocket.** `$connect` uses IAM auth on a mock integration until the connect handler and a JWT check arrive with spec 04. Nobody can open a socket before then.

## Least privilege and tenant scope

`iam_helpers.py` is how later specs give a Lambda or agent role access:

- `grant_tenant_table` adds a `dynamodb:LeadingKeys` condition on `${aws:PrincipalTag/user_id}`.
- `grant_tenant_objects` limits object access to `{user_id}/...` and `ListBucket` to that prefix.
- `grant_service_table` and `grant_service_objects` are for system roles that need every user's data. They require a written reason.
- `grant_key` grants named actions on the one key.
- `grant_service_list` allows `ListBucket` on named prefixes for a system role, with a reason.
- `new_role` attaches the permissions boundary from the security stack.
- `new_tenant_role` creates a role that a handler role assumes per request with a `user_id` session tag. The trust policy only accepts that one tag.

Wildcard actions are rejected. The upload handlers (spec 02) use `new_tenant_role`: each request assumes it with the caller's Cognito `sub` as the tag, so IAM limits S3 and DynamoDB to that user. The indexer and cleanup roles are listed system roles in `tenancy.py`; they serve every user from S3 events.

The Knowledge Base cannot be limited by IAM per user. Isolation there comes from the `user_id` and `version` filter in the shared helper in `agents/shared/` (spec 02).

`tenancy.py` checks a synthesized template: every table is keyed by `user_id` (or has a `user_id` GSI and a listed reason), and every data statement in every policy is scoped to the caller's user id unless the role is a listed exception. The tests run it on every stack, so a new unscoped grant fails the build.

## cdk-nag

AwsSolutions checks run on every synth and fail it on any finding. Acknowledged rules, each with its reason in code:

| Rule | Where | Why |
| --- | --- | --- |
| COG2 | User pool | Sign-in is federated; MFA belongs to the upstream IdP |
| COG8 | User pool | Plus plan threat protection targets password sign-in; Essentials is enough for v1 |
| S1 | Documents bucket | No server access logs in v1; CloudTrail data events if needed |
| IAM5 | Permissions boundary | A ceiling, not a grant |
| IAM5 | Knowledge Base role | Reads every user's chunk files under `chunks/`; per-user filtering is in code |
| APIG3 | REST stage | No WAF in v1; add a web ACL before public launch |
| IAM4 | API Gateway CloudWatch role | AWS managed policy is the documented setup |
| IAM4 | Bucket notifications custom resource | CDK's own handler for turning on EventBridge delivery |
| IAM5 | Upload handler, tenant, indexer and cleanup roles | Log stream and per-user key wildcards; reasons in `stacks/ingestion.py` |
| SQS3 | Upload events DLQ | It is the dead-letter queue |
| L1 | Ingestion Lambdas | Python 3.12 is the project runtime |

## Commands

```sh
cd infra
.venv/bin/python -m pip install -r requirements.txt   # first time only
.venv/bin/python -m pytest
npx aws-cdk@latest synth
```

aws-cdk-lib 2.278 needs CDK CLI 2.1149 or newer. Older CLIs fail with a cloud assembly schema mismatch, hence `npx aws-cdk@latest`.

Synth bundles the ingestion Lambda locally (no Docker): it pip-installs `services/ingestion/requirements.txt` next to a copy of the package, so it needs network access to PyPI. Unit tests skip bundling.

Snapshots live in `tests/snapshots/`. Lambda asset hashes are masked. After an intended change, rewrite them with `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest` and review the diff.

Do not run `cdk deploy` or `cdk bootstrap` from here without agreeing it first. Stateful resources (key, pool, tables, buckets, vector store) are set to `RETAIN`, and tables and the pool have deletion protection on.
