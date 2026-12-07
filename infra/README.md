# Interview Coach infrastructure

CDK app (Python) for every shared AWS resource: KMS, Cognito, DynamoDB, S3, the Bedrock Knowledge Base, the API Gateway shell, and the ingestion functions from spec 02. It is synth and diff only for now. Nothing here has been deployed.

## Stacks

| Stack                                | What it holds                                                                                                                                                                                                                                                                                    |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `interview-coach-<env>-security`     | KMS key with rotation and alias, permissions boundary for app roles                                                                                                                                                                                                                              |
| `interview-coach-<env>-identity`     | Cognito user pool, web client, Google/OIDC/SAML providers from config, hosted domain                                                                                                                                                                                                             |
| `interview-coach-<env>-data`         | `UserProfile`, `SessionState` (+ `user_id-last_active_at-index`), `GradingHistory`                                                                                                                                                                                                               |
| `interview-coach-<env>-storage`      | Documents bucket for resumes, JDs, audio and Knowledge Base chunk files. EventBridge delivery is on                                                                                                                                                                                              |
| `interview-coach-<env>-knowledge`    | S3 Vectors bucket and index, Knowledge Base, S3 data source (`chunks/` only, no Bedrock chunking), model ID parameters                                                                                                                                                                           |
| `interview-coach-<env>-agents`       | One AgentCore Runtime per agent (Profiler, Router), each with its own execution role and tenant role                                                                                                                                                                                             |
| `interview-coach-<env>-api`          | REST API with Cognito authorizer, WebSocket API for notifications, `Connections` table. `POST /profile/resume`, `POST /sessions` and `PATCH /sessions/{id}` call Lambdas; other routes are 501 stubs. The WebSocket `$connect` route checks the Cognito token (`?token=`) in a Lambda authorizer |
| `interview-coach-<env>-provisioning` | `ProvisionSession` state machine and its three Lambdas (`invoke_agent`, `mark_tab`, `write_tab`)                                                                                                                                                                                                 |
| `interview-coach-<env>-voice`        | `EvaluateAnswer` state machine, its step Lambdas and the audio upload rule (spec 06)                                                                                                                                                                                                             |
| `interview-coach-<env>-ingestion`    | Upload event rule, queue and DLQ, indexer and cleanup Lambdas. The indexer starts `ProvisionSession` once a JD is indexed                                                                                                                                                                        |

Stacks get resources through constructor arguments. CDK creates the cross-stack exports itself; none are named by hand.

## Configuration

Everything that changes per environment is CDK context, set in `cdk.json` or with `-c key=value`:

| Key                                          | Meaning                                                                                       |
| -------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `env_name`                                   | Prefix for every resource name, e.g. `dev`, `prod`                                            |
| `model_id`                                   | Bedrock model for the agents. Written to SSM at `/interview-coach-<env>/model-id`             |
| `embedding_model_id`, `embedding_dimensions` | Embedding model for the Knowledge Base (default Titan Text Embeddings v2, 1024)               |
| `callback_urls`, `logout_urls`               | Hosted UI redirect URLs for the web client                                                    |
| `domain_prefix`                              | Cognito domain prefix. Defaults to `interview-coach-<env>`                                    |
| `google`                                     | `{"client_id", "secret_name"}`                                                                |
| `oidc_providers`                             | List of `{"name", "issuer_url", "client_id", "secret_name"}`, e.g. Yahoo or an enterprise IdP |
| `saml_providers`                             | List of `{"name", "metadata_url"}`                                                            |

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

| Rule  | Where                                               | Why                                                                                                                  |
| ----- | --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| COG2  | User pool                                           | Sign-in is federated; MFA belongs to the upstream IdP                                                                |
| COG8  | User pool                                           | Plus plan threat protection targets password sign-in; Essentials is enough for v1                                    |
| S1    | Documents bucket                                    | No server access logs in v1; CloudTrail data events if needed                                                        |
| IAM5  | Permissions boundary                                | A ceiling, not a grant                                                                                               |
| IAM5  | Knowledge Base role                                 | Reads every user's chunk files under `chunks/`; per-user filtering is in code                                        |
| APIG3 | REST stage                                          | No WAF in v1; add a web ACL before public launch                                                                     |
| IAM4  | API Gateway CloudWatch role                         | AWS managed policy is the documented setup                                                                           |
| IAM4  | Bucket notifications custom resource                | CDK's own handler for turning on EventBridge delivery                                                                |
| IAM5  | Upload handler, tenant, indexer and cleanup roles   | Log stream and per-user key wildcards; reasons in `stacks/ingestion.py`                                              |
| SQS3  | Upload events DLQ                                   | It is the dead-letter queue                                                                                          |
| L1    | Ingestion and provisioning Lambdas                  | Python 3.12 is the project runtime                                                                                   |
| IAM5  | Agent runtime, provisioning and state machine roles | Log, X-Ray and connection-id wildcards the services need; reasons in `stacks/agents.py` and `stacks/provisioning.py` |
| APIG4 | WebSocket `$disconnect` route                       | API Gateway does not allow an authorizer there; the socket already passed `$connect`                                 |

## Agents and provisioning (spec 04)

**Artifact: code zip, not container.** `AWS::BedrockAgentCore::Runtime` takes either a container image or a zip in S3 (`codeConfiguration`). A container needs a Docker build, an ECR repository and a push before the runtime can be created, which does not fit a single `cdk deploy`. A zip is a normal CDK asset in the bootstrap bucket. Trade-off: with a zip, AgentCore picks the OS and patches the runtime, and we have no control over either. That is fine for v1. Source: the AgentCore direct code deployment docs and the `CodeConfiguration` page of the CloudFormation reference.

**Bundling.** `bundling.py` builds each zip without Docker. It runs `pip install --only-binary=:all:` for `manylinux2014_aarch64` / `manylinux_2_28_aarch64` and Python 3.12, copies `agents/shared` and `agents/<name>`, and writes a `main.py` at the zip root that calls `build_app().run()`. It needs PyPI access at synth time. The provisioning Lambdas use the same bundler. A dependency without an arm64 wheel fails the synth, which is intended.

**Roles.** Each runtime has an execution role (trust limited to AgentCore in this account, the statements from the AgentCore runtime permissions page, nothing else) and a tenant role for `SessionState`. Agent code assumes the tenant role with a `user_id` session tag before it touches a table, so the `user_id` scope is enforced by IAM. The provisioning Lambdas work for any user and use `ProvisionRole`, which is a listed exception in `tenancy.py`. Their `user_id` comes from the state-machine input, never from a model.

**Adding a specialist.**

1. Create `agents/<name>/` with `agent.py` (`handler` and `build_app`) and `requirements.txt`.
2. Add one `AgentSpec` to `AGENTS` in `stacks/agents.py`. The runtime, roles and tests (which are parametrized over `AGENTS`) follow.
3. Make sure the name matches the `SPECIALISTS` map in `stacks/provisioning.py` (`technical`, `behavioral`, `experience_auditor`, `company_researcher`). The runtime ARN map reaches `invoke_agent` through `AGENT_RUNTIME_ARNS`.

**Stubs are not deployed.** `agents/stubs/` exists for local runs and tests (including the state-machine tests). The Experience Auditor is real since spec 05; Technical, Behavioral and Company Researcher arrive with spec 08.

**What a deploy does today.** The Profiler, the Router and the Experience Auditor are deployed. The Experience Auditor reads its model id from `EXPERIENCE_MODEL_ID` (same `model_id` context value as the Profiler), can call `bedrock:Retrieve` on the Knowledge Base, and has only `dynamodb:GetItem` on its own `SessionState` rows; `WriteTab` stores its cards. When `invoke_agent` finds no runtime for a specialist it raises `AgentNotDeployed`, the branch `Catch` fires and only that tab becomes `failed`, with a `tab_failed` notification. So a provisioned session today has a ready Experience tab and three failed tabs.

**Starting provisioning from the indexer (`provision_on_index`).** Off in the committed `cdk.json`, so an indexed JD does not start `ProvisionSession` and nobody sees three (or four) failed tabs before the specialists exist. Off means the indexer gets no `PROVISION_STATE_MACHINE_ARN` and no `states:StartExecution` grant. The provisioning stack exports the state machine ARN either way, so flipping the flag never removes an export the ingestion stack still uses. To turn it on:

- for one deploy or diff: `npx aws-cdk@latest deploy --all -c provision_on_index=true` (or `synth`/`diff` with the same flag);
- for good: set `"provision_on_index": true` in `cdk.json` and merge, and the deploy workflow picks it up.

**Re-runs and retry.** The first state, `PlanTabs`, moves each missing, `provisioning` or `failed` tab to `provisioning` and skips tabs that are `ready` or further on, so running the machine again adds no cards. It runs the Profiler only when the session has no `gap_analysis`. A failed mark never overwrites a ready tab. The execution input may carry `tabs: [...]` to build only those tabs. `services/provisioning/retry.py` has `retry_tab(user_id, session_id, tab)`, which checks the tab is `failed` and starts such an execution (a Company retry also takes a failed Behavioral). It is an internal function: `tech.md` 2.4 has no retry route, so a public one such as `POST /sessions/{id}/tabs/{tab}/retry` needs approval before the frontend uses it, and its Lambda will need `states:StartExecution` on this machine.

**State machine.** `PlanTabs`, then `Profile` when needed, then a `Parallel` with three branches: Company followed by Behavioral, Technical, and Experience. Each tab is a choice on the plan, then `Assign` (the Router builds the brief from state), the specialist, then `WriteTab`. Every task has a `Catch` and a timeout. Retry is two attempts with backoff on throttling, Lambda service errors and `States.Timeout` only. A failing branch marks its own tab (and for Company, Behavioral) `failed` and ends, so the other branches finish. If the Profiler fails, all four tabs are marked `failed` and the run fails. Execution logs are at level ALL in a KMS-encrypted log group and tracing is on. The ASL is tested by running the synthesized definition in `tests/asl_runner.py` against stub specialists and moto.

**Not tested against AWS.**

- Creating the runtimes. Whether AgentCore reads the code zip with the caller's credentials or needs an S3 read grant on the role is not stated in the docs I found.
- The resource form of the `bedrock-agentcore:InvokeAgentRuntime` grant (`runtime/<id>` and `runtime/<id>/runtime-endpoint/*`).
- The deploy role's permissions for `bedrock-agentcore:*` and `iam:PassRole` on the execution roles.
- The WebSocket authorizer against a real Cognito pool (tests use a local RSA key), and the Lambda's internet access to fetch the JWKS.
- The `ProvisionSession` run on the real service (retry timing, log delivery, the KMS grant for the log group).

## Voice answer loop (spec 06)

The `interview-coach-<env>-voice` stack holds `EvaluateAnswer` and its step Lambdas. The API-facing functions (`submit_answer`, `request_hint`, `list_cards`, `delete_audio`) live in the API stack as `VoiceApi`, each with its own handler role and tenant role.

**Upload.** `POST /sessions/{id}/cards/{card_id}/answer` takes `{content_type, size_bytes, duration_seconds, attempt_id?}` and returns a presigned S3 POST form for `{user_id}/audio/{session_id}/{card_id}/{attempt_id}.{webm|wav}`. The form's policy fixes the key, the content type, a 1 byte to 10 MB `content-length-range` and the `retention=audio-30d` tag, so the bucket policy accepts it and the lifecycle rule removes it after 30 days. The client posts the file to that form, and the upload is the submit.

**Flow.** An EventBridge rule on `Object Created` for `*/audio/*/*/*` starts one execution per upload. `ParseUpload` accepts only a key that matches an attempt waiting for upload, and claims it with a conditional write, so a repeated event does nothing. Then `StartTranscription` (en-US, output to `{user_id}/transcripts/...` encrypted with the data key), a 5 second `Wait` and `CheckTranscription` loop (gives up after 120 polls), `FetchTranscript` (stores the text on the attempt and deletes the output file), `LoadCard`, `Evaluate` (the provisioning stack's `invoke_agent` with `action: evaluate`), `ApplyResult` and `NotifyResult`. Transcription problems go to `FailTranscription`, evaluation problems (including `AgentNotDeployed` for the specialists that are not deployed yet) to `FailEvaluation`. Both record the attempt, leave the card `in_progress` and send `evaluation_failed`. Execution data is kept out of the logs because it holds transcripts.

**Polling, not Transcribe events.** Transcribe does publish `Transcribe Job State Change` events, but the Transcribe guide says EventBridge events are emitted on a best-effort basis, and waiting on one would need a task token store or a second state machine. A short polling loop is simpler, has a hard upper bound and is easy to test with the ASL runner.

**Not tested against AWS.** Presigned POST with the `tagging` field against the `DenyUntaggedAudio` policy; Transcribe reading SSE-KMS audio and writing KMS-encrypted output with the caller's role (including any write-check file it puts in the output location); Polly neural voices in the deploy region; the cross-stack `invoke_agent` reference.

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
