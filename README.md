# Interview Coach

A multi-tenant, voice-enabled interview practice app. Users sign in (email and password, or Google), upload a resume, add a job description, and practice with AI-generated flashcards in four tabs: Technical, Behavioral, Experience and Company. Answers are recorded, transcribed and graded, and a readiness score tracks progress across sessions.

Agents run on Amazon Bedrock AgentCore and are orchestrated by Step Functions. The web app is React on CloudFront. Everything is deployed with AWS CDK through GitHub Actions.

## Layout

| Path              | What it holds                                                                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `frontend/`       | React + Vite app. Tabs, flashcards, recording, notifications. See `frontend/DESIGN.md`                                                |
| `infra/`          | CDK app (Python): one stack per concern. See `infra/README.md`                                                                        |
| `agents/`         | One folder per agent (profiler, router, technical, behavioral, experience auditor, company researcher, grading) and `shared/` schemas |
| `services/`       | Lambda code: ingestion, provisioning, voice, grading, deletion, tools                                                                 |
| `tests/`          | Cross-service and tenant isolation tests                                                                                              |
| `docs/`           | Post-deploy checks and the tool gateway spec                                                                                          |
| `.kiro/specs/`    | The build specs, 01 to 10                                                                                                             |
| `.kiro/steering/` | Product, tech and structure rules. `tech.md` is the source of truth for contracts                                                     |

## Local setup

You need Python 3.12, Node 22 and [pre-commit](https://pre-commit.com).

```sh
# Services and agents
python -m venv services/.venv
services/.venv/bin/pip install -r services/requirements-dev.txt

# Infra
python -m venv infra/.venv
infra/.venv/bin/pip install -r infra/requirements.txt

# Frontend
npm --prefix frontend ci

# Git hooks
pre-commit install --hook-type pre-commit --hook-type pre-push
```

## Tests

```sh
services/.venv/bin/python -m pytest -q          # services, agents, isolation
(cd infra && .venv/bin/python -m pytest -q)     # infra, including snapshots

# Offline CDK synth with a placeholder account. Runs cdk-nag.
(cd infra && CDK_DEFAULT_ACCOUNT=111111111111 CDK_DEFAULT_REGION=us-east-1 npx -y aws-cdk@latest synth -q)

cd frontend
npm run lint && npm run typecheck && npm test
npm run e2e                                     # Playwright against MSW mocks, no AWS
```

When a stack change is intended, refresh the infra snapshots with `UPDATE_SNAPSHOTS=1` and review the diff.

To run the frontend without a backend: `npm --prefix frontend run dev:mock`.

## Git hooks

`.pre-commit-config.yaml` runs on commit:

- file checks: merge markers, YAML and JSON syntax, large files, line endings, whitespace
- secret scans: private keys, AWS credentials and gitleaks
- frontend lint, typecheck and a check that generated types match `agents/shared/schemas`
- a guard that infra snapshots only change alongside a stack or config change

On push it runs the service, infra and frontend unit tests, the same suites as CI.

Run everything by hand with `pre-commit run --all-files`.

## Deploying

Deploys only go through GitHub Actions. Nothing is deployed from a laptop.

- `ci.yml` runs on every pull request: tests, CDK synth, frontend checks and e2e, and a read-only `cdk diff` posted to the PR.
- `deploy.yml` runs on merge to `main`, in the `production` environment, using the `DEPLOY_ROLE_ARN` secret over OIDC.

Repository settings the pipeline uses:

| Name                     | Kind                | Purpose                              |
| ------------------------ | ------------------- | ------------------------------------ |
| `DEPLOY_ROLE_ARN`        | secret              | Role the deploy assumes through OIDC |
| `DIFF_ROLE_ARN`          | variable, optional  | Read-only role for the PR diff       |
| `WEB_ORIGIN`             | variable            | CloudFront URL of the web app        |
| `ENV_NAME`, `AWS_REGION` | variables, optional | Default to `prod` and `us-east-1`    |

Secrets Manager holds the provider and tool secrets, created by hand as plain text before the stack that reads them deploys:

- `interview-coach-prod/google-oauth-client-secret`
- `interview-coach-prod/tavily-api-key-v2`

After a deploy, work through `docs/post-deploy-checks.md`.

## Sign-in

Cognito handles sign-in. Google is an OAuth identity provider; password sign-in stays on next to it (`password_sign_in` in `infra/cdk.json`). A Google sign-in creates a separate user from a password account with the same email. Account linking is not built.

In the Google console, the authorized redirect URI is `https://<cognito-domain>/oauth2/idpresponse`.

## Working rules

- Changes go in a feature branch and a pull request. Merging is done by the repo owner.
- Prompts, schemas and steering files change only with approval.
- Every read, write and vector query is scoped to `user_id`.
