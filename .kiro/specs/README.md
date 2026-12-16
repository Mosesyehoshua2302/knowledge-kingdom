# Interview Coach: spec index

One spec per build step from `.kiro/steering/structure.md`. Each folder has `requirements.md`, `design.md` and `tasks.md`. Work them in order; the "Needs" column lists hard dependencies.

| #   | Spec                             | Needs                 | Delivers                                                                                                                                                         |
| --- | -------------------------------- | --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 01  | `01-infrastructure`              | none                  | CDK app: Cognito, DynamoDB, S3, KMS, Knowledge Base, API Gateway shell                                                                                           |
| 02  | `02-ingestion-indexing`          | 01                    | Resume/JD upload, chunking, versioned index, two-version retention                                                                                               |
| 03  | `03-profiler-agent`              | 01, 02                | Profiler on AgentCore, gap analysis schema and validator                                                                                                         |
| 04  | `04-router-provisioning`         | 03                    | Router, Step Functions parallel provisioning, tab status, WebSocket notifications                                                                                |
| 05  | `05-experience-auditor-contract` | 04                    | Shared Specialist Contract, Flashcard and Evaluation schemas, Experience Auditor (first end-to-end tab)                                                          |
| 06  | `06-voice-answer-loop`           | 05                    | Record, S3, Transcribe, evaluate, state update, Polly, adaptive difficulty, hints, modes                                                                         |
| 07  | `07-frontend`                    | 04, 06 (API contract) | Tabbed flashcard UI, mode toggle, hint button, notifications                                                                                                     |
| 08  | `08-specialists-and-grading`     | 05, 06                | Technical, Behavioral, Company Researcher, Grading Agent, Results view                                                                                           |
| 09  | `09-history-reindex-isolation`   | 02, 08                | Session history, re-index refresh prompt, deletion, tenant-isolation tests, guardrails                                                                           |
| 10  | `10-focus-topics-and-card-count` | 03, 04, 05, 08        | Built, not yet deployed. Pick focus topics per tab from the Profiler output and a card count per tab (4 to 24) before Technical, Behavioral and Experience build |

Step 07 can start once the API paths in `tech.md` section 2.4 are stubbed; it does not need 05 or 06 finished.

## Assumptions (change if wrong)

- Python 3.12 for CDK, agents and services. React + TypeScript (Vite) for the frontend.
- Agent framework: Strands Agents on AgentCore Runtime, Claude models through Bedrock. The model ID is a config value, not hard-coded.
- One AWS account per environment (dev, prod). Nothing is deployed by these specs; `cdk deploy` happens only when you ask for it.
- Agent prompts are used verbatim from `.kiro/steering/agent-prompts.md`. Code loads them from files under each agent folder, copied from that steering file.

## Decisions

1. Company news: `search_web` is a pluggable tool with a null provider in v1. News facts are marked unknown until a provider is chosen.
2. File types: PDF, DOCX and plain text, max 4 MB (a base64 body in a Lambda request caps out near 4.4 MB; a presigned S3 upload could raise it later).
3. Guardrails: Bedrock Guardrails on specialist and grading output.
4. Transcript is stored beside the evaluation record, not inside the Evaluation Result schema.
5. Deleting a profile also deletes Grading History.
6. Two routes added to `tech.md` 2.4: `POST /sessions/{id}/index-refresh` and `DELETE /profile`.

## Build rules every spec inherits

- Every data access function takes `user_id` (and `session_id` where it applies) as a required argument.
- Agent outputs are strict JSON, validated against `agents/shared/schemas/` before any state write.
- Specialists never call each other. They talk only through the Router and Shared State.
- Do not change architecture, schemas or prompts without asking.
