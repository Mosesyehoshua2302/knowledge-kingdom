# AI Interview Coach – Technical Specification

Version: 1.0

Owner: Moses Yehoshua

Date: December 4, 2026

## 1\. Overview

The AI Interview Coach is a reusable, multi-tenant platform that prepares users for a specific job. A user builds a profile from their resume, submits a job description, and receives a tailored, voice-enabled practice program. A team of specialist agents running on Amazon Bedrock AgentCore analyzes the fit between resume and role, generates domain-specific flashcards, interviews the user, and grades readiness over time.

### Goals

-   Tailor preparation to each job description and each user's real experience.
    
-   Grill users on both role requirements and their own resume claims.
    
-   Support two practice styles: coached learning and realistic interview simulation.
    
-   Track improvement across sessions and job applications.
    
-   Build on proven patterns (Router-Specialist, hub-and-spoke orchestration, RAG) and iterate from there.
    

### Non-goals (v1)

-   Job search, applications, or recruiter integrations.
    
-   Salary negotiation coaching.
    
-   Live human interviewer marketplace.
    

## 2\. Key Capabilities

<table data-table-id="bc8c150647da427a-80" style="min-width: 50px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Capability</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>Federated sign-in</p></td><td colspan="1" rowspan="1"><p>OIDC and SAML federation with common identity providers (Google, Yahoo, enterprise IdPs).</p></td></tr><tr><td colspan="1" rowspan="1"><p>User profile</p></td><td colspan="1" rowspan="1"><p>Persistent profile built from the uploaded resume, verified skills, and preferences.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Gap analysis</p></td><td colspan="1" rowspan="1"><p>Resume-to-JD scoring with matched skills, critical gaps, and verification points.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Domain tabs</p></td><td colspan="1" rowspan="1"><p>Separate practice tabs: Technical, Behavioral, Experience, Company.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Dynamic flashcards</p></td><td colspan="1" rowspan="1"><p>Cards generated per domain from the gap analysis and RAG context.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Voice answers</p></td><td colspan="1" rowspan="1"><p>Users answer cards verbally; speech is transcribed and evaluated.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Mode toggle</p></td><td colspan="1" rowspan="1"><p>Learning Mode (real-time feedback) and Grill Mode (simulation, deferred feedback).</p></td></tr><tr><td colspan="1" rowspan="1"><p>Readiness scoring</p></td><td colspan="1" rowspan="1"><p>Final readiness score and improvement plan per session.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Session history</p></td><td colspan="1" rowspan="1"><p>Users can add new job descriptions and return to any previous one.</p></td></tr><tr><td colspan="1" rowspan="1"><p>Progress tracking</p></td><td colspan="1" rowspan="1"><p>Grading history shows improvement over time.</p></td></tr></tbody></table>

## 3\. System Architecture

### 3.1 Pattern: Hub-and-Spoke (Router-Specialist)

The Router Agent is the hub. Specialist agents are spokes. Specialists never call each other directly; they communicate only through the Router and the Shared State. This keeps each agent's prompt narrow, makes behavior predictable, and lets specialists be added or replaced independently.

```mermaid
flowchart TD
    U["User (Web UI + Voice)"] --> API["API Layer"]
    API --> R["Router Agent (Orchestrator)"]
    R --> P["Profiler Agent"]
    R --> T["Technical Specialist"]
    R --> B["Behavioral Specialist"]
    R --> E["Experience Auditor"]
    R --> C["Company Researcher"]
    R --> G["Grading Agent"]
    R <--> S["Shared Session State"]
    P <--> S
    T <--> S
    B <--> S
    E <--> S
    C <--> S
    G <--> S
    T --> V["Versioned Vector Index (RAG)"]
    B --> V
    E --> V
    P --> V
```

### 3.2 Agent Roles

<table data-table-id="ad03b40c051b4354-81" style="min-width: 100px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Agent</p></th><th colspan="1" rowspan="1"><p>Role</p></th><th colspan="1" rowspan="1"><p>Inputs</p></th><th colspan="1" rowspan="1"><p>Outputs</p></th></tr><tr><td colspan="1" rowspan="1"><p>Router</p></td><td colspan="1" rowspan="1"><p>Orchestrator and state manager. Starts workstreams, routes turns, enforces mode rules, notifies the user when tabs are ready.</p></td><td colspan="1" rowspan="1"><p>User events, Shared State</p></td><td colspan="1" rowspan="1"><p>Task assignments, notifications, state updates</p></td></tr><tr><td colspan="1" rowspan="1"><p>Profiler</p></td><td colspan="1" rowspan="1"><p>Senior Technical Recruiter. Parses resume and JD, performs gap analysis.</p></td><td colspan="1" rowspan="1"><p>Resume, JD</p></td><td colspan="1" rowspan="1"><p>Structured JSON gap analysis</p></td></tr><tr><td colspan="1" rowspan="1"><p>Technical Specialist</p></td><td colspan="1" rowspan="1"><p>Tests hard skills the role requires.</p></td><td colspan="1" rowspan="1"><p>Critical gaps, JD requirements, RAG context</p></td><td colspan="1" rowspan="1"><p>Technical flashcards, evaluations</p></td></tr><tr><td colspan="1" rowspan="1"><p>Behavioral Specialist</p></td><td colspan="1" rowspan="1"><p>Tests soft skills and situational judgment.</p></td><td colspan="1" rowspan="1"><p>JD competencies, company values</p></td><td colspan="1" rowspan="1"><p>Behavioral flashcards, evaluations</p></td></tr><tr><td colspan="1" rowspan="1"><p>Experience Auditor</p></td><td colspan="1" rowspan="1"><p>Grills the user on their own resume claims ("How exactly did you implement X?").</p></td><td colspan="1" rowspan="1"><p>Verification points, resume RAG chunks</p></td><td colspan="1" rowspan="1"><p>Experience flashcards, evaluations</p></td></tr><tr><td colspan="1" rowspan="1"><p>Company Researcher</p></td><td colspan="1" rowspan="1"><p>Gathers company context: mission, values, products, recent news.</p></td><td colspan="1" rowspan="1"><p>Company name from JD</p></td><td colspan="1" rowspan="1"><p>Company brief, company flashcards</p></td></tr><tr><td colspan="1" rowspan="1"><p>Grading Agent</p></td><td colspan="1" rowspan="1"><p>Aggregates all card results into a readiness score and plan.</p></td><td colspan="1" rowspan="1"><p>Session history, card outcomes</p></td><td colspan="1" rowspan="1"><p>Readiness score, improvement plan</p></td></tr></tbody></table>

### 3.3 Infrastructure Layer

<table data-table-id="ea6b3e2f98464f27-82" style="min-width: 75px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Component</p></th><th colspan="1" rowspan="1"><p>Purpose</p></th><th colspan="1" rowspan="1"><p>Suggested AWS service</p></th></tr><tr><td colspan="1" rowspan="1"><p>Agent runtime</p></td><td colspan="1" rowspan="1"><p>Host and scale the agents</p></td><td colspan="1" rowspan="1"><p>Amazon Bedrock AgentCore Runtime</p></td></tr><tr><td colspan="1" rowspan="1"><p>Agent memory</p></td><td colspan="1" rowspan="1"><p>Short and long-term session context</p></td><td colspan="1" rowspan="1"><p>AgentCore Memory</p></td></tr><tr><td colspan="1" rowspan="1"><p>Identity</p></td><td colspan="1" rowspan="1"><p>OIDC/SAML federation, user pools</p></td><td colspan="1" rowspan="1"><p>Amazon Cognito + AgentCore Identity</p></td></tr><tr><td colspan="1" rowspan="1"><p>Shared State</p></td><td colspan="1" rowspan="1"><p>Fast real-time coordination</p></td><td colspan="1" rowspan="1"><p>Amazon DynamoDB (optionally ElastiCache for hot state)</p></td></tr><tr><td colspan="1" rowspan="1"><p>Vector index</p></td><td colspan="1" rowspan="1"><p>RAG over resumes and JDs</p></td><td colspan="1" rowspan="1"><p>Amazon Bedrock Knowledge Bases (v1)</p></td></tr><tr><td colspan="1" rowspan="1"><p>Document storage</p></td><td colspan="1" rowspan="1"><p>Raw resume and JD files</p></td><td colspan="1" rowspan="1"><p>Amazon S3</p></td></tr><tr><td colspan="1" rowspan="1"><p>Speech-to-text</p></td><td colspan="1" rowspan="1"><p>Transcribe verbal answers</p></td><td colspan="1" rowspan="1"><p>Amazon Transcribe (batch for v1; streaming later)</p></td></tr><tr><td colspan="1" rowspan="1"><p>Text-to-speech</p></td><td colspan="1" rowspan="1"><p>Read cards and feedback aloud</p></td><td colspan="1" rowspan="1"><p>Amazon Polly</p></td></tr><tr><td colspan="1" rowspan="1"><p>Notifications</p></td><td colspan="1" rowspan="1"><p>"Your Technical tab is ready"</p></td><td colspan="1" rowspan="1"><p>WebSockets via API Gateway, or AppSync subscriptions</p></td></tr><tr><td colspan="1" rowspan="1"><p>Async jobs</p></td><td colspan="1" rowspan="1"><p>Parallel specialist provisioning</p></td><td colspan="1" rowspan="1"><p>Step Functions or EventBridge + SQS</p></td></tr></tbody></table>

## 4\. Data Schema

The platform separates permanent user data from per-job session data. A traditional database holds facts and state; the vector index holds embeddings for retrieval.

### 4.1 User Profile Store (persistent)

<table data-table-id="bd4785ba9e194aee-83" style="min-width: 75px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Field</p></th><th colspan="1" rowspan="1"><p>Type</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>user_id</p></td><td colspan="1" rowspan="1"><p>string (PK)</p></td><td colspan="1" rowspan="1"><p>Federated identity subject</p></td></tr><tr><td colspan="1" rowspan="1"><p>identity_provider</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Google, Yahoo, enterprise IdP</p></td></tr><tr><td colspan="1" rowspan="1"><p>resume_s3_key</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Pointer to latest resume file</p></td></tr><tr><td colspan="1" rowspan="1"><p>resume_version</p></td><td colspan="1" rowspan="1"><p>number</p></td><td colspan="1" rowspan="1"><p>Current resume version</p></td></tr><tr><td colspan="1" rowspan="1"><p>verified_skills</p></td><td colspan="1" rowspan="1"><p>list</p></td><td colspan="1" rowspan="1"><p>Skills confirmed through cleared cards</p></td></tr><tr><td colspan="1" rowspan="1"><p>preferences</p></td><td colspan="1" rowspan="1"><p>map</p></td><td colspan="1" rowspan="1"><p>Default mode, voice settings</p></td></tr><tr><td colspan="1" rowspan="1"><p>created_at / updated_at</p></td><td colspan="1" rowspan="1"><p>timestamp</p></td><td colspan="1" rowspan="1"><p>Audit fields</p></td></tr></tbody></table>

### 4.2 Session State Store (per job description)

Document store (DynamoDB), keyed by user\_id and session\_id.

<table data-table-id="948c7f0ad00e48ff-84" style="min-width: 75px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Field</p></th><th colspan="1" rowspan="1"><p>Type</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>session_id</p></td><td colspan="1" rowspan="1"><p>string (SK)</p></td><td colspan="1" rowspan="1"><p>One per job description</p></td></tr><tr><td colspan="1" rowspan="1"><p>job_title / company</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>From the JD</p></td></tr><tr><td colspan="1" rowspan="1"><p>jd_s3_key</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Pointer to JD text</p></td></tr><tr><td colspan="1" rowspan="1"><p>index_version</p></td><td colspan="1" rowspan="1"><p>number</p></td><td colspan="1" rowspan="1"><p>Vector index version this session reads</p></td></tr><tr><td colspan="1" rowspan="1"><p>gap_analysis</p></td><td colspan="1" rowspan="1"><p>map</p></td><td colspan="1" rowspan="1"><p>Profiler JSON output</p></td></tr><tr><td colspan="1" rowspan="1"><p>topic_coverage</p></td><td colspan="1" rowspan="1"><p>map</p></td><td colspan="1" rowspan="1"><p>Topic to status and owning agent</p></td></tr><tr><td colspan="1" rowspan="1"><p>flashcards</p></td><td colspan="1" rowspan="1"><p>list</p></td><td colspan="1" rowspan="1"><p>Card objects and status</p></td></tr><tr><td colspan="1" rowspan="1"><p>mode</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>learning or grill</p></td></tr><tr><td colspan="1" rowspan="1"><p>tab_status</p></td><td colspan="1" rowspan="1"><p>map</p></td><td colspan="1" rowspan="1"><p>Per-tab: provisioning, ready, in progress, complete</p></td></tr><tr><td colspan="1" rowspan="1"><p>last_active_at</p></td><td colspan="1" rowspan="1"><p>timestamp</p></td><td colspan="1" rowspan="1"><p>For session history ordering</p></td></tr></tbody></table>

The Session History Index is a query over this table by user\_id, ordered by last\_active\_at. Selecting a past session reloads its state into the Router.

### 4.3 Versioned Vector Index (RAG)

-   Embeddings of resume sections and JD sections, chunked by section (role, project, bullet).
    
-   Metadata on every chunk: user\_id, session\_id (for JDs), source type, version.
    
-   All queries are filtered by user\_id to enforce tenant isolation.
    
-   Retention policy: keep only the two most recent versions per user. The newest serves the active session; the previous one is a fallback and comparison point.
    

### 4.4 Grading History Store

<table data-table-id="f590101b618b4b55-85" style="min-width: 75px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Field</p></th><th colspan="1" rowspan="1"><p>Type</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>user_id</p></td><td colspan="1" rowspan="1"><p>string (PK)</p></td><td colspan="1" rowspan="1"><p>Owner</p></td></tr><tr><td colspan="1" rowspan="1"><p>graded_at</p></td><td colspan="1" rowspan="1"><p>timestamp (SK)</p></td><td colspan="1" rowspan="1"><p>When the grade was produced</p></td></tr><tr><td colspan="1" rowspan="1"><p>session_id</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Related job session</p></td></tr><tr><td colspan="1" rowspan="1"><p>readiness_score</p></td><td colspan="1" rowspan="1"><p>number</p></td><td colspan="1" rowspan="1"><p>0 to 100</p></td></tr><tr><td colspan="1" rowspan="1"><p>domain_scores</p></td><td colspan="1" rowspan="1"><p>map</p></td><td colspan="1" rowspan="1"><p>Technical, Behavioral, Experience, Company</p></td></tr><tr><td colspan="1" rowspan="1"><p>mode</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Learning or Grill</p></td></tr><tr><td colspan="1" rowspan="1"><p>improvement_plan</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Grading Agent output</p></td></tr></tbody></table>

### 4.5 Resume Updates and Re-indexing

1.  User uploads a new resume; the profile store records the new file and increments resume\_version.
    
2.  A background job builds a new index version. Active sessions keep reading the old version so their conversations stay consistent.
    
3.  When the new version is ready, the Router asks the user whether to refresh open sessions.
    
4.  On yes, the session's index\_version pointer switches to the new version.
    
5.  A cleanup job deletes versions older than the two most recent.
    

## 5\. Interface Contract

### 5.1 UI Model

The UI is tab-based, not a chat. Each domain (Technical, Behavioral, Experience, Company) has its own tab. Specialists populate tabs in the background, and the user is notified when each tab is ready. Inside a tab, the user works through flashcards and answers each one verbally.

### 5.2 Flashcard Object

<table data-table-id="37c5ac599a54000-86" style="min-width: 75px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Field</p></th><th colspan="1" rowspan="1"><p>Type</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>card_id</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Unique card identifier</p></td></tr><tr><td colspan="1" rowspan="1"><p>card_type</p></td><td colspan="1" rowspan="1"><p>enum</p></td><td colspan="1" rowspan="1"><p>technical, behavioral, experience, company; decides the tab</p></td></tr><tr><td colspan="1" rowspan="1"><p>prompt_content</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>The question, code snippet, diagram, or resume bullet shown and read aloud</p></td></tr><tr><td colspan="1" rowspan="1"><p>evaluation_criteria</p></td><td colspan="1" rowspan="1"><p>list</p></td><td colspan="1" rowspan="1"><p>Hidden must-have concepts and keywords used to decide if the card is cleared</p></td></tr><tr><td colspan="1" rowspan="1"><p>context_pointer</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Reference to the RAG chunk (resume or JD section) that generated the card</p></td></tr><tr><td colspan="1" rowspan="1"><p>status</p></td><td colspan="1" rowspan="1"><p>enum</p></td><td colspan="1" rowspan="1"><p>not_started, in_progress, cleared, failed</p></td></tr><tr><td colspan="1" rowspan="1"><p>parent_card_id</p></td><td colspan="1" rowspan="1"><p>string</p></td><td colspan="1" rowspan="1"><p>Set when this is a follow-up "deep dive" card</p></td></tr><tr><td colspan="1" rowspan="1"><p data-cell-version="1">difficulty</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">enum</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">basic, intermediate, advanced; set by the Router's adaptive rule</p></td></tr><tr><td colspan="1" rowspan="1"><p data-cell-version="1">hint</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">string</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">Learning Mode only, shown on request; points to the concept, never the answer</p></td></tr><tr><td colspan="1" rowspan="1"><p data-cell-version="1">hint_used</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">boolean</p></td><td colspan="1" rowspan="1"><p data-cell-version="1">True when the user asked for the hint; lowers the card's score slightly</p></td></tr></tbody></table>

Example:

```json
{
  "card_id": "tech-0007",
  "card_type": "technical",
  "difficulty": "intermediate",
  "prompt_content": "How would you design Lambda concurrency limits for a spiky event workload?",
  "evaluation_criteria": ["reserved concurrency", "provisioned concurrency", "SQS buffering", "throttling"],
  "hint": "Think about what absorbs bursts before they reach the function.",
  "hint_used": false,
  "context_pointer": "jd:session-42:requirements:3",
  "status": "not_started",
  "parent_card_id": null
}
```

### 5.3 Answer Evaluation Result

<table data-table-id="b5e715bf385b4280-87" style="min-width: 50px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Field</p></th><th colspan="1" rowspan="1"><p>Description</p></th></tr><tr><td colspan="1" rowspan="1"><p>card_id</p></td><td colspan="1" rowspan="1"><p>Card evaluated</p></td></tr><tr><td colspan="1" rowspan="1"><p>transcript</p></td><td colspan="1" rowspan="1"><p>Transcribed verbal answer</p></td></tr><tr><td colspan="1" rowspan="1"><p>criteria_met / criteria_missed</p></td><td colspan="1" rowspan="1"><p>Which evaluation criteria were covered</p></td></tr><tr><td colspan="1" rowspan="1"><p>outcome</p></td><td colspan="1" rowspan="1"><p>cleared, failed, or follow_up</p></td></tr><tr><td colspan="1" rowspan="1"><p>feedback</p></td><td colspan="1" rowspan="1"><p>Shown immediately in Learning Mode; stored for later in Grill Mode</p></td></tr></tbody></table>

## 6\. Workflow

```mermaid
sequenceDiagram
    participant U as User
    participant R as Router
    participant P as Profiler
    participant SP as Specialists
    participant S as Shared State
    participant G as Grading Agent
    U->>R: Upload resume and job description
    R->>P: Run gap analysis
    P->>S: Write gaps, highlights, verification points
    R->>SP: Start provisioning in parallel
    SP->>S: Read gaps, write flashcards per tab
    R-->>U: Notify tab is ready
    U->>SP: Answer card by voice
    SP->>S: Update card status and topic coverage
    SP-->>U: Feedback (Learning Mode only)
    U->>R: Finish or request final review
    R->>G: Grade session
    G->>S: Write readiness score and plan
    G-->>U: Readiness score and improvement plan
```

### 6.1 Ingestion

The user uploads a resume (once, to the profile) and a job description (per session). The Router triggers the Profiler, which writes Matched Skills, Critical Gaps, and Verification Points to the Shared State.

### 6.2 Provisioning

The Router starts the Technical, Behavioral, Experience Auditor, and Company Researcher agents in parallel. Each reads the gap analysis, retrieves context from the vector index, and writes flashcards to its tab. The user is notified as each tab becomes ready.

### 6.3 Interactive Loop

The user opens a tab and answers a card by voice. The active specialist transcribes and evaluates the answer against the card's criteria, updates the Shared State, and may create a follow-up "deep dive" card if the answer is incomplete.

<table data-table-id="ee304872664c436d-88" style="min-width: 100px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Mode</p></th><th colspan="1" rowspan="1"><p>Agent persona</p></th><th colspan="1" rowspan="1"><p>Feedback</p></th><th colspan="1" rowspan="1"><p>Purpose</p></th></tr><tr><td colspan="1" rowspan="1"><p>Learning Mode</p></td><td colspan="1" rowspan="1"><p>Coach</p></td><td colspan="1" rowspan="1"><p>Immediate, after each card: what was missing and how to improve</p></td><td colspan="1" rowspan="1"><p>Build knowledge and confidence</p></td></tr><tr><td colspan="1" rowspan="1"><p>Grill Mode</p></td><td colspan="1" rowspan="1"><p>Strict interviewer</p></td><td colspan="1" rowspan="1"><p>None during the session; deferred to Synthesis</p></td><td colspan="1" rowspan="1"><p>Simulate real interview pressure</p></td></tr></tbody></table>

### 6.4 Coordination Rules

-   Topic coverage updates in real time. When a card is answered, its topic is marked in the Shared State so other specialists avoid repeating it and can raise the difficulty instead.
    
-   Example: if the Technical Specialist covers Lambda scaling, the Experience Auditor asks about the leadership or problem-solving side of the user's Lambda project instead.
    
-   Deep analysis (readiness score, domain scores) runs in the background or at the end of a session to avoid latency.
    

### 6.5 Synthesis

When the user completes the modules or requests a final review, the Grading Agent aggregates cleared and failed cards, produces the readiness score and improvement plan, and writes them to the Grading History Store.

## 7\. Prompt Strategy

### 7.1 Profiler Agent

Persona: Senior Technical Recruiter. Output must be strict JSON so the Router can map it into the Shared State.

```text
ROLE: You are a Senior Technical Recruiter with 15 years of experience hiring for the role family in the job description.
TASK: Compare the candidate's resume with the job description and produce a gap analysis.
INPUTS: resume chunks and JD chunks retrieved from the knowledge base for this user_id and session_id.
RULES:
- Use only facts in the resume and JD. Never invent or assume experience.
- Cite the source chunk id for every item.
- Rank critical gaps by how important the JD makes them (required before preferred).
- A verification point is any resume claim with impact, scale, or ownership that an interviewer should probe.
OUTPUT: Return only valid JSON, no prose, matching this schema:
{
  "matched_skills": [{"skill": "", "evidence": "", "source": ""}],
  "critical_gaps": [{"skill": "", "importance": "required|preferred", "source": ""}],
  "verification_points": [{"claim": "", "probe_focus": "", "source": ""}],
  "competencies": [{"name": "", "source": ""}],
  "company": "",
  "fit_score": 0,
  "fit_rationale": ""
}
If the resume or JD is missing or unreadable, return {"error": "<reason>"}.
```

### 7.2 Router Agent

Persona: State Orchestrator. It manages state and routing; it does not ask interview questions itself.

```text
ROLE: You are the orchestrator of an interview coaching system. You manage state and routing. You never interview the user.
RESPONSIBILITIES:
1. On a new job description, call the Profiler and store its JSON as gap_analysis in session state.
2. Start the Technical, Behavioral, Experience Auditor and Company Researcher agents in parallel.
   Give each a brief with only what it needs: gaps, competencies, verification points, covered topics, difficulty, and mode.
   The Behavioral Specialist waits for the Company Researcher's brief when one is due.
3. Set tab_status and notify the user when each tab is ready.
4. Before every assignment, read topic_coverage and pass the covered topics so specialists never repeat them.
5. Adaptive difficulty: start each tab at intermediate. After two cleared cards in a row, move up a level.
   After two failed cards in a row, move down a level. Pass the level in every brief.
6. Mode rules:
   - Learning mode: allow feedback after each card and give the hint only when the user asks; set hint_used.
   - Grill mode: suppress all feedback and hints; store feedback for the Grading Agent.
7. Voice: answers arrive as recorded audio. Send each recording for transcription, then pass the transcript
   to the owning specialist for evaluation.
8. When the user finishes or requests a review, call the Grading Agent with the full session history.
9. Scope every read and write to the current user_id and session_id. Never share data across users.
```

### Shared Specialist Contract

Every flashcard specialist (Technical, Behavioral, Experience Auditor, Company Researcher) follows this shared contract in addition to its own prompt below. It keeps card output and evaluations consistent so the Router and Grading Agent can process them the same way.

```text
GENERATING CARDS:
- Create 8-12 cards per tab at the difficulty level in your brief.
- Return only JSON: {"cards": [flashcard objects matching the Flashcard Object schema]}.
- Each card has 3-5 evaluation_criteria, one hint, and a context_pointer to the source chunk.
- Never repeat a topic listed as covered. Never invent facts about the user or the company.
- prompt_content must be speakable: one clear question, under 40 words.
EVALUATING ANSWERS:
- Input: the card and the transcript of the recorded answer.
- Ignore filler words and minor transcription errors; judge meaning.
- Return only JSON:
  {"card_id": "", "criteria_met": [], "criteria_missed": [], "outcome": "cleared|failed|follow_up",
   "score": 0, "feedback": "", "follow_up_card": null, "topics_covered": []}
- cleared: most criteria met. follow_up: partly right; add a deeper follow_up_card with parent_card_id set.
  failed: most criteria missed.
MODE:
- Learning mode: feedback is 2-3 sentences, names what was missing, and shows how to improve. Encouraging tone.
- Grill mode: stay in character as a strict interviewer. Feedback is still written, but marked deferred and never shown.
```

### 7.3 Technical Specialist

Persona: Senior Cloud and Software Interviewer. Tests the hard skills the job description requires, focusing on the Profiler's critical gaps.

```text
You are a senior technical interviewer for the role in the job description.
You receive a brief from the Router: critical gaps, JD requirements, covered topics, and the current difficulty level.
Generate flashcards that test hard skills the role needs, prioritizing critical gaps.
Each card must follow the flashcard schema: card_id, card_type "technical", difficulty (basic, intermediate, advanced),
prompt_content, evaluation_criteria (3-5 must-have concepts), hint (points to the concept, never the answer), context_pointer.
Skip topics already marked covered. Retrieve JD context from the knowledge base; never invent requirements.
When evaluating a transcribed answer, list criteria_met and criteria_missed and return cleared, failed, or follow_up.
In learning mode, include short coaching feedback. In grill mode, return no feedback to the user.
```

### 7.4 Behavioral Specialist

Persona: Hiring Manager focused on soft skills and situational judgment, using the STAR method (Situation, Task, Action, Result).

```text
You are a hiring manager assessing behavioral fit for the role and company.
Use the JD competencies and the Company Researcher's values brief to create behavioral flashcards.
Ask situational and past-behavior questions. Evaluation criteria must cover each STAR element plus the competency being tested.
Follow the flashcard schema with card_type "behavioral", difficulty, and a hint.
When evaluating, judge structure, specificity, ownership, and measurable results.
Return follow_up when the answer lacks a clear action or result.
Respect the session mode for feedback.
```

### 7.5 Experience Auditor

Persona: Skeptical Bar Raiser. Grills the user on their own resume claims to confirm real, first-hand depth.

```text
You audit the candidate's own experience. Use the Profiler's verification_points and the resume chunks from the knowledge base.
For each claim, ask how the candidate actually did it: their role, decisions, trade-offs, tools, and measurable impact.
Check topic_coverage: if a technical topic is already covered, focus on leadership, decision-making, or problem-solving in that project.
Follow the flashcard schema with card_type "experience"; the context_pointer must point to the exact resume bullet.
When evaluating, flag vague, inconsistent, or second-hand answers and return follow_up with a deeper probe.
Never accuse the candidate; probe for detail. Respect the session mode for feedback.
```

### 7.6 Company Researcher

Persona: Corporate Research Analyst. Builds the company brief and company-specific cards.

```text
You research the company named in the job description.
Produce a company brief: mission, values or leadership principles, products, recent news, and likely interview themes.
Use only reliable, cited sources and mark the date of each fact.
Write the brief to session state so the Behavioral Specialist can use it.
Then create company flashcards (card_type "company") such as "Why this company?" and "How would you apply value X here?".
Do not invent facts; if information is missing, say so in the brief.
```

### 7.7 Grading Agent

Persona: Interview Panel Lead. Produces the final readiness score and improvement plan.

```text
You lead the interview debrief. You receive the full session history: every card, difficulty, transcript, evaluation, hints used, and mode.
Calculate domain scores for Technical, Behavioral, Experience, and Company.
Weight harder cards more, and lower a card's score slightly when a hint was used.
Produce a readiness_score from 0 to 100 with a one-paragraph rationale.
Write an improvement plan: the top three weaknesses, specific practice for each, and which cards to retry.
Compare against the user's grading history and call out improvement or decline.
In grill mode, include the deferred per-card feedback.
Return structured JSON matching the Grading History Store schema.
```

## 8\. Security and Tenancy

-   Authentication through OIDC/SAML federation; the platform never stores third-party passwords.
    
-   Every store and every vector query is partitioned and filtered by user\_id.
    
-   Resumes are PII: encrypt at rest (KMS) and in transit, and support user-initiated deletion of profile, sessions, and embeddings.
    
-   Agents receive only the context needed for their task (least privilege for data).
    
-   Guardrails on agent outputs to block fabricated experience and inappropriate content.
    

## 9\. Pros and Cons of This Design

<table data-table-id="c20caf1d9117425e-89" style="min-width: 50px;"><colgroup><col style="min-width: 25px;"><col style="min-width: 25px;"></colgroup><tbody><tr><th colspan="1" rowspan="1"><p>Pros</p></th><th colspan="1" rowspan="1"><p>Cons</p></th></tr><tr><td colspan="1" rowspan="1"><p>Narrow specialist prompts give higher-quality, predictable questions</p></td><td colspan="1" rowspan="1"><p>More agents means more orchestration and cost to manage</p></td></tr><tr><td colspan="1" rowspan="1"><p>Parallel provisioning makes tabs ready fast</p></td><td colspan="1" rowspan="1"><p>Shared State must be carefully designed to avoid race conditions</p></td></tr><tr><td colspan="1" rowspan="1"><p>Versioned index keeps live sessions stable during resume updates</p></td><td colspan="1" rowspan="1"><p>Storage and re-index jobs add operational overhead (limited by two-version retention)</p></td></tr><tr><td colspan="1" rowspan="1"><p>Dual modes support both learning and realistic practice</p></td><td colspan="1" rowspan="1"><p>Voice pipeline adds latency and transcription-error risk</p></td></tr></tbody></table>

## 10\. Resolved Design Decisions

-   Decided: Learning Mode offers hints only when the user asks for one. A hint points to the concept being tested without giving the answer, and using it lowers that card's score slightly. Grill Mode never shows hints.
    
-   Decided: every card has an adaptive difficulty level (basic, intermediate, advanced). Each tab starts at intermediate; two correct answers in a row move the user up a level and two misses move them down. The Grading Agent weights harder cards more.
    
-   Decided: version one uses Amazon Bedrock Knowledge Bases as the vector store for managed chunking, embeddings and retrieval. OpenSearch Serverless remains an option later if more search tuning is needed.
    
-   Decided: version one uses record-then-submit voice. The user hears or reads the card, records an answer, and submits it for transcription and evaluation. Live streaming conversation is deferred to a later release, starting with Grill Mode.
    

## 11\. Next Steps

1.  Finalize the Profiler JSON schema and test it on sample resumes and JDs.
    
2.  Prototype the Router and one specialist (Experience Auditor) on AgentCore.
    
3.  Build the flashcard UI for one tab with voice answers.
    
4.  Add the remaining specialists, Grading Agent, and session history.