---
inclusion: always
---

# Structure: Repository Layout and Build Order

## Suggested repository layout
```
interview_coach/
├── .kiro/
│   ├── steering/          # product, tech, structure, agent-prompts
│   └── specs/             # one Kiro spec per build step
├── infra/                 # AWS CDK app (Cognito, DynamoDB, S3, KMS, Knowledge Base, Step Functions, API Gateway)
├── agents/
│   ├── router/
│   ├── profiler/
│   ├── technical/
│   ├── behavioral/
│   ├── experience_auditor/
│   ├── company_researcher/
│   ├── grading/
│   └── shared/            # specialist contract, JSON schemas, validators
├── services/
│   ├── api/               # REST + WebSocket handlers
│   ├── ingestion/         # resume/JD upload, chunking, index versioning
│   └── voice/             # S3 upload, Transcribe, Polly
├── frontend/              # tabbed flashcard UI
└── tests/                 # unit, integration, tenant-isolation tests
```

## Conventions
- One folder per agent: its system prompt file, tool definitions, and tests.
- JSON schemas for Flashcard, Evaluation Result, Gap Analysis and Grade live in `agents/shared/schemas/` and are validated before any state write.
- Every data access function takes `user_id` (and `session_id` where it applies) as a required argument.

## 4. Suggested Build Order (Kiro tasks)

1. Infrastructure as code (CDK): Cognito with OIDC/SAML, DynamoDB tables, S3, KMS, Knowledge Base.
2. Resume and JD upload with indexing and versioning (two-version retention).
3. Profiler agent on AgentCore with JSON schema validation.
4. Router with a Step Functions parallel provisioning flow.
5. Experience Auditor plus the Shared Specialist Contract (first end-to-end tab).
6. Voice: record, upload to S3, Transcribe, evaluate, update state.
7. Frontend: tabs, flashcards, mode toggle, hint button, notifications.
8. Remaining specialists, then the Grading Agent and Results view.
9. Session history, re-index refresh prompt, and tests for tenant isolation.
