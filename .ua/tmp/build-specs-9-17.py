import json, os
root = "/Users/mosesye/Desktop/Personal Work/AI_Applications/Interview_coach"
d = json.load(open(f"{root}/.ua/intermediate/batches.json"))
cat = {f['path']: f['fileCategory'] for b in d['batches'] for f in b['files']}
pref = {'code':'file','script':'file','markup':'file','docs':'document','config':'config'}
def nid(p):
    c = cat[p]
    if c == 'data':
        return ('schema' if p.endswith('.schema.json') else 'config') + ':' + p
    return pref.get(c, 'file') + ':' + p
S = ".kiro/specs/"
specs = {
 9: ("01-infrastructure", {
   "design": ("Design for the CDK infrastructure spec: six stacks (Security, Identity, Data, Storage, Knowledge, Api) wired through constructor props, user_id-prefix access control, and snapshot plus cdk-nag testing.", ["documentation","design-spec","infrastructure","aws-cdk","tenant-isolation"], ["infra/app.py","infra/stacks/security.py","infra/stacks/identity.py","infra/stacks/data.py","infra/stacks/storage.py","infra/stacks/knowledge.py","infra/stacks/api.py","infra/nag.py","infra/tenancy.py"]),
   "requirements": ("EARS-style requirements for the shared AWS infrastructure: Cognito with OIDC/SAML, three DynamoDB tables, KMS-encrypted S3 bucket, Bedrock Knowledge Base, REST and WebSocket APIs, and least-privilege roles.", ["documentation","requirements","infrastructure","security","aws-cdk"], ["infra/app.py","infra/config.py","infra/iam_helpers.py",".kiro/steering/tech.md"]),
   "tasks": ("Completed task checklist for building the infra CDK app, from scaffolding and per-stack work to least-privilege helpers, cdk-nag tenancy tests, and synth/diff only.", ["documentation","task-list","infrastructure","aws-cdk"], ["infra/app.py","infra/iam_helpers.py","infra/nag.py"]),
 }),
 10: ("02-ingestion-indexing", {
   "design": ("Design for resume and JD ingestion: upload Lambda, S3-triggered indexer with a custom section splitter and stable chunk ids, ingestion-job polling, retention cleanup, and the shared retrieve() helper.", ["documentation","design-spec","ingestion","knowledge-base","retrieval"], ["services/ingestion/handlers.py","services/ingestion/indexer.py","services/ingestion/split.py","services/ingestion/extract.py","services/ingestion/retention.py","agents/shared/retrieval.py"]),
   "requirements": ("Requirements for document upload, versioning, section chunking with metadata, retention of two resume versions, failure handling, and a retrieval helper that always filters on user_id and version.", ["documentation","requirements","ingestion","retrieval","tenant-isolation"], ["services/ingestion/handlers.py","agents/shared/retrieval.py"]),
   "tasks": ("Completed task checklist for text extraction, section splitting, upload handlers, the indexing Lambda, reindex_ready notifications, retention cleanup, and the retrieve() helper.", ["documentation","task-list","ingestion","indexing"], ["services/ingestion/extract.py","services/ingestion/split.py","services/ingestion/indexer.py","services/ingestion/notify.py","services/ingestion/retention.py","infra/stacks/ingestion.py"]),
 }),
 11: ("03-profiler-agent", {
   "design": ("Design for the Profiler agent: layout of agents/profiler and agents/shared, context-bound retrieval tools, schema and source-citation validation, and user-scoped gap analysis writes.", ["documentation","design-spec","ai-agent","gap-analysis","validation"], ["agents/profiler/agent.py","agents/profiler/tools.py","agents/shared/validate.py","agents/shared/state.py","agents/shared/retrieval.py"]),
   "requirements": ("Requirements for the Profiler agent: retrieve resume and JD chunks, return a schema-validated gap analysis citing real chunk ids, retry once on invalid output, and run on AgentCore or locally.", ["documentation","requirements","ai-agent","gap-analysis"], ["agents/profiler/agent.py",".kiro/steering/agent-prompts.md"]),
   "tasks": ("Completed task checklist for the Profiler: validator and schema, state helpers, context-bound tools, verbatim prompt, retrying entrypoint, golden fixtures, and AgentCore config.", ["documentation","task-list","ai-agent","bedrock-agentcore"], ["agents/shared/validate.py","agents/shared/state.py","agents/profiler/tools.py","agents/profiler/local.py","agents/profiler/agentcore.yaml"]),
 }),
 12: ("04-router-provisioning", {
   "design": ("Design for session provisioning: the ProvisionSession Step Functions machine with parallel specialist branches, per-tab idempotent retry, a thin Router agent, coded difficulty rules, and user-scoped WebSocket notifications.", ["documentation","design-spec","orchestration","step-functions","ai-agent"], ["infra/stacks/provisioning.py","services/provisioning/handlers.py","services/provisioning/retry.py","services/provisioning/notify.py","agents/router/agent.py","agents/router/tools.py","agents/shared/difficulty.py"]),
   "requirements": ("Requirements for routing and provisioning: indexer-started state machine, parallel specialist branches with Behavioral waiting on Company, scoped briefs, tab status events, per-tab idempotent failure handling, and mode changes.", ["documentation","requirements","orchestration","ai-agent"], ["agents/router/agent.py","services/provisioning/retry.py",".kiro/steering/agent-prompts.md"]),
   "tasks": ("Completed task checklist for difficulty rules, state helpers, the Router agent and brief builder, specialist stubs, the ProvisionSession state machine, WriteTab and WebSocket Lambdas, and isolation tests.", ["documentation","task-list","orchestration","step-functions"], ["agents/shared/difficulty.py","agents/shared/state.py","agents/router/brief.py","agents/stubs/specialists.py","infra/stacks/provisioning.py"]),
 }),
 13: ("05-experience-auditor-contract", {
   "design": ("Design for the shared Specialist base class (prompt plus contract, generate and evaluate, code-side post-checks, id assignment, forced feedback_deferred) and the Experience Auditor built on it.", ["documentation","design-spec","ai-agent","flashcards","validation"], ["agents/shared/specialist.py","agents/shared/contract.py","agents/shared/postchecks.py","agents/experience_auditor/agent.py","agents/experience_auditor/tools.py"]),
   "requirements": ("Requirements for Flashcard and Evaluation Result schemas, the shared specialist contract, and the Experience Auditor's card generation, evaluation outcomes, follow-up cards, and mode-specific feedback.", ["documentation","requirements","ai-agent","flashcards","schema-definition"], ["agents/shared/contract.py","agents/experience_auditor/agent.py",".kiro/steering/agent-prompts.md"]),
   "tasks": ("Task checklist for schemas, contract loader, Specialist base, post-checks, Experience Auditor, follow-up cards and fixtures; the final review checkpoint is still open.", ["documentation","task-list","ai-agent","flashcards"], ["agents/shared/specialist.py","agents/shared/postchecks.py","agents/experience_auditor/agent.py"]),
 }),
 14: ("06-voice-answer-loop", {
   "design": ("Design for the voice answer loop: presigned upload, the EvaluateAnswer state machine (Transcribe, evaluate, ApplyResult, notify), where each rule lives, Polly caching, and failure handling.", ["documentation","design-spec","voice","step-functions","transcription"], ["services/voice/handlers.py","services/voice/audio.py","services/voice/tts.py","services/voice/views.py","agents/shared/difficulty.py","infra/stacks/voice.py"]),
   "requirements": ("Requirements for recorded answers: audio upload limits, Transcribe evaluation, adaptive difficulty streaks, Learning vs Grill feedback, hint gating, Polly audio, failure recovery, retention, and idempotency.", ["documentation","requirements","voice","adaptive-difficulty"], ["services/voice/handlers.py","services/voice/tts.py"]),
   "tasks": ("Completed task checklist for the answer upload handler, EvaluateAnswer state machine, idempotent ApplyResult, Grill response builder, hint gate, Polly cache, failure paths, retention and CDK wiring.", ["documentation","task-list","voice","step-functions"], ["services/voice/handlers.py","services/voice/views.py","services/voice/tts.py","infra/stacks/voice.py"]),
 }),
 15: ("07-frontend", {
   "design": ("Design for the Vite/React frontend: folder structure, server-as-source-of-truth state, schema-generated types, API-enforced Grill privacy, MediaRecorder recording, MSW mocks, and Vitest/Playwright testing.", ["documentation","design-spec","frontend","react","testing"], ["frontend/src/api/client.ts","frontend/src/auth/auth.ts","frontend/src/state/store.ts","frontend/src/components/Recorder.tsx","frontend/src/mocks/fixtures.ts","frontend/scripts/gen-types.mjs"]),
   "requirements": ("Requirements for the tab-based UI: Cognito sign-in, tab states and ready notifications, one-card-at-a-time practice, mode-gated hints and feedback, recording rules, onboarding, session picker, and WCAG 2.1 AA.", ["documentation","requirements","frontend","accessibility"], ["frontend/src/App.tsx","frontend/src/pages/Practice.tsx","frontend/src/pages/Onboarding.tsx","frontend/src/components/TabBar.tsx","frontend/src/components/HintButton.tsx"]),
   "tasks": ("Completed task checklist for scaffolding, MSW mocks, auth, app shell, onboarding, WebSocket toasts, tab states, CardView, Recorder, answer flow, Results placeholder, Playwright, and hosting config.", ["documentation","task-list","frontend","react"], ["frontend/src/main.tsx","frontend/src/components/CardView.tsx","frontend/src/components/Toasts.tsx","frontend/src/pages/Results.tsx","infra/stacks/hosting.py"]),
 }),
 16: ("08-specialists-and-grading", {
   "design": ("Design for the Technical, Behavioral and Company Researcher specialists with their tools and brief fields, plus the grading pipeline where code computes scores and the Grading Agent writes rationale and plan.", ["documentation","design-spec","ai-agent","grading","scoring"], ["agents/technical/agent.py","agents/behavioral/agent.py","agents/company_researcher/agent.py","agents/company_researcher/search.py","agents/grading/scoring.py","agents/grading/agent.py","agents/grading/feedback.py"]),
   "requirements": ("Requirements for the remaining specialists (technical, behavioral, company cards and sourced company brief) and for grading: difficulty weights, hint penalty, improvement plan, history comparison, and Results view.", ["documentation","requirements","ai-agent","grading"], ["agents/grading/agent.py","services/grading/handlers.py","frontend/src/pages/Results.tsx",".kiro/steering/agent-prompts.md"]),
   "tasks": ("Completed task checklist for the three specialists, company brief schema and null search provider, stub replacement, grade schema, scoring, Grading Agent, deferred feedback, grade handler, and Results trend chart.", ["documentation","task-list","ai-agent","grading"], ["agents/grading/scoring.py","services/grading/handlers.py","agents/company_researcher/search.py"]),
 }),
 17: ("09-history-reindex-isolation", {
   "design": ("Design for session history via the GSI, the reindex_ready refresh flow, the DELETE /profile deletion workflow, Bedrock Guardrails in the specialist base, and the tenant isolation test strategy.", ["documentation","design-spec","tenant-isolation","guardrails","data-deletion"], ["services/deletion/handlers.py","agents/shared/guardrail.py","agents/shared/state.py","infra/stacks/deletion.py","frontend/src/components/RefreshDialog.tsx"]),
   "requirements": ("Requirements for session history and reload, re-index refresh, full user data deletion, Bedrock Guardrails on outputs, and tests and lint ensuring user A can never touch user B's data.", ["documentation","requirements","tenant-isolation","security"], ["services/deletion/handlers.py","agents/shared/guardrail.py"]),
   "tasks": ("Completed task checklist for session listing and reload, last_active_at updates, index refresh, refresh dialog, deletion workflow, guardrail integration, isolation test matrices, and the user-scope lint.", ["documentation","task-list","tenant-isolation","testing"], ["frontend/src/components/RefreshDialog.tsx","services/deletion/handlers.py","agents/shared/guardrail.py","infra/stacks/deletion.py"]),
 }),
}
for bi, (folder, docs) in specs.items():
    nodes, edges = [], []
    for kind in ["design","requirements","tasks"]:
        p = f"{S}{folder}/{kind}.md"
        assert cat[p] == 'docs', p
        summ, tags, targets = docs[kind]
        nodes.append({"id": f"document:{p}", "type":"document", "name": f"{kind}.md", "filePath": p,
                      "summary": summ, "tags": tags, "complexity":"simple"})
        for t in targets:
            assert t in cat, t
            edges.append({"source": f"document:{p}", "target": nid(t), "type":"documents" if not t.startswith('.kiro/') else "related",
                          "direction":"forward", "weight": 0.5})
    # intra-spec links
    for a, b in [("requirements","design"),("tasks","requirements"),("tasks","design")]:
        edges.append({"source": f"document:{S}{folder}/{a}.md", "target": f"document:{S}{folder}/{b}.md", "type":"related","direction":"forward","weight":0.5})
    json.dump({"nodes":nodes,"edges":edges}, open(f"{root}/.ua/intermediate/batch-{bi}.json","w"), indent=1)
    print(bi, len(nodes), len(edges), sorted({e['target'].split(':')[0] for e in edges}))
