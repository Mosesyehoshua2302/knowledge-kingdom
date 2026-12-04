---
inclusion: always
---

# Product: AI Interview Coach

A multi-tenant, voice-enabled interview coach. Users sign in with OIDC/SAML (Google, Yahoo, enterprise IdPs), upload a resume, add job descriptions (JDs), and practice with AI-generated flashcards in domain tabs (Technical, Behavioral, Experience, Company). Agents run on Amazon Bedrock AgentCore.

## Users and goals
- Prepare for a specific job, tailored to the JD and to the user's real experience.
- Get grilled on both the role's requirements and their own resume claims.
- Practice in Learning Mode (coached, feedback after each card, hints on request) or Grill Mode (strict interviewer, feedback deferred).
- Get a readiness score and improvement plan, and track progress across sessions and jobs.
- Return to any previous job description session.

## v1 scope
- Record-then-submit voice answers (no live streaming).
- Amazon Bedrock Knowledge Bases for RAG.
- Hints on request (Learning Mode only); adaptive difficulty.

## Out of scope for v1
- Live streaming voice conversation.
- Job search, applications, recruiter integrations.
- Salary negotiation coaching.

**Build rules for Kiro**
- Don't change the architecture, schemas, or prompts in this file without asking.
- Specialists never call each other. All communication goes through the Router and Shared State.
- Scope every read, write, and vector query to `user_id` (and `session_id` where it applies).
- Agent outputs are strict JSON matching the schemas below. Validate them before writing to state.
- v1 scope: record-then-submit voice, Bedrock Knowledge Bases, hints on request, adaptive difficulty.
- Out of scope for v1: live streaming voice, job search/applications, salary negotiation.
