# Post-deploy checks

Nothing in this repo has run against a real AWS account yet. After the first deploy through the GitHub workflow, go through this list in order. Every item is read-only or a click in the app. Nothing here creates a resource outside the pipeline. Use a read-only profile for the CLI commands, and a test user (not a real person) for the app steps.

Replace `<env>` with the environment name and `<prefix>` with `interview-coach-<env>`.

## 1. Bootstrap (spec 01)

- **Run:** `aws cloudformation describe-stacks --stack-name CDKToolkit --query 'Stacks[0].StackStatus'`
- **Pass:** `CREATE_COMPLETE` or `UPDATE_COMPLETE`, and the deploy workflow's `cdk deploy` step got past "Bootstrap version".
- **If it fails:** the account was never bootstrapped. Ask for it to be done through the pipeline, not from a laptop.

## 2. AgentCore runtimes from the code zips (specs 03, 04, 05, 08)

- **Run:** `aws bedrock-agentcore-control list-agent-runtimes` and check the status of each.
- **Pass:** seven runtimes (Profiler, Router, Technical, Behavioral, Experience Auditor, Company Researcher, Grading) show `READY`. The deploy role's `bedrock-agentcore:*` and `iam:PassRole` grants were enough, and no runtime failed on a missing S3 read for the code asset.
- **Then:** in the app, create a session from a JD. The Technical tab goes from "provisioning" to "ready", which proves `InvokeAgentRuntime` works with the ARN form the Lambdas use.
- **Provisioning starts by itself:** `provision_on_index` is on in `cdk.json`, so a JD (or a resume that finishes after the JD) starts `ProvisionSession` with no extra step. In the console the execution is named after the session id. The tabs show a progress bar that moves from 0% to 100%. To turn this off, set `"provision_on_index": false` in `cdk.json` and deploy.
- **A session that was already stuck:** open it, and after about 6 minutes of no movement each tab shows "Taking longer than usual" and a Retry button. Retry starts one run for that tab. No re-upload is needed.

## 3. Presigned upload and the retention tag (specs 02, 06)

- **Click:** record and submit an answer. (Resumes and JDs go through the API, not a presigned form.)
- **Pass:** the browser's POST to S3 returns 204. The audio object shows the retention tag: `aws s3api get-object-tagging --bucket <documents bucket> --key <key>`. The bucket policy did not reject the `tagging` form field.
- **Fail looks like:** a 403 from S3 on the POST. Check the policy conditions against the form fields the API returned.

## 4. Transcribe with SSE-KMS audio (spec 06)

- **Run:** after an answer is submitted, `aws transcribe list-transcription-jobs --max-results 5`.
- **Pass:** the job is `COMPLETED`, and the transcript file is under `*/transcripts/*` in the documents bucket, encrypted with the project key (`aws s3api head-object` shows `ServerSideEncryption: aws:kms`).
- **Watch for:** Transcribe may write a small access-check file outside `*/transcripts/*`. If the job fails on access, the voice role needs one more `PutObject` grant.

## 5. WebSocket authorizer with a real user pool (specs 01, 07)

- **Click:** sign in with a test user and open a session.
- **Pass:** the notification socket connects (the browser network tab shows a 101 on `/notifications?token=...`). Provisioning a tab sends "Your Technical tab is ready". A bad or missing token gets a 401 on connect.

## 6. KMS grants for the state machines and log groups (specs 04, 06, 08, 09)

- **Run:** `aws logs describe-log-groups --log-group-name-prefix /aws/vendedlogs/states/<prefix>` and `aws kms get-key-policy --key-id alias/<prefix> --policy-name default`.
- **Pass:** each state machine log group exists and has the project key attached. A real `ProvisionSession`, `EvaluateAnswer` and `GradeSession` run each reach `SUCCEEDED` in the console. Look for `AccessDeniedException` on `kms:` in the run history. There should be none.

## 7. Knowledge Base ingestion and a filtered retrieval (specs 02, 03)

- **Run:** `aws bedrock-agent list-ingestion-jobs --knowledge-base-id <id> --data-source-id <id>` after uploading a resume and a JD.
- **Pass:** the latest job is `COMPLETE` with no failed documents. In the app, the Profiler's gap analysis cites chunks from the right resume and JD.
- **Upload rule:** the ingestion stack's `UploadCreated` rule exists (`aws events list-rules --name-prefix <prefix>-ingestion`), and the indexer's logs show `indexed object: ignored` for audio and Polly writes, never a run for a `chunks/` key.
- **Isolation check:** sign in as a second test user with a different resume. Their cards must never quote the first user's text. This confirms the `user_id` and `version` metadata filter works on the live index, not only in the test stub.

## 8. CloudFront CSP loading presigned S3 audio (spec 07)

- **Click:** open the CloudFront URL, open a card and press the play button. Then play feedback audio in Learning Mode.
- **Pass:** audio plays. The browser console shows no Content Security Policy violation for the S3 host, the Cognito hosted domain or the WebSocket host. Answer uploads from the app origin also pass the bucket's CORS rule (check that `WEB_ORIGIN` was set and the stack deployed a second time).

## 9. Deploy role permissions (specs 01, 07)

- **Run:** read the deploy workflow's last run and compare the role's policy with the list under "Deploy role permissions" in `infra/README.md`. `aws iam simulate-principal-policy` is read-only and can check `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket` on the site bucket and `cloudfront:CreateInvalidation` on the distribution.
- **Pass:** the publish step synced the build and invalidated `/index.html` and `/config.json` without a permission error. Then narrow any wildcard grants to the real bucket and distribution names.

## 10. Guardrail behavior (spec 09)

- **Run:** `aws bedrock get-guardrail --guardrail-identifier <id> --guardrail-version <n>` and confirm the version is numbered, not `DRAFT`.
- **Click:** generate cards for a few different JDs, then answer a card with a made-up claim.
- **Pass:** normal cards come through. A blocked draft is retried once, and a second block fails the tab (with a retry button) or the answer (`evaluation_failed`) with a plain message. CloudWatch logs show the guardrail id and card id only, never text.
- **Tune:** count how many good cards the denied topics or content filters block. Contextual grounding is not used (see the guardrail section of `infra/README.md`), so the grounding thresholds have no effect.

## 11. Deletion completeness (spec 09)

- **Click:** with a test user that has a resume, a session, an answer and a grade, open Settings, type `DELETE` and confirm.
- **Run afterwards, with the user's id (the Cognito `sub`):**
  - `aws s3 ls s3://<documents bucket>/<sub>/ --recursive` and `aws s3 ls s3://<documents bucket>/chunks/<sub>/ --recursive` return nothing.
  - `aws dynamodb query` on `SessionState`, `GradingHistory` and `UserProfile` for that `user_id` returns zero items.
  - `aws dynamodb query --index-name user_id-index` on the connections table returns zero items.
  - The latest `DeleteProfile` execution is `SUCCEEDED`.
- **Pass:** all of the above are empty, and a second user's data is untouched. After the Knowledge Base sync finishes, a retrieval for the deleted user's text returns nothing.
- **Expected leftover:** the Cognito user. It is kept in v1, so the person can sign in again and starts with nothing.
- **Watch for:** how long the Knowledge Base sync takes to drop deleted vectors. `DeleteVectors` retries a busy sync for about ten minutes.

## 12. Session rename and deletion completeness

- **Rename:** open the session picker, choose the ⋮ menu on a row, pick Rename, type a name and press Enter. The picker and the header show the new name, and it is still there after a reload. A name of 81 characters cannot be saved.
- **Delete:** with a test user that has two sessions, each with a JD, an answered card and a grade, delete one from the ⋮ menu and confirm. The row goes at once and a toast confirms it. The other session stays open or opens next.
- **Run afterwards, with the user's id (`<sub>`) and the deleted session's id (`<sid>`):**
  - `aws s3 ls s3://<documents bucket>/<sub>/jd/<sid>/`, `.../<sub>/audio/<sid>/`, `.../<sub>/transcripts/<sid>/` and `.../<sub>/tts/<sid>/` return nothing, and so does `aws s3 ls s3://<documents bucket>/chunks/<sub>/jd-<sid>/`.
  - `aws dynamodb get-item` on `SessionState` for `(<sub>, <sid>)` returns no item. A query on `GradingHistory` for `<sub>` shows no row whose `session_id` is `<sid>`.
  - The latest `DeleteSession` execution is `SUCCEEDED`, and its name starts with `sdel-` (a hash, never the ids).
- **Pass:** all of the above are empty, and the other session, the resume (`<sub>/resume/` and `chunks/<sub>/resume-v*/`) and a second user's data are untouched. After the Knowledge Base sync finishes, a retrieval for the deleted JD's text returns nothing, while the resume still answers.
- **Also check:** while the run is going, `GET /sessions` no longer lists the session, and its card, hint, grade and rename routes return 404. A second `DELETE` during the run returns the same 202. Once the run has finished it returns 404.
- **Late transcript:** submit an answer and delete its session within a few seconds, before the transcript appears. The `DeleteSession` run goes through `SessionWaitForTranscribe` (about 11 minutes) and `SessionSweepFiles`. **Pass:** after it succeeds, `aws s3 ls s3://<documents bucket>/<sub>/transcripts/<sid>/ --recursive` returns nothing, and `aws transcribe list-transcription-jobs --max-results 5` shows the job finished before the sweep.
- **Watch for:** a failed run leaves the session row flagged `deleting`, so it stays hidden. A second `DELETE` on it starts a fresh run. The `DeleteSession` step functions are the `DeleteProfile` ones, so a permission error shows up in both.

## 13. Re-recording and tab submit

- **Re-record:** in a ready tab, answer a card, wait for the result, then choose Record again on the same card and answer it again. **Pass:** the card shows the newest result and "Answered 2 times" in the card list. `aws dynamodb get-item` on `SessionState` for the session shows both attempts as `applied`, and the tab's `streak` moved only once.
- **Submit:** choose Submit at the bottom right of the tab and confirm. **Pass:** the tab shows its score and the left panel marks it Submitted. The `tab_status` for that tab is `submitted`. Record again, hints and the answer route on that tab now return 409 (check the network tab). A second submit returns the same body.
- **Late evaluation:** record an answer and submit the tab while it is still being checked (or submit straight after the upload from a second browser tab). **Pass:** the `EvaluateAnswer` run ends at `WasApplied` with nothing applied, the attempt is `superseded`, and the tab's cards and streak are unchanged.
- **Grill:** in a Grill session, submit one tab. **Pass:** that tab now shows its held feedback; the other tabs still show only "Answered".
- **IAM:** `SubmitTabFn` assumes `SubmitTabTenantRole` with the `user_id` tag. A submit for another user's session returns 404 and CloudTrail shows no `UpdateItem` for that key.

## 14. Tool gateway and Technical validation

Nothing here has run against a live gateway yet. Do these in order. Keep `technical_validation` false until checks 1 to 4 pass and the Tavily key is in the secret. Use a read-only profile, except for the gateway calls, which need a role that has `bedrock-agentcore:InvokeGateway` on the gateway. Use `<gateway-id>` and `<gateway-url>` from the tools stack outputs `GatewayIdentifier` and `GatewayUrl`.

1. **Gateway is READY.** `aws bedrock-agentcore-control get-gateway --gateway-identifier <gateway-id>` shows `status: READY`, `authorizerType: AWS_IAM` and protocol MCP. `list-gateway-targets` shows `web-search` as `READY`. **Pass:** both are `READY`. If the target is not, read its `statusReasons`.
2. **`tools/list` shows the tool.** Send a SigV4-signed JSON-RPC `tools/list` to `<gateway-url>` (service `bedrock-agentcore`, headers `Accept: application/json, text/event-stream` and `MCP-Protocol-Version`). **Pass:** the list holds `web-search___web_search` with a required `query` and an optional `max_results`. This is also the first test of the signing service name used in `agents/shared/tools.py`. If the call is rejected for signature reasons, fix that name before going on.
3. **`tools/call` stays inside the curated domains.** Call `web-search___web_search` with a query such as `AWS Lambda reserved concurrency`. **Pass:** the result has titles, links, dates (or `null`) and snippets, and every link's host is listed in `services/tools/web_search/domains.json`. Repeat with a query that has no good match in those sites. **Pass:** it returns few or no results, never a link from another site. A first call with an empty secret returns an empty result with a short error. That is expected before the key is stored.
4. **A caller without the grant is denied.** Make the same signed `tools/list` call with a role that lacks `bedrock-agentcore:InvokeGateway` (for example the Router or Grading runtime role, or a test role with no policy). **Pass:** HTTP 403 and no tool list. Only the Technical runtime role should have the grant, so check `aws iam simulate-principal-policy` for `bedrock-agentcore:InvokeGateway` on the gateway ARN for the Technical role (allowed) and the other five runtime roles (implicit deny).
5. **Validation off behaves as before.** With `technical_validation` false, create a session and wait for the Technical tab. **Pass:** the tab goes to `ready` with its usual card count, the `ProvisionSession` execution has no `ValidateTechnical` or `ApplyValidation` state, no card has a `validation` field, and the session row has no `validation_log`. The web search Lambda log group has no new invocations.
6. **Validation on writes the log.** Store the Tavily key, set `technical_validation` true, deploy through the pipeline, then create a new session. **Pass:** the execution runs `ReportValidating`, `ValidateTechnical` and `ApplyValidation` and ends `SUCCEEDED`. The tab shows "Checking questions against current docs" while it runs, then `ready`. Read the session row (`aws dynamodb get-item`, `validation_log.technical`): entries are newest last, at most 200, and each has `card_id_before` and an `action`. Every card has a `validation` value (`valid`, `revised`, `replaced`, `backup` or `unverified`), and `sources` holds only links from the curated domains.
7. **The card count holds.** **Pass:** the number of Technical cards is the same as in check 5 for a comparable session, card ids and order are unchanged for cards that were kept or revised, `backup_cards` is never returned by the cards route, and a card that was answered while validation ran still has its original text and status.
8. **Failure leaves the tab usable.** Empty the secret (or use a bad key) in a test environment and create a session. **Pass:** the tab still reaches `ready` with the generated cards, marked `validation: unverified`, and the execution is not failed. Put the key back afterwards.

- **Watch for:** Lambda `Throttles` on the search function (it has no reserved concurrency, so throttling would mean the account limit is reached), Tavily 429 or 432 responses in its log group, and credits used per session. A Technical tab can spend up to 120 credits, so check the Tavily usage page after the first few sessions.

## 15. Focus topics and card count (spec 10)

Use a test user with a resume. `<sid>` is the new session's id.

1. **The build waits for a pick.** Create a session from a JD. **Pass:** after the Profiler, the "Choose your focus" picker opens with topics for Technical, Behavioral and Experience, critical gaps first and tagged. The left panel marks those three tabs "Focus". `aws dynamodb get-item` on `SessionState` for `(<sub>, <sid>)` shows `tab_status` `awaiting_focus` for the three tabs, a `focus_topics` map and a `focus_task_token`. The browser's WebSocket frames include `focus_ready`. The network tab shows `GET /sessions/<sid>/focus` with no `sources` and no token in the body.
2. **Company builds meanwhile.** **Pass:** the Company tab reaches `ready` while the other three still wait. The `ProvisionSession` execution named `<sid>` is `RUNNING` and sits in `WaitForFocus`. That is expected, not a stall: Retry stays hidden on the waiting tabs and `POST .../retry` on one returns 409.
3. **Start with 13 cards.** Pick two Technical topics, set Technical to 13 and choose Start. **Pass:** `PATCH /sessions/<sid>` returns 200, the execution leaves `WaitForFocus`, and `focus_task_token` is gone from the row. The Technical progress shows "Writing your questions (1 of 2)" between the batches, and the percent never goes down. The tab ends with exactly 13 cards, ids `tech-0001` to `tech-0013` with no gaps and no repeated question, built around the chosen topics. Behavioral and Experience have 10 each.
4. **Use defaults.** On a second session choose Use defaults. **Pass:** the three tabs build with 10 cards each and the row's `focus` holds no topics and a count of 10 per tab.
5. **Change focus rebuilds one tab.** In the first session, answer two Technical cards, then open the session menu, choose Change focus, set Technical to 8 and confirm. **Pass:** the dialog names only Technical as rebuilding. A new execution `<sid>-focus-technical-<epoch>` runs and succeeds. The tab keeps the two answered cards and their attempts and gains 6 new cards whose ids continue after the highest kept id. Behavioral, Experience and Company are untouched. Change focus on a submitted tab is not offered, and `PATCH` with a new count for it returns 409.
6. **SendTaskSuccess permission.** **Pass:** step 3 worked with no `AccessDeniedException` for `states:SendTaskSuccess` in the `PatchSessionFn` log group. This is the first real test of the `*` grant.
7. **Source chunks of a topic.** Read the Technical runtime's logs for the step 3 build. `stacks/knowledge.py` marks `chunk_id` non-filterable on the vector index, so the fetch of a topic's source chunks is expected to find nothing (or fail quietly). **Pass:** the tab still builds and its cards follow the chosen topics. Note whether any source chunk came back, and decide whether to make `chunk_id` filterable.
8. **Abandoned pick.** Create a session and do not pick. **Pass:** the execution stays `RUNNING` in `WaitForFocus`. After 7 days it goes through `ExpireFocus` and ends `SUCCEEDED`, the three tabs show failed with Retry, Company stays ready, and the token is gone. Retry on one tab starts a run that waits for a pick again. To test this sooner, use a test environment with a shorter `FOCUS_WAIT_TIMEOUT` in `infra/stacks/provisioning.py`; never shorten it in prod.

- **Watch for:** sessions from before spec 10 still open and build as before (8 to 12 cards, no picker). A 24-card tab takes about twice as long as a 12-card one; check that it stays inside the task timeouts.
