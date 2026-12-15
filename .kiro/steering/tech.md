---
inclusion: always
---

# Tech: Architecture, Workflow, Data and Contracts

Source of truth for how the system is built. Agent system prompts live in `agent-prompts.md`.

## 1. System Architecture & Workflow Logic

### 1.1 Pattern: Hub-and-Spoke (Router-Specialist)

| Agent | Role | Inputs | Outputs |
| --- | --- | --- | --- |
| Router | Orchestrator and state manager. Never interviews. | User events, Shared State | Briefs, notifications, state updates |
| Profiler | Senior Technical Recruiter. Gap analysis. | Resume + JD chunks | Gap analysis JSON |
| Technical Specialist | Tests the hard skills the JD requires | Critical gaps, JD reqs | Technical cards, evaluations |
| Behavioral Specialist | STAR-based soft skills | Competencies, company brief | Behavioral cards, evaluations |
| Experience Auditor | Probes the user's own resume claims | Verification points, resume chunks | Experience cards, evaluations |
| Company Researcher | Company brief and company cards | Company name | Brief, company cards |
| Grading Agent | Readiness score and improvement plan | Full session history | Grade JSON |

### 1.2 AWS Services

| Component | Service |
| --- | --- |
| Agent runtime / memory | Bedrock AgentCore Runtime, AgentCore Memory |
| Identity | Amazon Cognito (OIDC/SAML federation) + AgentCore Identity |
| Shared State and stores | Amazon DynamoDB |
| Vector index (RAG) | Amazon Bedrock Knowledge Bases |
| File storage | Amazon S3 (resumes, JDs, audio) |
| Speech-to-text / text-to-speech | Amazon Transcribe (batch) / Amazon Polly |
| Async provisioning | Step Functions (parallel state) |
| Notifications | API Gateway WebSockets |
| Encryption | AWS KMS |

### 1.3 Workflow

1. **Ingestion:** The user uploads a resume (once per profile) and a JD (once per session). The Router calls the Profiler, which writes `gap_analysis` to session state.
2. **Provisioning:** The Router starts the Technical, Behavioral, Experience Auditor, and Company Researcher agents in parallel. Behavioral waits for the company brief. Each specialist writes cards to its tab, sets `tab_status = ready`, and the user gets a notification such as "Your Technical tab is ready."
3. **Interactive loop:** The user opens a tab, hears or reads a card, records an answer, and submits it. Audio goes to S3, then Transcribe. The transcript goes to the card's specialist, which returns an evaluation JSON. State is updated: card status, `topic_coverage`, difficulty, and an optional follow-up card.
4. **Synthesis:** When the user finishes or requests a review, the Router calls the Grading Agent, which writes the result to Grading History.

### 1.4 Rules

| Rule | Behavior |
| --- | --- |
| Learning Mode | Feedback after each card. A hint is available on request and sets `hint_used`. |
| Grill Mode | No feedback or hints shown. Feedback is stored as deferred and appears at Synthesis. |
| Adaptive difficulty | Each tab starts at intermediate. Two cleared cards in a row move up a level; two failed cards in a row move down. |
| Topic coverage | Updated in real time. Specialists skip covered topics or move to a new angle (for example, leadership instead of technical depth). |
| Grading | Harder cards are weighted more. Using a hint lowers that card's score slightly. |
| Resume update | Build a new index version in the background. Active sessions keep their version until the user accepts a refresh. Keep only the two most recent versions. |

## 2. Data Schema & Interface Contract

### 2.1 DynamoDB Tables

**UserProfile** (PK `user_id`)
`identity_provider`, `resume_s3_key`, `resume_version`, `verified_skills[]`, `preferences{default_mode, voice}`, `created_at`, `updated_at`

**SessionState** (PK `user_id`, SK `session_id`)
`job_title`, `company`, `title` (optional, user-set name), `jd_s3_key`, `index_version`, `gap_analysis{}`, `focus_topics{tab: [{topic_id, label, kind, critical, sources[]}]}` (Technical, Behavioral, Experience; built in code from the gap analysis), `focus{tab: {topic_ids[], count}}` and `focus_chosen_at` (the user's pick), `focus_task_token` (internal, never sent to a client), `company_brief{}`, `topic_coverage{topic: {status, agent}}`, `flashcards[]`, `backup_cards[]` (reserve Technical cards, never sent to the client), `validation_log{tab: entries[]}` (optional, Technical only, newest last, capped at 200), `difficulty{tab: level}`, `streak{tab: int}`, `mode (learning|grill)`, `tab_status{tab: awaiting_focus|provisioning|ready|in_progress|submitted}`, `last_active_at`
- GSI `user_id` + `last_active_at` serves as the session history list. Selecting an old session reloads its state.

**GradingHistory** (PK `user_id`, SK `graded_at`)
`session_id`, `readiness_score (0-100)`, `domain_scores{technical, behavioral, experience, company}` (a domain with no answered cards is null), `mode`, `rationale`, `improvement_plan{weaknesses[{domain, weakness, practice, retry_card_ids[]}]}`, `comparison{previous_count, change, delta, summary}`, `deferred_feedback[]`

**Vector index (Knowledge Bases)**
Chunks are split by resume or JD section. Metadata: `user_id`, `session_id` (JD only), `source_type (resume|jd)`, `version`. Every query filters on `user_id` and `version`. Retention keeps the two most recent versions.

### 2.2 Flashcard Object

```json
{
  "card_id": "tech-0007",
  "card_type": "technical | behavioral | experience | company",
  "difficulty": "basic | intermediate | advanced",
  "prompt_content": "One speakable question, under 40 words",
  "evaluation_criteria": ["3-5 must-have concepts"],
  "hint": "Points to the concept, never the answer",
  "hint_used": false,
  "context_pointer": "jd:session-42:requirements:3",
  "status": "not_started | in_progress | cleared | failed",
  "parent_card_id": null
}
```

Optional fields, set only when Technical card validation is on (`technical_validation` context key): `validation` (`valid | revised | replaced | backup | unverified`) and `sources[{url, published}]`. A card without them is valid, so stored sessions still pass.

### 2.3 Evaluation Result

```json
{
  "card_id": "tech-0007",
  "criteria_met": [],
  "criteria_missed": [],
  "outcome": "cleared | failed | follow_up",
  "score": 0,
  "feedback": "",
  "feedback_deferred": false,
  "follow_up_card": null,
  "topics_covered": []
}
```

### 2.4 Core API (REST + WebSocket)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | /profile/resume | Upload a resume and start indexing |
| POST | /sessions | Create a session from a JD |
| GET | /sessions | Session history |
| GET | /sessions/{id}/tabs/{tab}/cards | Cards for a tab. Optional `?include_audio=true` adds `prompt_audio_url` to each card. While the tab is not ready it also returns `progress {percent, step, updated_at}` |
| POST | /sessions/{id}/cards/{card_id}/answer | Start an answer: returns an upload form for the recorded audio (see below) |
| POST | /sessions/{id}/cards/{card_id}/hint | Request a hint (Learning Mode only) |
| PATCH | /sessions/{id} | Change the mode, rename the session (`title`), and/or set the focus topics and card count per tab (`focus`, `use_defaults`) |
| GET | /sessions/{id}/focus | Topics to pick from, the saved pick (`selected`) and card counts per tab, with `status` `not_ready`, `awaiting_focus` or `chosen`. Never returns topic sources or the task token |
| DELETE | /sessions/{id} | Delete one session, its grades, files and embeddings |
| POST | /sessions/{id}/tabs/{tab}/retry | Rebuild a failed or stalled tab. Rejected unless the tab is `failed` or stalled |
| POST | /sessions/{id}/tabs/{tab}/submit | Submit a tab when the user chooses: locks it and returns its score |
| POST | /sessions/{id}/index-refresh | Switch the session to the newest index version |
| POST | /sessions/{id}/grade | Start Synthesis |
| GET | /sessions/{id}/grades | Grades for a session, newest first, with the trend across sessions |
| DELETE | /profile | Delete the user's profile, sessions, grades, files and embeddings |
| WS | /notifications | Tab progress, tab ready, evaluation ready, evaluation failed, grading complete, re-index ready, and focus ready events |

**Answer upload.** `POST .../answer` takes `{content_type: "audio/webm"|"audio/wav", size_bytes, duration_seconds, attempt_id?}` (max 10 MB, 3 minutes) and returns `201 {attempt_id, upload: {method: "POST", url, fields, expires_in}, limits}`. The client posts the file as multipart form data to `upload.url` with every field in `upload.fields`, file last. The upload is the submit. The result arrives as an `evaluation_ready` or `evaluation_failed` event. Reusing an `attempt_id` after the upload has started returns 409.

**Events.** `focus_ready {session_id}` is sent when the topics are written and the build is waiting for the user's pick. `evaluation_ready` and `evaluation_failed` carry `session_id`, `card_id` and `attempt_id`. In Grill Mode the client only ever receives a neutral `received` status, never feedback. In Learning Mode `evaluation_ready` also carries `feedback_audio_url` and any follow-up card, including its `prompt_audio_url`.

**Progress.** While a tab is being built, ProvisionSession writes `tab_progress.<tab> = {percent, step, updated_at}` to the session as each stage finishes: 0% Getting started, 20% Planning your questions (Behavioral: Waiting for the company brief), 30% Company brief ready (Behavioral only), 45% Writing your questions, 85% Checking your questions, 100% Ready. The percent only goes up and reaches 100 only when the tab is ready. Each write sends `tab_progress {type, session_id, tab, percent, step}`. The cards route returns the same values as `progress`, so a client that was offline or reloaded reads it from there. Progress never carries card content or feedback, in either mode.

**Grading event.** `grading_complete` carries `{type, session_id, graded_at, status: "complete"|"failed", grade?, trend?, message?}`. `grade` is the stored GradingHistory item without `user_id`, with each deferred feedback entry cut to 300 characters. `trend` is up to 10 points `{graded_at, session_id, readiness_score}`, oldest first, including this grade. A failed run sends only a plain `message`. The event is a notification, not the source of truth: `GET /sessions/{id}/grades` returns the full stored grades.

**Retry.** `POST /sessions/{id}/tabs/{tab}/retry` returns `202 {session_id, tabs, status: "provisioning"}`, 404 for an unknown tab or another user's session, and 409 when the tab is neither `failed` nor stalled. A tab is stalled when its status is unset or `provisioning`, the session's JD index is ready, its progress (or the session, when it has no progress) has not changed for 6 minutes, and the session's own ProvisionSession execution is not running.

**Session reload.** There is no `GET /sessions/{id}`. `GET /sessions` lists summaries, and a past session reloads through the cards route, which also returns each tab's `difficulty`, `streak` and the session's `pending_index_version`.

**Index refresh.** `POST /sessions/{id}/index-refresh` takes no body and returns `200 {session_id, index_version}`, 404 for an unknown or another user's session, and 409 when there is no newer ready version. Cards already generated stay as they are. Whenever a new resume version finishes indexing, `pending_index_version` is set on the user's older sessions, even if the user is online, so a declined refresh is offered again at the next session open.

**Deletion.** `DELETE /profile` takes the user from the token only, starts the deletion workflow and returns `202 {status: "deleting"}`. A repeat request while it runs returns the same 202. The sign-in account in Cognito is not deleted in v1.

**Re-recording and tab submit.** Until a tab is submitted, the user can record a new answer to any card in it, including one that is already cleared or failed. The newest evaluated attempt is the one that counts for the card; earlier attempts stay in the history. A re-answer updates the card status and topic coverage but does not move the tab's streak or difficulty again. `POST /sessions/{id}/tabs/{tab}/submit` takes no body and is the user's choice: it is not gated on every card being answered, but needs at least one answered card (409 otherwise). It sets the tab to `submitted`, rejects new answers and hints on that tab (409), and returns `200 {session_id, tab, score, answered, skipped, feedback[]}`. The score is computed in code with the grading weights; unanswered cards are listed as skipped and excluded. In Grill Mode the response and the tab view now include that tab's deferred feedback. A submitted tab cannot be reopened. A repeat submit returns the same 200. When all four tabs are submitted, the UI offers the full grade (`POST /sessions/{id}/grade`), which stays available at any time.

**Session rename and delete.** `PATCH /sessions/{id}` takes `{mode?, title?, focus?, use_defaults?}` with at least one of them. `title` is plain text, trimmed, 1 to 80 characters; the session picker shows it and falls back to "job title at company". `DELETE /sessions/{id}` takes the user from the token only and returns `202 {session_id, status: "deleting"}`; a repeat request while it runs returns the same 202, and another user's or an unknown session returns 404. It stops the session's running provisioning, answer and grading runs, then deletes the SessionState row, the session's GradingHistory rows, its JD, audio, transcript and TTS files, and its JD chunks in the Knowledge Base. The resume and other sessions are untouched.

**Focus and card count.** After the Profiler, Technical, Behavioral and Experience wait in `awaiting_focus` while Company builds. `focus` is `{technical?|behavioral?|experience?: {topic_ids[], count}}`: each `topic_id` must exist in that tab's `focus_topics`, `count` is an integer from 4 to 24 (default 10), and Company or an unknown tab gives 400. `use_defaults: true` stores no topics and a count of 10 for the three tabs and cannot be combined with `focus`. While the session is `awaiting_focus`, a valid `focus` or `use_defaults` saves the pick and releases the build. After the build, a changed `focus` or count for a built tab rebuilds only that tab: unanswered cards are replaced, answered cards and their attempts stay, and the count means the new cards needed beyond the answered ones. A `submitted` tab or one that is still building returns 409, and a `failed` tab saves the pick and keeps it for the next retry. The build waits at most 7 days; an abandoned wait ends with the three tabs `failed` and the retry route restarts it. The response of a `focus` change adds `rebuilding: [tab]`. `GET /sessions/{id}/focus` returns `{status: "not_ready"|"awaiting_focus"|"chosen", topics{tab: [{topic_id, label, kind, critical}]}, selected{tab: [topic_id]}, counts{tab: n}, defaults{count: 10, min: 4, max: 24}}`; sources and the task token are never returned, and another user's session is 404.

**Guardrail.** The four card specialists and the Grading Agent run with `GUARDRAIL_ID` and `GUARDRAIL_VERSION`. Thresholds come from the CDK context keys `guardrail_grounding_threshold`, `guardrail_relevance_threshold` and `guardrail_filter_strength`.

### 2.5 UI

The UI is tab-based, not chat. Tabs: Technical, Behavioral, Experience, Company, plus a Results view. Each tab shows a card, a play-audio button, a record/submit button, a hint button (Learning Mode only), a feedback panel, and a progress indicator. A global mode toggle and a session picker sit at the top.
