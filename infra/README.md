# Interview Coach infrastructure

CDK app (Python) for every shared AWS resource: KMS, Cognito, DynamoDB, S3, the Bedrock Knowledge Base, the API Gateway shell, and the ingestion functions from spec 02. It is synth and diff only for now. Nothing here has been deployed.

## Stacks

| Stack                                | What it holds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `interview-coach-<env>-security`     | KMS key with rotation and alias, permissions boundary for app roles                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `interview-coach-<env>-identity`     | Cognito user pool, web client, Google/OIDC/SAML providers from config, hosted domain                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `interview-coach-<env>-data`         | `UserProfile`, `SessionState` (+ `user_id-last_active_at-index`), `GradingHistory`                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `interview-coach-<env>-storage`      | Documents bucket for resumes, JDs, audio and Knowledge Base chunk files. EventBridge delivery is on                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `interview-coach-<env>-knowledge`    | S3 Vectors bucket and index, Knowledge Base, S3 data source (`chunks/` only, no Bedrock chunking), model ID parameters                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `interview-coach-<env>-tools`        | AgentCore Gateway (IAM auth, MCP) with one Lambda target, `web-search`, backed by Tavily. The Tavily key secret is created empty. Nothing calls the gateway until `AgentsStack` is wired to it                                                                                                                                                                                                                                                                                                                                                        |
| `interview-coach-<env>-agents`       | One AgentCore Runtime per agent (Profiler, Router, the four specialists and Grading), each with its own execution role and tenant role                                                                                                                                                                                                                                                                                                                                                                                                                |
| `interview-coach-<env>-api`          | REST API with Cognito authorizer, WebSocket API for notifications, `Connections` table. `POST /profile/resume`, `POST /sessions`, `PATCH /sessions/{id}`, `GET /sessions/{id}/focus`, the card, answer and hint routes, `POST /sessions/{id}/tabs/{tab}/retry`, `POST /sessions/{id}/tabs/{tab}/submit`, `POST /sessions/{id}/grade`, `GET /sessions/{id}/grades`, `DELETE /profile` and `DELETE /sessions/{id}` call Lambdas; other routes are 501 stubs. The WebSocket `$connect` route checks the Cognito token (`?token=`) in a Lambda authorizer |
| `interview-coach-<env>-provisioning` | `ProvisionSession` state machine and its step Lambdas (`invoke_agent`, `mark_tab`, `write_tab`, plus the focus and batch steps from spec 10)                                                                                                                                                                                                                                                                                                                                                                                                          |
| `interview-coach-<env>-voice`        | `EvaluateAnswer` state machine, its step Lambdas and the audio upload rule (spec 06)                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `interview-coach-<env>-grading`      | `GradeSession` state machine and its `write_grade` and `fail_grade` Lambdas (spec 08)                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `interview-coach-<env>-deletion`     | `DeleteProfile` and `DeleteSession` state machines and their step Lambdas, run by `DELETE /profile` and `DELETE /sessions/{id}`.                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `interview-coach-<env>-ingestion`    | Upload event rule, queue and DLQ, indexer and cleanup Lambdas. The indexer starts `ProvisionSession` once a JD is indexed                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `interview-coach-<env>-hosting`      | Web app (spec 07): private S3 bucket, CloudFront with Origin Access Control, `/v1/*` passed through to the REST API, security headers, and the outputs the deploy workflow writes into `config.json`                                                                                                                                                                                                                                                                                                                                                  |

Stacks get resources through constructor arguments. CDK creates the cross-stack exports itself; none are named by hand.

## Configuration

Everything that changes per environment is CDK context, set in `cdk.json` or with `-c key=value`:

| Key                                          | Meaning                                                                                                                                                                                                                                                                                        |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `env_name`                                   | Prefix for every resource name, e.g. `dev`, `prod`                                                                                                                                                                                                                                             |
| `model_id`                                   | Bedrock model for the agents. Written to SSM at `/interview-coach-<env>/model-id`                                                                                                                                                                                                              |
| `embedding_model_id`, `embedding_dimensions` | Embedding model for the Knowledge Base (default Titan Text Embeddings v2, 1024)                                                                                                                                                                                                                |
| `callback_urls`, `logout_urls`               | Hosted UI redirect URLs for the web client                                                                                                                                                                                                                                                     |
| `domain_prefix`                              | Cognito domain prefix. Defaults to `interview-coach-<env>`                                                                                                                                                                                                                                     |
| `google`                                     | `{"client_id", "secret_name"}`                                                                                                                                                                                                                                                                 |
| `oidc_providers`                             | List of `{"name", "issuer_url", "client_id", "secret_name"}`, e.g. Yahoo or an enterprise IdP                                                                                                                                                                                                  |
| `saml_providers`                             | List of `{"name", "metadata_url"}`                                                                                                                                                                                                                                                             |
| `web_origin`                                 | Where the web app is served, e.g. `https://d111111abcdef8.cloudfront.net`. Empty by default                                                                                                                                                                                                    |
| `technical_validation`                       | `false` by default. Turns on the Technical card validation step. Leave it off until the Tavily key is in the secret                                                                                                                                                                            |
| `search_concurrency`                         | Reserved concurrency of the web search Lambda. Default 0 reserves none. Lambda needs 10 executions left unreserved in the account, so a new account with the default limit of 10 cannot reserve any (the first tools deploy failed on this). Raise the account quota before setting it above 0 |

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
| S1    | Web app bucket                                      | Holds the built app only; CloudFront is the one reader                                                               |
| CFR1  | Web distribution                                    | No geo restriction; the app is for users anywhere                                                                    |
| CFR2  | Web distribution                                    | No WAF in v1, same as the REST stage                                                                                 |
| CFR3  | Web distribution                                    | No standard access logs in v1; `/v1` calls are in the REST stage's access logs                                       |
| CFR4  | Web distribution                                    | The default `*.cloudfront.net` certificate cannot be pinned to TLS 1.2; add a custom domain and certificate          |

## Agents and provisioning (spec 04)

**Artifact: code zip, not container.** `AWS::BedrockAgentCore::Runtime` takes either a container image or a zip in S3 (`codeConfiguration`). A container needs a Docker build, an ECR repository and a push before the runtime can be created, which does not fit a single `cdk deploy`. A zip is a normal CDK asset in the bootstrap bucket. Trade-off: with a zip, AgentCore picks the OS and patches the runtime, and we have no control over either. That is fine for v1. Source: the AgentCore direct code deployment docs and the `CodeConfiguration` page of the CloudFormation reference.

**Bundling.** `bundling.py` builds each zip without Docker. It runs `pip install --only-binary=:all:` for `manylinux2014_aarch64` / `manylinux_2_28_aarch64` and Python 3.12, copies `agents/shared` and `agents/<name>`, and writes a `main.py` at the zip root that calls `build_app().run()`. It needs PyPI access at synth time. The provisioning Lambdas use the same bundler. A dependency without an arm64 wheel fails the synth, which is intended.

**Roles.** Each runtime has an execution role (trust limited to AgentCore in this account, the statements from the AgentCore runtime permissions page, nothing else) and a tenant role for `SessionState`. Agent code assumes the tenant role with a `user_id` session tag before it touches a table, so the `user_id` scope is enforced by IAM. The provisioning Lambdas work for any user and use `ProvisionRole`, which is a listed exception in `tenancy.py`. Their `user_id` comes from the state-machine input, never from a model.

**Adding a specialist.**

1. Create `agents/<name>/` with `agent.py` (`handler` and `build_app`) and `requirements.txt`.
2. Add one `AgentSpec` to `AGENTS` in `stacks/agents.py`. The runtime, roles and tests (which are parametrized over `AGENTS`) follow.
3. Make sure the name matches the `SPECIALISTS` map in `stacks/provisioning.py` (`technical`, `behavioral`, `experience_auditor`, `company_researcher`). The runtime ARN map reaches `invoke_agent` through `AGENT_RUNTIME_ARNS`.

**Stubs are not deployed.** `agents/stubs/` exists for local runs and tests (including the state-machine tests). The Experience Auditor is real since spec 05, and Technical, Behavioral and Company Researcher since spec 08.

**What a deploy does today.** The Profiler, the Router, all four specialists and the Grading Agent are deployed:

| Agent                | Model id env          | Knowledge Base | `SessionState` (tenant role)             |
| -------------------- | --------------------- | -------------- | ---------------------------------------- |
| `profiler`           | `PROFILER_MODEL_ID`   | Retrieve       | GetItem, UpdateItem                      |
| `router`             | none                  | none           | GetItem, UpdateItem                      |
| `experience_auditor` | `EXPERIENCE_MODEL_ID` | Retrieve       | GetItem                                  |
| `technical`          | `TECHNICAL_MODEL_ID`  | Retrieve       | GetItem                                  |
| `behavioral`         | `BEHAVIORAL_MODEL_ID` | Retrieve       | GetItem                                  |
| `company_researcher` | `COMPANY_MODEL_ID`    | Retrieve       | GetItem                                  |
| `grading`            | `GRADING_MODEL_ID`    | none           | GetItem (plus Query on `GradingHistory`) |

The Grading Agent has no Retrieve and no write grants. It reads the session row and queries the user's own `GradingHistory` rows (env `GRADING_TABLE`) through its tenant role, and the `WriteGrade` step stores the grade. Every model env holds the same `model_id` context value. The specialists write nothing themselves: `WriteTab` stores their cards and, for Company, the brief after checking it against `company_brief.schema.json`. The Company Researcher has no web search in v1 (null provider), so its news items are always `unknown`. The date on a fact taken from the JD is the day it was retrieved for the brief, not the day the company stated it. A failed tab marks only itself `failed` (with a `tab_failed` notification) and its branch goes on, so when Company fails, Behavioral still runs on the competencies with `company_brief_missing`. If `invoke_agent` finds no runtime for a specialist it raises `AgentNotDeployed` and that tab fails the same way.

**Starting provisioning from the indexer (`provision_on_index`).** On by default in the committed `cdk.json`. When an indexed JD finds a resume index, the indexer starts `ProvisionSession` for the session, and when a resume version finishes it starts the sessions that were waiting for one (a session with no resume index takes that version, one that already has an index keeps it). The indexer gets `PROVISION_STATE_MACHINE_ARN` and `states:StartExecution` on the machine, and the ingestion stack imports the machine ARN from the provisioning stack. The execution is named after the session, so a second start is a no-op. It was off until the four specialists were deployed, and a session created while it was off never started provisioning and showed the loading text forever. To turn it off:

- for one deploy or diff: `npx aws-cdk@latest deploy --all -c provision_on_index=false` (or `synth`/`diff` with the same flag);
- for good: set `"provision_on_index": false` in `cdk.json` and merge, and the deploy workflow picks it up. With it off the indexer gets no ARN and no grant, so nothing starts `ProvisionSession` from an upload.

**Re-runs and retry.** The first state, `PlanTabs`, moves each missing, `provisioning` or `failed` tab to `provisioning` and skips tabs that are `ready` or further on, so running the machine again adds no cards. It runs the Profiler only when the session has no `gap_analysis`. A failed mark never overwrites a ready tab. The execution input may carry `tabs: [...]` to build only those tabs. `services/provisioning/retry.py` has `retry_tab(user_id, session_id, tab)`, which checks the tab is `failed` or stalled and starts such an execution (a Company retry also takes a failed or stalled Behavioral). A tab is stalled when its status is unset or `provisioning`, the session's JD index is `ready`, its last progress update (or the session's last activity when it has none) is more than 360 seconds old, and the session's own execution (named with the session id, nothing else) is not `RUNNING`; this check calls `states:DescribeExecution`. `POST /sessions/{id}/tabs/{tab}/retry` calls it. The handler (`retry_tab_route`, in the API stack as `RetryTabFn`) takes the user from the Cognito claims and the session and tab from the path, reads no body, and returns `202 {session_id, tabs, status: "provisioning"}`. An unknown tab, a missing session and another user's session are 404, and a tab that is neither failed nor stalled is 409. A second retry in the same second as the first gets the same execution name, and the `ExecutionAlreadyExists` that Step Functions returns is the same 409. Its role may call `states:StartExecution` on `<prefix>-ProvisionSession` and `states:DescribeExecution` on that machine's executions only. The ARN is built from that fixed name, so the API stack needs no import from the provisioning stack.
**Progress.** Each tab being built has `tab_progress.<tab> = {percent, step, updated_at}` in the session row, written by `ReportProgress` states (`services/provisioning/progress.py` holds the stages): 0% Getting started (`PlanTabs`), 20% Planning your questions (or Waiting for the company brief, on Behavioral while Company is built), 30% Company brief ready (Behavioral only), 45% Writing your questions, 85% Checking your questions, 100% Ready (`WriteTab`). Writes are conditional: the tab must still be `provisioning` and the percent only goes up. A progress step never fails the execution. `GET /sessions/{id}/tabs/{tab}/cards` returns it as `progress` while the tab is not ready, and each write is sent as a `tab_progress` WebSocket event.

**State machine.** Since spec 10 the shape is the one in "Focus topics and card count" below: `PlanTabs`, `Profile` when needed, `BuildTopics`, a first `Parallel` where Company builds while the other three wait for the user's focus pick, `ReleaseFocus`, then a second `Parallel` for Behavioral, Technical and Experience. Before spec 10 it was `PlanTabs`, then `Profile` when needed, then a `Parallel` with three branches: Company followed by Behavioral, Technical, and Experience. Each tab is a choice on the plan, then `Assign` (the Router builds the brief from state), the specialist, then `WriteTab`. Every task has a `Catch` and a timeout. Retry is two attempts with backoff on throttling, Lambda service errors and `States.Timeout` only. A failing branch marks its own tab (and for Company, Behavioral) `failed` and ends, so the other branches finish. If the Profiler fails, all four tabs are marked `failed` and the run fails. Execution logs are at level ALL in a KMS-encrypted log group and tracing is on. The ASL is tested by running the synthesized definition in `tests/asl_runner.py` against stub specialists and moto.

**Not tested against AWS.**

- Creating the runtimes. Whether AgentCore reads the code zip with the caller's credentials or needs an S3 read grant on the role is not stated in the docs I found.
- The resource form of the `bedrock-agentcore:InvokeAgentRuntime` grant (`runtime/<id>` and `runtime/<id>/runtime-endpoint/*`).
- The deploy role's permissions for `bedrock-agentcore:*` and `iam:PassRole` on the execution roles.
- The WebSocket authorizer against a real Cognito pool (tests use a local RSA key), and the Lambda's internet access to fetch the JWKS.
- The `ProvisionSession` run on the real service (retry timing, log delivery, the KMS grant for the log group).

## Voice answer loop (spec 06)

The `interview-coach-<env>-voice` stack holds `EvaluateAnswer` and its step Lambdas. The API-facing functions (`submit_answer`, `request_hint`, `submit_tab`, `list_cards`, `delete_audio`) live in the API stack as `VoiceApi`, each with its own handler role and tenant role.

**Re-recording and tab submit.** Until a tab is submitted, any card in it takes a new answer, including one that is already cleared or failed. A card whose follow-up exists still returns 409 (the user answers the follow-up). `ApplyResult` applies every evaluated attempt, and the newest applied one is the one that counts (`views.newest_applied`, and `scoring.latest_applied` for grades). Only the first applied attempt for a card moves the tab's `streak` and `difficulty`; a re-answer changes only the card status and topic coverage, and never adds a follow-up card (a `follow_up` outcome there counts as not cleared). The main write's condition checks that the card still has the status that was read, so two attempts racing on one card cannot both count as the first. `POST /sessions/{id}/tabs/{tab}/submit` (`submit_tab`, `SubmitTabFn`, tenant role with `GetItem` and `UpdateItem` on the user's own rows) reads no body. It needs at least one answered card (409 otherwise), sets `tab_status.<tab> = submitted` only from `ready`, `in_progress` or `complete`, and returns `200 {session_id, tab, score, answered, skipped, feedback[]}`. The score comes from `agents/shared/scoring.py` (moved from `agents/grading/` so the voice bundle carries it; the old module re-exports it) over the tab's answered cards only. A repeat submit returns the same 200, and an unknown tab or another user's session is 404. After submit, answers and hints on that tab return 409 before any write, the hint write's condition refuses a submitted tab, and `ApplyResult` checks it both on the read and in its conditional write, so an evaluation that finishes later marks its attempt `superseded` and changes nothing. In Grill mode the cards route and the submit response show a submitted tab's outcomes, scores and feedback, but never the criteria (the answer key); other tabs stay private. `GradeSession` is unchanged and still grades every answered card in the session.

**Upload.** `POST /sessions/{id}/cards/{card_id}/answer` takes `{content_type, size_bytes, duration_seconds, attempt_id?}` and returns a presigned S3 POST form for `{user_id}/audio/{session_id}/{card_id}/{attempt_id}.{webm|wav}`. The form's policy fixes the key, the content type, a 1 byte to 10 MB `content-length-range` and the `retention=audio-30d` tag, so the bucket policy accepts it and the lifecycle rule removes it after 30 days. The client posts the file to that form, and the upload is the submit.

**Flow.** An EventBridge rule on `Object Created` for keys ending in `.webm` or `.wav` starts one execution per upload (see "S3 event rules" for why it has no wildcard). `ParseUpload` accepts only a key that matches an attempt waiting for upload, and claims it with a conditional write, so a repeated event does nothing. Then `StartTranscription` (en-US, output to `{user_id}/transcripts/...` encrypted with the data key), a 5 second `Wait` and `CheckTranscription` loop (gives up after 120 polls), `FetchTranscript` (stores the text on the attempt and deletes the output file), `LoadCard`, `Evaluate` (the provisioning stack's `invoke_agent` with `action: evaluate`), `ApplyResult` and `NotifyResult`. Transcription problems go to `FailTranscription`, evaluation problems (including `AgentNotDeployed` when a specialist has no runtime) to `FailEvaluation`. Both record the attempt, leave the card `in_progress` and send `evaluation_failed`. Execution data is kept out of the logs because it holds transcripts.

**Polling, not Transcribe events.** Transcribe does publish `Transcribe Job State Change` events, but the Transcribe guide says EventBridge events are emitted on a best-effort basis, and waiting on one would need a task token store or a second state machine. A short polling loop is simpler, has a hard upper bound and is easy to test with the ASL runner.

**Not tested against AWS.** Presigned POST with the `tagging` field against the `DenyUntaggedAudio` policy; Transcribe reading SSE-KMS audio and writing KMS-encrypted output with the caller's role (including any write-check file it puts in the output location); Polly neural voices in the deploy region; the cross-stack `invoke_agent` reference.

## Grading (spec 08)

`POST /sessions/{id}/grade` runs `start_grade` (in the API stack as `GradingApi`, with its own handler role and tenant role). It reads the session through the tenant role, so a missing session or another user's session is a 404. Then it starts `GradeSession` with `{user_id, session_id, graded_at}` and returns `202 {session_id, status: "grading", graded_at}`. No body is read. `user_id` is the Cognito `sub`. The handler builds the state machine ARN from its fixed name (`interview-coach-<env>-GradeSession`) because the API stack is built before the grading stack, and an import would make a cycle. Grading a session with nothing answered is allowed and gives null scores.

**Flow.** `GradeAgent` (the provisioning stack's `invoke_agent` with agent `grading` and only `user_id` and `session_id` from the execution input), then `WriteGrade`, then `Done`. Every task has a retry on throttling and Lambda service errors, a `Catch` to `FailGrade` and a timeout. `WriteGrade` validates the grade against `grade.schema.json` and puts it into `GradingHistory` with `attribute_not_exists(graded_at)`. `graded_at` comes from the execution input, so a retried step writes nothing new. Execution data stays out of the KMS-encrypted log group because grades hold feedback about the user's answers. `GradeRole` is a listed exception in `tenancy.py`.

**`grading_complete` event.** Sent to the grading user's sockets only:

```json
{
  "type": "grading_complete",
  "session_id": "s1",
  "graded_at": "2026-03-01T10:00:00.000001Z",
  "status": "complete | failed",
  "grade": {
    "...": "the GradingHistory item without user_id; deferred_feedback entries cut to 300 characters"
  },
  "trend": [{ "graded_at": "...", "session_id": "...", "readiness_score": 72 }],
  "message": "only when failed"
}
```

`trend` holds up to 10 of the user's grades, oldest first, including this one. A failed run sends only `status: "failed"` and a plain `message`, never the error. A deferred feedback entry that was cut carries `truncated: true` in the event only; the stored item keeps the full text and has no such field. A test checks the event for a 60-card session stays under 30 KB (the API Gateway WebSocket frame limit is 32 KB).

**Reading grades back.** `GET /sessions/{id}/grades` runs `list_grades` (`ListGradesFn` in `GradingApi`, with `ListGradesRole` and `ListGradesTenantRole`: GetItem on `SessionState` and Query on `GradingHistory`, both limited to the caller's `user_id`). It returns `200 {session_id, grades, trend}`: the session's grades newest first, each in the same shape as the event's `grade` plus `graded_at`, and the same `trend`. A missing session or another user's session is 404. The event is only a notification; the web app loads grades from this route when Results opens and again when the event arrives.

**Not tested against AWS.** The fixed-name state machine ARN in the start role, the cross-stack `invoke_agent` reference, and log delivery to the KMS-encrypted log group.

## Profile deletion (spec 09)

`DELETE /profile` runs `start_deletion` (`StartDeletionFn` in `DeletionApi`, inside the API stack). It takes the user from the Cognito claims only, reads no body and returns `202 {status: "deleting"}`. The execution name is `del-` plus a SHA-256 of the user id, so the id never appears in an execution name and a second request while a run is going hits `ExecutionAlreadyExists` and gets the same 202. If that earlier run has finished, a new one starts with a time suffix. The start role may only call `states:StartExecution` on `<prefix>-DeleteProfile` and `states:DescribeExecution` on its runs.

**Steps.** `StopExecutions` (running `ProvisionSession`, `GradeSession` and `EvaluateAnswer` runs whose input names the user), `DeleteRows` (`SessionState`, `GradingHistory`, `UserProfile`), `DeleteFiles` (`services/voice/audio.delete_audio`, then everything else under `{user_id}/`), `DeleteVectors` (`chunks/{user_id}/`, then a Knowledge Base sync so the vectors go too), `DeleteConnections` (through `user_id-index`), then `RecordCompletion`. Each step only removes what is left, so every task retries any error three times. `DeleteVectors` first retries a busy sync (`ResyncBusy`) for about ten minutes. A step that still fails goes to `RecordFailure`, which gets no input and logs only a status and a time, and the run fails. The completion record holds counts and a time, never the user id. Execution data is kept out of the state machine logs.

**What stays.** The Cognito user is not deleted in v1. The person can sign in again and starts with nothing. Deleting the sign-in account (and any federated link) is a later decision.

**Tenant scope.** `DeletionWorkerRole` is a listed tenancy exception: it lists and deletes across the documents bucket and queries the three tables by key, because the prefix is the user id from the execution input. Each step refuses a user id that is empty, has a `/` or `*`, or equals the top-level `chunks` folder.

**Not tested against AWS.** The fixed-name state machine ARNs in both roles, `ListExecutions` and `StopExecution` on the other machines, and how long a Knowledge Base sync takes to drop deleted vectors.

## Session rename and delete

**Rename.** `PATCH /sessions/{id}` takes `{mode?, title?, focus?, use_defaults?}` with at least one (the focus fields are described under "Focus topics and card count"). The title is trimmed plain text of 1 to 80 characters with no control characters, checked by `agents/shared/validate.clean_title`, and anything else is a 400. Mode and title go in one `UpdateItem`, so changing one never touches the other, and `last_active_at` moves. `GET /sessions` returns `title` when one is set. Rename needs no new grants; the focus fields added `states:SendTaskSuccess` and `states:StartExecution` to `SessionPatchRole` in spec 10.

**Delete.** `DELETE /sessions/{id}` runs `start_session_deletion` (`StartSessionDeletionFn` in `DeletionApi`). It reads no body, takes the user from the Cognito claims and the session from the path, and flags the row with `deleting` through a tenant role that may only `UpdateItem` on the caller's own rows. The condition requires the row to exist, so an unknown session or another user's session is a 404 and nothing is created. Then it starts `<prefix>-DeleteSession` and returns `202 {session_id, status: "deleting"}`. The execution name is `sdel-` plus a SHA-256 of the user id and session id. A repeat request while the run goes gets `ExecutionAlreadyExists` and the same 202. A repeat after a finished or failed run starts a new one with a time suffix. The start role may only call `states:StartExecution` on `DeleteSession` and `states:DescribeExecution` on its runs.

**The `deleting` flag.** `state.read_session` reports a flagged row as missing, so every route that reads the session (cards, hint, answer, grade, grades, retry, refresh, rename, mode) returns 404 for it. Every writer in `state.py`, the voice store and the ingestion store now has `attribute_not_exists(deleting)` in its condition, so a late write from a provisioning, voice or grading run, or from the indexer, fails or does nothing and never writes the row back. `GET /sessions` skips flagged rows. If a JD finishes indexing after its session was deleted, the indexer removes the chunk files it just wrote and starts a sync.

**Same steps as profile deletion.** `DeleteSession` uses the `DeleteProfile` Lambdas (`stop_executions`, `delete_files`, `delete_vectors`, `delete_rows`, `record_completion`, `record_failure`). The only difference is a `session_id` in the step input. A step treats the presence of a `session_id` key as session scope: a bad value there is an error and never falls back to the whole user. Order: `StopExecutions` (only runs whose input names both ids), `DeleteFiles` (`audio/{sid}/`, `transcripts/{sid}/` through `audio.delete_audio(user_id, session_id)`, then `jd/{sid}/` and `tts/{sid}/`), then, only if an answer run was stopped, an 11 minute `SessionWaitForTranscribe` and `SessionSweepFiles` (the same `delete_files` again), `DeleteVectors` (`chunks/{user_id}/jd-{sid}/`, then a sync), `DeleteRows` (the session's GradingHistory rows, then the session row last), `RecordCompletion`. The row goes last so the flag outlives every other step and a repeat request still finds it. The resume, its chunks, the profile row, the sockets and other sessions are not touched. No new permissions for the worker role: it already lists and deletes in the bucket, queries and deletes in both tables, starts a sync and stops runs.

**Left over if a run fails.** The row stays flagged and hidden. Sending `DELETE` again starts a fresh run, and every step only removes what is left.

**Late transcripts.** Stopping an `EvaluateAnswer` run does not stop its Amazon Transcribe job, and that job writes `transcripts/{sid}/...` with no retention tag, after `DeleteFiles` has cleared the folder. `FetchTranscript`, which normally removes it, never runs. So when `StopExecutions` stopped an answer run (`answers: true` in its output), `DeleteSession` waits 11 minutes, longer than the 10 minutes `EvaluateAnswer` polls Transcribe plus a step that was mid-call, and then clears the session's files again. A spoken prompt from a Lambda that was mid-call is caught by the same sweep. The row keeps its flag through the wait, so the session stays hidden and a repeat request is the same 202. A second `DELETE` after a finished run is a 404, because the row is gone, so the sweep is the only clean-up. A Transcribe job still running after 11 minutes would write a file no one removes; for answers of 3 minutes or less this is not expected. The completion record counts these as `late_files`. The run timeout is 45 minutes to fit the wait and the sync retries.

**Small windows.** A presigned answer upload handed out before the flag stays valid for up to 5 minutes, and a late `.webm` upload for a deleted session fails at `ParseUpload`, because the attempt is no longer in the row, and stays until the audio lifecycle rule expires it.

**Not tested against AWS.** The fixed-name `DeleteSession` ARN built in `ApiStack`, the tenant role's `UpdateItem` condition on a live table, how Step Functions names the `SessionDeleteVectors` retries in the console, and the Knowledge Base sync time after a session's chunks go. New in the deploy role if the workflow limits it: `states:CreateStateMachine`/`UpdateStateMachine`/`TagResource` for `DeleteSession`, plus the usual IAM, Lambda and log-group actions for the new roles and function. Nothing about the data plane changes.

## Guardrail (spec 09)

The security stack holds one Bedrock Guardrail and a numbered version of it. It has two denied topics (made-up experience or credentials, and questions about protected traits or other inappropriate content), the five content filters plus prompt attack on input, and contextual grounding. Blocked text gets one plain message.

The four card specialists and the Grading Agent call `ApplyGuardrail` through `agents/shared/guardrail.py` before they return anything: cards, evaluations (feedback and any follow-up card) and grades. The call sends only the written text, with no grounding source, so the denied topics and content filters apply and the contextual grounding filter does not. Grounding was turned off because it cannot pass interview material: questions and criteria hold subject knowledge that is not in the JD or resume. On a real prod session every one of 12 cards was blocked, with grounding scores of 0.06 to 0.61 against the 0.8 threshold. Ties to the sources are checked in code instead: every `context_pointer` and company-brief source must be a chunk retrieved for this user and session, and grade scores must equal the computed ones. A block gets one fresh model call. A second block returns an error, which fails the tab, the answer (`evaluation_failed`) or the grade (`fail_grade`) through the paths that already exist. Logs name only the guardrail id and the card id, never the text. The Profiler and Router are not guarded.

Those five runtime roles get `bedrock:ApplyGuardrail` on this guardrail's ARN only, and the runtimes get `GUARDRAIL_ID` and `GUARDRAIL_VERSION`. With no `GUARDRAIL_ID` (local runs and tests), the check is skipped. A failed `ApplyGuardrail` call counts as an error, not a pass.

Thresholds are context keys: `guardrail_grounding_threshold` (0.8), `guardrail_relevance_threshold` (0.5) and `guardrail_filter_strength` (`HIGH`). The grounding thresholds stay on the guardrail resource but are unused while no caller sends a grounding source. The guardrail uses the AWS-owned key. A customer key would also need `kms:Decrypt` for every caller.

**Tested against AWS** (prod, guardrail version 1): a normal technical question passes, a made-up experience claim is blocked by the `FabricatedExperience` topic, and an insult is blocked by the content filter, all with no grounding source.

## Tool gateway and Tavily (tools stack)

The tools stack holds an AgentCore Gateway with `AWS_IAM` inbound auth and one Lambda target, `web-search`. Over MCP the tool shows as `web-search___web_search`. The Lambda searches a curated list of documentation sites through Tavily and returns titles, links, dates and snippets. It has no table, bucket, Knowledge Base or model access, and it never receives a `user_id`. The gateway name uses hyphens (`interview-coach-<env>-tools`) because the CloudFormation name pattern does not allow underscores.

The Tavily key lives in the secret `interview-coach-<env>/tavily-api-key-v2` (output `TavilySecretArn`). The `-v2` suffix is there because the first name, `interview-coach-prod/tavily-api-key`, is held by an orphaned secret that is scheduled for deletion; a scheduled secret keeps its name reserved until the recovery window ends. The stack creates it empty. Its deletion policy is `RetainExceptOnCreate`: it is kept if the stack is deleted later, but removed if the stack fails on its first create, so a failed first deploy leaves no orphan behind. If a create ever fails with "secret ... already exists", an earlier orphan holds the name: delete it with `aws secretsmanager delete-secret --force-delete-without-recovery` (secrets-dashboard profile), then redeploy. Only the search Lambda role can read it. With no key in it, the Lambda returns an empty result with a short error and nothing breaks.

Setup, by hand:

1. Create a Tavily account and an API key. The free plan gives 1,000 credits a month. A basic search costs 1 credit and an advanced search 2. Pick a paid plan before real users arrive.
2. After the first deploy creates the secret, store the key in it, in the console or with `aws secretsmanager put-secret-value` using the `secrets-dashboard` profile. Never paste the key into the repo, a PR or a chat.
3. Set `"technical_validation": true` in `cdk.json` and deploy through the pipeline.
4. Rotate the key every 90 days, or at once if it may have leaked. Create a new key in Tavily, put it in the secret with `put-secret-value` (same profile), run a test session to confirm search works, then revoke the old key in Tavily. The Lambda caches the key per container, so warm containers keep using the old key until they are recycled. Leave the old key active until search works with the new one. Put a recurring reminder in your calendar, since nothing rotates it for you.
5. To turn validation off again, set `"technical_validation": false` and deploy. Tabs built before then keep their validation fields.

Before turning the flag on, run checks 1 to 4 in section 14 of `docs/post-deploy-checks.md`. Section 14 also has the checks for the flag being off and on.

Secrets Manager cannot rotate a third-party key, so the nag rule for rotation is acknowledged with that reason.

### Technical validation states (ProvisionSession)

With `technical_validation` true, the Technical branch continues after `WriteTechnical` with `ReportValidating`, `ValidateTechnical` (InvokeAgent, action `validate`) and `ApplyValidation`. With it false the definition is the same as before and none of these states or functions exist.

| Piece                               | Value                                                    | Why                                                              |
| ----------------------------------- | -------------------------------------------------------- | ---------------------------------------------------------------- |
| `InvokeValidationFn` Lambda timeout | 900 s                                                    | Lambda maximum is 15 minutes                                     |
| `ValidateTechnical` task timeout    | 870 s                                                    | Step Functions gives up before Lambda is cut off                 |
| AgentCore Runtime request           | 15 min, not adjustable                                   | AgentCore quotas page                                            |
| Gateway invocation                  | 15 min, not adjustable                                   | AgentCore quotas page                                            |
| `ApplyValidation` Lambda / task     | 120 s / 100 s                                            | Only DynamoDB reads and one conditional write                    |
| State machine timeout               | 7 days + 60 min (7 days + 30 min when validation is off) | Focus wait (spec 10), tab build and up to 14.5 min of validation |

A validation run is capped at 120 model and tool calls for the tab, four cards at a time. A timed-out `ValidateTechnical` is not retried, because a retry would spend the search credits again. If `ValidateTechnical` or `ApplyValidation` fails, `MarkTechnicalUnverified` marks the untouched cards `validation: unverified` and the tab stays `ready`. `ApplyValidation` only replaces cards that are still `not_started`, with a condition on each card, so an answer given meanwhile always wins. The validation log is stored on the session row (`validation_log.technical`, 200 entries at most), so session and profile deletion remove it with the row.

## Focus topics and card count (spec 10)

After the Profiler, the user picks focus topics and a card count (4 to 24, default 10) for Technical, Behavioral and Experience. Company builds while they choose.

**States.** `PlanTabs -> NeedsProfile -> (Profile) -> ReportProfiled -> BuildTopics -> BuildCompanyAndWait -> ReleaseFocus -> BuildFocusTabs -> Done`.

- `BuildTopics` (`BuildTopicsFn`) builds `focus_topics` from the gap analysis in code, with no model call (`agents/shared/topics.py`). It writes with `if_not_exists`, so a rerun keeps the same topic ids and never touches a saved pick. A failure here is caught and the run goes on; the user can still choose Use defaults.
- `BuildCompanyAndWait` is a `Parallel`. Branch one is the Company chain, unchanged. Branch two is `MarkAwaitingFocus` (sets the three tabs to `awaiting_focus`, returns `wait`), a Choice, and `WaitForFocus`. `wait` is false when the row already has `focus_chosen_at` (a retry, a rebuild, or Use defaults pressed earlier), so those runs do not wait again.
- `WaitForFocus` is `lambda:invoke.waitForTaskToken` on `StoreFocusTokenFn` with `{user_id, session_id, token: $$.Task.Token}` and `TimeoutSeconds` 604800 (7 days). The Lambda stores the token as `focus_task_token` on the session row (conditional on the row existing and not being deleted) and sends `focus_ready {session_id}`. Its retry list leaves out `States.Timeout`. Any error, including the timeout, goes to `ExpireFocus`.
- `ExpireFocus` (`ExpireFocusFn`) moves the three waiting tabs to `failed`, clears the token and sends `tab_failed`. The run then ends normally. `POST .../tabs/{tab}/retry` works on those tabs as for any failed tab, and since no pick was saved the retry waits again.
- `ReleaseFocus` (`ReleaseFocusFn`) re-reads the row, clears the token, moves `awaiting_focus` tabs back to `provisioning` and drops tabs from the plan that are no longer waiting.
- `BuildFocusTabs` is a `Parallel` with the Behavioral, Technical and Experience branches. Behavioral still sees the company brief, or its failure, as before. Technical and Experience now wait for Company; the user's pick time normally covers that.

**Batches.** Each of the three tabs runs `PlanBatches -> Run -> Accumulate -> MoreBatches -> ReportBatch -> Run ... -> ReportGenerated -> WriteTab`. `PlanBatchesFn` and `AccumulateBatchFn` are pure helpers that only reshape the state the machine carries. Batches are balanced and hold at most 12 cards (13 is 7 + 6, 24 is 12 + 12). Later batches get the earlier questions as `avoid_questions`, checked in code, and card ids continue from the previous batch. Progress between batches is `45 + 40 * done / total`, labelled "Writing your questions (n of N)". Technical reserve cards are requested on the last batch only. `WriteTab` runs once with every card. A brief with no `card_count` (an old session) is one pass of 8 to 12 cards, as before. Company keeps its single run.

**Timeouts.** `WaitForFocus` 7 days, the new Lambdas 30 s. The state machine timeout grew by 7 days to 7 days + 30 min (7 days + 60 min with `technical_validation`). Standard workflows allow up to a year. An execution waiting for a pick shows as `RUNNING`, which is expected.

**Routes.** `GET /sessions/{id}/focus` runs `get_focus` (`GetFocusFn`, `FocusReadRole`, `FocusReadTenantRole` with `GetItem` on the caller's own rows and `kms:Decrypt`). It copies topics by allow-list (`topic_id`, `label`, `kind`, `critical`), so chunk sources and the task token never leave the backend. `PATCH /sessions/{id}` (`PatchSessionFn`) takes `focus` or `use_defaults`:

- While the tabs are `awaiting_focus` it needs the stored token (409 "topics are still loading" otherwise), saves `focus` and `focus_chosen_at`, then calls `SendTaskSuccess` with `{}`. The pick never rides in the token output: `ReleaseFocus` reads it from the row. If the token is already used, expired or invalid (`TaskDoesNotExist`, `InvalidToken`, `TaskTimedOut`), the stale token is cleared and the response is still 200; the saved pick is used by the next retry.
- After the build, a changed pick or count on a `ready` or `in_progress` tab starts `{session_id}-focus-{tab}-{epoch}` with `{tabs: [tab], rebuild: true}`, and the response lists it in `rebuilding`. `PlanTabs` calls `state.begin_rebuild`: unanswered cards and the tab's reserve cards go, answered cards and their attempts stay, and the brief's `card_count` is the new count minus the answered cards kept. If that is 0 or less, nothing starts. A `submitted` or still-building tab is 409, and `ExecutionAlreadyExists` (two changes in the same second) is also 409. A `failed` tab only saves the pick, which its next retry uses.

**IAM.** `SessionPatchRole` gained `states:SendTaskSuccess` on `*` and `states:StartExecution` on `<prefix>-ProvisionSession`. The AWS Service Authorization Reference for Step Functions lists no resource type for `SendTaskSuccess`, so it cannot be scoped to an ARN; the `AwsSolutions-IAM5` finding is acknowledged with that reason. The handler only sends the token it read from the caller's own row. No new `tenancy.py` exceptions: the focus routes use tenant roles, and the new provisioning Lambdas use `ProvisionRole`, which is already listed. The deploy role needs nothing new beyond the usual Lambda, IAM and log-group actions for the new functions and roles.

**Not tested against AWS.** The `waitForTaskToken` integration and the 7-day wait, `SendTaskSuccess` with the `*` grant, the Knowledge Base `Retrieve` with an equals filter on the `chunk_id` metadata key (used to fetch a selected topic's source chunks; `stacks/knowledge.py` lists `chunk_id` in `NON_FILTERABLE` on the S3 Vectors index, so expect that fetch to return nothing or an error, which the tools swallow. The topic labels are still queried first, so cards still follow the pick. Making `chunk_id` filterable changes the index's metadata configuration, which likely replaces the index; decide that before relying on the fetch), and the wall time of a 24-card tab.

## Web app hosting (spec 07)

The `interview-coach-<env>-hosting` stack serves `frontend/dist` from a private bucket through CloudFront. The bucket blocks all public access and its policy only lets this distribution read (Origin Access Control, not the legacy OAI).

**Same origin for the API.** `/v1/*` on the distribution goes to the REST API's `v1` stage with caching off (`Managed-CachingDisabled`) and `Managed-AllViewerExceptHostHeader`, which forwards `Authorization` and drops `Host` as API Gateway needs (CloudFront Developer Guide, "Use managed origin request policies" and "Configure CloudFront to forward the Authorization header"). The app calls `https://<distribution>/v1/...`, so API Gateway needs no CORS setup and the Lambda responses stay as they are. The WebSocket goes straight to API Gateway (`wss://<id>.execute-api.<region>.amazonaws.com/notifications?token=<id token>`); WebSockets are not subject to CORS.

**Answer uploads need CORS on the documents bucket.** The browser posts recordings to the presigned S3 form from the app's origin, so the documents bucket has one CORS rule: `POST` only, from the origins of `callback_urls` plus `web_origin`. The signed form policy still fixes the key, type, size and tag. Polly audio plays through `<audio src>`, which needs no CORS.

**Hosted UI URLs.** The app client's callback and logout URLs are `callback_urls` / `logout_urls` from context (localhost by default) plus `https://<web_origin>/` when `web_origin` is set. The distribution domain is only known after the first deploy, and reading it from the hosting stack would make identity depend on hosting while hosting already depends on identity. So it is a context value:

1. Deploy once. The workflow prints the `WebUrl` output and a notice.
2. Set the repository variable `WEB_ORIGIN` to that URL (or put `web_origin` in `cdk.json`).
3. Deploy again. Cognito now accepts redirects from the app and the bucket accepts its uploads.

**Runtime config.** The build has no environment baked in. After `cdk deploy`, the deploy workflow reads the hosting stack's outputs (`Region`, `ApiBaseUrl`, `WebSocketUrl`, `UserPoolId`, `UserPoolClientId`, `CognitoDomain`) from `cdk-outputs.json`, writes them to `config.json` next to `index.html`, syncs the build to `SiteBucketName` and invalidates `/index.html` and `/config.json` on `DistributionId`. Hashed assets are cached for a year; `index.html` and `config.json` are `no-cache`.

**Headers.** A response headers policy adds HSTS, `X-Content-Type-Options`, `X-Frame-Options: DENY`, a strict referrer policy, `Permissions-Policy: microphone=(self)` and a Content Security Policy limited to this origin, the Cognito hosted UI domain, the WebSocket API and S3 in the deploy region.

**Deploy role permissions.** Publishing runs as `DEPLOY_ROLE_ARN` itself, not through the CDK bootstrap roles. Besides what `cdk deploy` needs, the role needs:

- `s3:ListBucket` on the site bucket, and `s3:PutObject`, `s3:DeleteObject` on its objects (`aws s3 sync --delete`, `aws s3 cp`);
- `cloudfront:CreateInvalidation` on the distribution.

The bucket and distribution names are generated, so scope these by the `interview-coach-<env>-hosting` stack's resources (for example `arn:aws:s3:::interview-coach-<env>-hosting-site*`) or tighten them after the first deploy. None of this has been run against AWS.

**Not tested against AWS.** The OAC read path, the `/v1/*` pass-through with a real Cognito token, the CSP against the real hosted UI, Polly and S3 hosts, and S3 CORS on the presigned POST.

## S3 event rules

Both upload rules keep their EventBridge patterns simple, because only the real service checks pattern complexity. The first prod deploy failed on the ingestion rule (`*/resume/v*/*` and `*/jd/*/*`) with "Rule is too complex - try using fewer wildcard characters or fewer repeating character sequences after a wildcard character", and the voice rule (`*/audio/*/*/*`) had the same shape.

What the docs say ([Comparison operators, "Wildcards and event pattern complexity"](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-create-pattern-operators.html#eb-filtering-wildcard-matching-complexity)): wildcards work on event bus rules only, consecutive `*` are not allowed, and a rule that is too complex fails with `InvalidEventPatternException`. The page gives no number for the limit. It says to use fewer wildcards and fewer repeated character sequences after a wildcard. `prefix`, `suffix` and `anything-but` with a `prefix` are listed as supported on event buses.

So the rules are now:

- **Ingestion `UploadCreated`:** bucket name, and `object.key` is `anything-but` `prefix: "chunks/"`. The indexer writes only under `chunks/`, so its own writes never reach the queue. `parse_upload_key` in `services/ingestion/common.py` accepts only `{user_id}/resume/v{n}/{file}` and `{user_id}/jd/{session_id}/{file}` and ignores everything else (audio, Polly files, transcripts, bad keys) without touching S3 or the tables. The handler also ignores events from another bucket. The trade-off is that every recording, Polly file and transcript now costs one short indexer invocation.
- **Voice `AudioUploaded`:** bucket name, and `object.key` ends in `.webm` or `.wav`, the two upload types. `parse_upload` already checks the exact `{user_id}/audio/{session_id}/{card_id}/{attempt_id}.{ext}` layout and the attempt record, and ends the run with `NothingToDo` for anything else. Polly files are `.mp3` and transcripts `.json`, so they never start a run.

`infra/tests/test_event_patterns.py` checks every rule in every synthesized stack: only plain values and a short list of operators, and at most one `*` in any wildcard. A new operator needs a reason from the docs before it goes in that list.

**Redeploying after the failure.** The ingestion stack failed on first creation, so it sits in `ROLLBACK_COMPLETE`. A stack in that state cannot be updated. CDK deletes it and creates it again on the next deploy, which is expected.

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
