import json
OUT='.ua/intermediate/'
def N(id,type,path,summary,tags,cx='simple',**kw):
    d={'id':id,'type':type,'name':kw.pop('name',path.split('/')[-1]),'filePath':path,'summary':summary,'tags':tags,'complexity':cx}
    d.update(kw); return d
def E(s,t,ty,w): return {'source':s,'target':t,'type':ty,'direction':'forward','weight':w}
AG=['behavioral','company_researcher','experience_auditor','grading','profiler','technical','router']
agent_files=[f'file:agents/{a}/agent.py' for a in AG]
b={}
# 18
n=[];e=[]
ap='document:.kiro/steering/agent-prompts.md'
n.append(N(ap,'document','.kiro/steering/agent-prompts.md','Kiro steering file holding the final, verbatim system prompts for the Profiler, Router, shared specialist contract, Technical, Behavioral, Experience Auditor, Company Researcher and Grading agents; auto-included for files under agents/.',['documentation','prompt-engineering','agents','steering'],'moderate'))
for a in AG: e.append(E(ap,f'file:agents/{a}/agent.py','documents',0.5))
for a in ['profiler','router']: e.append(E(ap,f'document:agents/{a}/prompt.txt','related',0.5))
n.append(N('document:.kiro/steering/aws-safety.md','document','.kiro/steering/aws-safety.md','Steering rules forbidding unrequested deploys or destructive AWS calls, requiring least-privilege profiles, and banning reading credential files or printing secrets.',['documentation','security','aws','steering']))
n.append(N('document:.kiro/steering/product.md','document','.kiro/steering/product.md','Product steering describing the multi-tenant, voice-enabled AI Interview Coach: users, goals, Learning vs Grill modes, v1 scope and out-of-scope items.',['documentation','product','requirements','steering']))
st='document:.kiro/steering/structure.md'
n.append(N(st,'document','.kiro/steering/structure.md','Steering doc laying out the suggested repository layout (infra, agents, services, frontend), coding conventions, and the ordered build steps that map to Kiro specs.',['documentation','architecture','build-order','steering']))
e.append(E(st,'document:.kiro/specs/README.md','related',0.5))
tc='document:.kiro/steering/tech.md'
n.append(N(tc,'document','.kiro/steering/tech.md','Source-of-truth technical steering: hub-and-spoke Router-Specialist architecture, AWS services, workflow rules, DynamoDB tables, Flashcard and Evaluation Result contracts, REST/WebSocket API and UI notes.',['documentation','architecture','api-schema','data-model','steering'],'moderate'))
for t in ['file:agents/router/agent.py','file:infra/app.py','file:services/provisioning/handlers.py']: e.append(E(tc,t,'documents',0.5))
e.append(E(tc,ap,'related',0.5))
n.append(N('document:.kiro/steering/writing-style.md','document','.kiro/steering/writing-style.md','Steering rules for all written output: natural human voice, concise and direct, no AI bylines or agent co-author trailers.',['documentation','style-guide','steering']))
b[18]=(n,e)
# 19
n=[];e=[]
sp='document:AI Interview Coach – Technical Specification.md'
n.append(N(sp,'document','AI Interview Coach – Technical Specification.md','Full v1 technical specification for the AI Interview Coach covering goals, hub-and-spoke agent architecture, data stores, flashcard and evaluation contracts, ingestion/provisioning/interactive workflows, prompt strategy, security and tenancy, and design trade-offs.',['documentation','specification','architecture','entry-point'],'complex'))
for t in [tc,ap,'document:.kiro/steering/product.md']: e.append(E(sp,t,'related',0.5))
for t in ['file:agents/router/agent.py','file:agents/profiler/agent.py','file:infra/app.py']: e.append(E(sp,t,'documents',0.5))
n.append(N('document:README.md','document','README.md','Empty root README placeholder; no project documentation content yet.',['documentation','entry-point','placeholder']))
pt='config:pytest.ini'
n.append(N(pt,'config','pytest.ini','Root pytest configuration listing test paths for the ingestion, provisioning, voice, grading and deletion services, every agent package, and isolation tests, with repo root, services and tests on the Python path.',['configuration','testing','pytest']))
for t in ['file:agents/stubs/specialists.py','file:services/provisioning/handlers.py','file:agents/shared/contract.py']: e.append(E(pt,t,'configures',0.6))
b[19]=(n,e)
# 23
n=[];e=[]
ds='document:frontend/DESIGN.md'
n.append(N(ds,'document','frontend/DESIGN.md','Frontend design system record: visual direction, colour palette mapping with measured contrast, tag colours, typography, spacing, motion, views, results-data rules, landing intro and accessibility rules that override style.',['documentation','design-system','frontend','accessibility'],'moderate'))
for t in ['file:frontend/src/styles.css','file:frontend/src/App.tsx']: e.append(E(ds,t,'documents',0.5))
ce='config:frontend/config.example.json'
n.append(N(ce,'config','frontend/config.example.json','Example runtime config for the web app with region, API base URL, WebSocket notifications URL, Cognito user pool, client ID and hosted domain.',['configuration','frontend','cognito','example']))
e.append(E(ce,'file:frontend/src/config.ts','configures',0.6))
ih='file:frontend/index.html'
n.append(N(ih,'file','frontend/index.html','Vite HTML shell for the Interview Coach SPA, providing the #root mount point and loading src/main.tsx as an ES module.',['entry-point','html','frontend','vite']))
e.append(E(ih,'file:frontend/src/main.tsx','depends_on',0.6))
pk='config:frontend/package.json'
n.append(N(pk,'config','frontend/package.json','Frontend package manifest for a React 19 + Zustand app built with Vite and TypeScript, with scripts for dev/mock mode, build, lint, Vitest, Playwright e2e and screenshot runs, and JSON-schema type generation; MSW mock worker configured.',['configuration','build-system','frontend','dependencies'],'moderate'))
e.append(E(pk,'file:frontend/src/main.tsx','configures',0.6)); e.append(E(pk,'file:frontend/vite.config.ts','configures',0.6))
tsn='config:frontend/tsconfig.json'
n.append(N(tsn,'config','frontend/tsconfig.json','Strict TypeScript config (ES2022, bundler resolution, react-jsx, noUncheckedIndexedAccess, noEmit) covering src, e2e and the Vite/Playwright configs, with Vite, Vitest and jest-dom types.',['configuration','typescript','build-system','frontend']))
e.append(E(tsn,'file:frontend/src/main.tsx','configures',0.6)); e.append(E(tsn,'file:frontend/vite.config.ts','configures',0.6))
b[23]=(n,e)
# 24
n=[];e=[]
ir='document:infra/README.md'
n.append(N(ir,'document','infra/README.md','Infrastructure guide for the CDK app: stack list, context configuration, design decisions, least-privilege tenant scoping, cdk-nag, and notes on agents/provisioning, voice loop, grading, deletion, guardrail, web hosting, S3 event rules and commands.',['documentation','infrastructure','aws-cdk','deployment'],'complex'))
for s in ['app','stacks/agents','stacks/api','stacks/data','stacks/voice','stacks/hosting','stacks/deletion','stacks/grading']: e.append(E(ir,f'file:infra/{s}.py','documents',0.5))
cj='config:infra/cdk.json'
n.append(N(cj,'config','infra/cdk.json','CDK app config running app.py from the local venv, with context for env name, Claude Sonnet 4.6 model ID, Titan v2 embeddings at 1024 dimensions, Cognito callback/logout URLs, federated identity providers and provision-on-index.',['configuration','aws-cdk','infrastructure','bedrock']))
e.append(E(cj,'file:infra/app.py','configures',0.6)); e.append(E(cj,'file:infra/stacks/agents.py','configures',0.6)); e.append(E(cj,'file:infra/stacks/identity.py','configures',0.6))
n.append(N('config:infra/pytest.ini','config','infra/pytest.ini','Pytest config for the infra package, running CDK stack tests from infra/tests with the package root on the Python path.',['configuration','testing','pytest','infrastructure']))
rq='document:infra/requirements.txt'
n.append(N(rq,'document','infra/requirements.txt','Python dependencies for the CDK app: pinned aws-cdk-lib and cdk-nag, constructs v10, and pytest.',['dependencies','aws-cdk','infrastructure','build-system']))
e.append(E(rq,'file:infra/app.py','related',0.5))
b[24]=(n,e)
# 25
n=[];e=[]
n.append(N('document:.kiro/skills/premium-frontend-ui/SKILL.md','document','.kiro/skills/premium-frontend-ui/SKILL.md','Kiro skill guide for building immersive, high-performance web UIs: entry sequences, hero layout, navigation, scroll-driven and micro-interaction motion, typography, performance and React/vanilla implementation tooling.',['documentation','skill','frontend','motion-design','ui-design'],'moderate'))
e.append(E('document:.kiro/skills/premium-frontend-ui/SKILL.md',ds,'related',0.5))
sr='document:.kiro/specs/README.md'
n.append(N(sr,'document','.kiro/specs/README.md','Index of the nine Kiro build specs (infrastructure through history/reindex/isolation) with dependencies and deliverables, plus project assumptions, key decisions and build rules every spec inherits.',['documentation','specification','build-order','planning']))
e.append(E(sr,st,'related',0.5)); e.append(E(sr,tc,'related',0.5))
pkgs={'agents':'Top-level agents package marker','agents/behavioral':'Package marker for the Behavioral specialist agent','agents/company_researcher':'Package marker for the Company Researcher agent','agents/experience_auditor':'Package marker for the Experience Auditor agent','agents/grading':'Package marker for the Grading agent','agents/profiler':'Package marker for the Profiler agent','agents/router':'Package marker for the Router agent','agents/stubs':'Package marker for the local stub specialists','agents/technical':'Package marker for the Technical specialist agent'}
for p,s in pkgs.items():
    n.append(N(f'file:{p}/__init__.py','file',f'{p}/__init__.py',s+'; empty file that makes the directory importable as a Python package.',['entry-point','python-package','agents']))
prompts={'behavioral':('System prompt for the Behavioral specialist: a hiring manager asking STAR-structured situational questions tied to JD competencies and the company brief.',['behavioral','star-method']),
 'company_researcher':('System prompt for the Company Researcher: builds a sourced company brief (mission, values, products, news, themes) and generates company-fit cards.',['company-research','sourcing']),
 'experience_auditor':('System prompt for the Experience Auditor: a skeptical Bar Raiser probing resume claims for role, decisions, trade-offs and measurable impact.',['experience-audit','resume']),
 'grading':('System prompt for the Grading agent: scores domains with difficulty and hint weighting, produces a 0-100 readiness score, rationale and a three-weakness improvement plan as GradingHistory JSON.',['grading','scoring']),
 'technical':('System prompt for the Technical specialist: a senior interviewer testing the role\'s hard skills starting from critical gaps, grounded in JD knowledge-base context.',['technical-interview','hard-skills'])}
for a,(s,t) in prompts.items():
    id=f'document:agents/{a}/prompt.txt'
    n.append(N(id,'document',f'agents/{a}/prompt.txt',s,['prompt-engineering','agents']+t))
    e.append(E(id,f'file:agents/{a}/agent.py','configures',0.6))
    e.append(E(id,ap,'related',0.5))
    rid=f'document:agents/{a}/requirements.txt'
    n.append(N(rid,'document',f'agents/{a}/requirements.txt',f'Python runtime dependencies for the {a.replace("_"," ")} agent: boto3, jsonschema and bedrock-agentcore.',['dependencies','agents','bedrock-agentcore']))
    e.append(E(rid,f'file:agents/{a}/agent.py','related',0.5))
ct='document:agents/shared/contract.txt'
n.append(N(ct,'document','agents/shared/contract.txt','Shared Specialist Contract text appended to every card specialist prompt: rules for generating 8-12 cards, evaluating transcripts into cleared/follow_up/failed, and Learning vs Grill feedback behaviour.',['prompt-engineering','contract','agents','evaluation']))
e.append(E(ct,'file:agents/shared/contract.py','configures',0.6)); e.append(E(ct,ap,'related',0.5))
sp_='file:agents/stubs/specialists.py'
n.append(N(sp_,'file','agents/stubs/specialists.py','Stand-in specialists for local runs and tests that return schema-valid fixture flashcards per tab (plus a fixture company brief) and can be told to fail to exercise error paths; not deployed.',['test-fixture','stub','agents','factory']))
n.append({'id':'function:agents/stubs/specialists.py:_card','type':'function','name':'_card','filePath':'agents/stubs/specialists.py','lineRange':[24,36],'summary':'Builds one fixture flashcard dict for a tab with a prefixed card_id, intermediate difficulty, three criteria and a hint.','tags':['factory','fixture','flashcard'],'complexity':'simple'})
n.append({'id':'function:agents/stubs/specialists.py:stub_specialist','type':'function','name':'stub_specialist','filePath':'agents/stubs/specialists.py','lineRange':[39,48],'summary':'Returns {"cards": [...]} with eight fixture cards for a known tab, adds a company brief for the company tab, and raises StubFailure when asked to fail.','tags':['stub','fixture','agents'],'complexity':'simple'})
n.append({'id':'class:agents/stubs/specialists.py:StubFailure','type':'class','name':'StubFailure','filePath':'agents/stubs/specialists.py','lineRange':[20,21],'summary':'Exception raised by a stub specialist told to fail, used to test provisioning failure handling.','tags':['exception','stub','testing'],'complexity':'simple'})
for s in ['function:agents/stubs/specialists.py:_card','function:agents/stubs/specialists.py:stub_specialist','class:agents/stubs/specialists.py:StubFailure']: e.append(E(sp_,s,'contains',1.0))
for s in ['function:agents/stubs/specialists.py:stub_specialist','class:agents/stubs/specialists.py:StubFailure']: e.append(E(sp_,s,'exports',0.8))
pd='document:docs/post-deploy-checks.md'
n.append(N(pd,'document','docs/post-deploy-checks.md','Checklist of eleven manual post-deploy verifications: bootstrap, AgentCore runtimes, presigned upload retention tags, Transcribe with SSE-KMS, WebSocket authorizer, KMS grants, Knowledge Base retrieval, CloudFront CSP, deploy role, guardrail and deletion completeness.',['documentation','deployment','verification','runbook'],'moderate'))
for t in ['file:infra/stacks/agents.py','file:infra/stacks/voice.py','file:infra/stacks/hosting.py','file:infra/stacks/knowledge.py','file:infra/stacks/deletion.py']: e.append(E(pd,t,'documents',0.5))
es='file:frontend/eslint.config.js'
n.append(N(es,'file','frontend/eslint.config.js','ESLint flat config for the frontend combining recommended JS, typescript-eslint, jsx-a11y and react-hooks rules, with browser globals for TS/TSX and node globals for scripts and config files.',['config','linting','frontend','accessibility']))
e.append(E(es,'file:frontend/src/main.tsx','configures',0.6))
b[25]=(n,e)
for k,(n,e) in b.items():
    ids=[x['id'] for x in n]; assert len(ids)==len(set(ids))
    assert len(n)<=60 and len(e)<=120
    json.dump({'nodes':n,'edges':e},open(OUT+f'batch-{k}.json','w'),indent=1)
    print(k,len(n),len(e))
