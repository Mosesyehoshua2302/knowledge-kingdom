import json
OUT='.ua/intermediate/'
def E(s,t,ty,w): return {"source":s,"target":t,"type":ty,"direction":"forward","weight":w}
def N(id,ty,name,fp,summ,tags,cx,lr=None,ln=None):
    n={"id":id,"type":ty,"name":name,"filePath":fp,"summary":summ,"tags":tags,"complexity":cx}
    if lr: n["lineRange"]=lr
    if ln: n["languageNotes"]=ln
    return n
out={}
# Batch 7
A='agents/router/agent.py';B='agents/router/brief.py';T='agents/router/tools.py';D='agents/shared/difficulty.py'
nodes=[
N('file:'+A,'file','agent.py',A,"Router agent entry point: a plain-Python handler that validates tenant scope, dispatches assign/set_mode/next_difficulty/read_session actions to RouterTools, and wraps it as a Bedrock AgentCore Runtime app.",["entry-point","api-handler","agent","routing","tenant-isolation"],"simple",ln="The AgentCore SDK is imported lazily inside build_app so tests and local runs need no SDK installed."),
N('function:'+A+':_run','function','_run',A,"Dispatches a router event to the matching RouterTools method based on its action field, returning an error dict for unknown actions.",["dispatcher","routing","utility"],"simple",[21,31]),
N('function:'+A+':handler','function','handler',A,"Router entry point that builds a tenant Context from user_id and session_id, scopes state to the tenant, runs the action, and maps known exceptions to error payloads.",["entry-point","api-handler","error-handling","tenant-isolation"],"simple",[34,48]),
N('function:'+A+':build_app','function','build_app',A,"Creates the BedrockAgentCoreApp with an entrypoint that JSON-serializes handler results.",["factory","agentcore","entry-point"],"simple",[51,61]),
N('file:'+B,'file','brief.py',B,"Builds per-tab specialist briefs from the session row using a strict field allow-list, adding covered topics, difficulty and mode while withholding data like fit_score and cards.",["data-filtering","service","security","routing"],"simple"),
N('function:'+B+':build_brief','function','build_brief',B,"Builds one tab's brief from the session using the allow-list; raises BriefNotReady for Behavioral until the company brief exists unless the company tab failed.",["builder","data-filtering","validation"],"moderate",[28,49]),
N('class:'+B+':BriefNotReady','class','BriefNotReady',B,"Exception signalling that the Behavioral brief cannot be built yet because the company brief is missing.",["exception","error-handling"],"simple",[20,21]),
N('file:'+T,'file','tools.py',T,"Router tool layer: a frozen tenant Context, Decimal-to-number conversion, and RouterTools methods to read the session, build briefs, set mode and compute next difficulty without letting the model change scope.",["service","tenant-isolation","state-access","serialization"],"moderate"),
N('class:'+T+':Context','class','Context',T,"Frozen dataclass holding the invocation's user_id and session_id, validating both are non-empty strings.",["data-model","validation","tenant-isolation"],"simple",[16,23]),
N('function:'+T+':_plain','function','_plain',T,"Recursively converts DynamoDB Decimal values into plain ints or floats so results serialize to JSON.",["utility","serialization","dynamodb"],"simple",[26,34]),
N('class:'+T+':SessionNotFound','class','SessionNotFound',T,"LookupError raised when no session row exists for the user and session id.",["exception","error-handling"],"simple",[37,38]),
N('class:'+T+':RouterTools','class','RouterTools',T,"Tenant-scoped tool set for the Router: reads the session without flashcards, builds briefs with fresh topic coverage, sets the session mode and previews the next difficulty.",["service","state-access","tenant-isolation","routing"],"moderate",[41,74]),
N('file:'+D,'file','difficulty.py',D,"Adaptive difficulty rule shared by the Router and voice service: two cleared cards in a row step a tab's level up, two failed cards step it down, using a signed streak.",["utility","business-logic","state-machine","shared"],"simple"),
N('function:'+D+':next_state','function','next_state',D,"Computes the next (level, streak) after one evaluated card, defaulting missing values and moving the level one step when the streak reaches two.",["business-logic","state-machine","utility"],"simple",[12,30]),
N('function:'+D+':next_difficulty','function','next_difficulty',D,"Wraps next_state and returns the result in the per-tab shape stored on the session row.",["business-logic","utility","adapter"],"simple",[33,36]),
]
edges=[]
for n in nodes:
    if n['type'] in('function','class'):
        edges.append(E('file:'+n['filePath'],n['id'],'contains',1.0))
        if not n['name'].startswith('_'): edges.append(E('file:'+n['filePath'],n['id'],'exports',0.8))
imp={A:["agents/router/brief.py","agents/router/tools.py","agents/shared/__init__.py","agents/shared/state.py"],B:["agents/shared/difficulty.py"],T:["agents/router/brief.py","agents/shared/__init__.py","agents/shared/difficulty.py","agents/shared/state.py"]}
for s,ts in imp.items():
    for t in ts: edges.append(E('file:'+s,'file:'+t,'imports',0.7))
S='agents/shared/state.py'
edges+= [E('function:'+A+':handler','function:'+S+':use_tenant','calls',0.8),
E('function:'+A+':handler','function:'+A+':_run','calls',0.8),
E('function:'+A+':build_app','function:'+A+':handler','calls',0.8),
E('class:'+T+':RouterTools','function:'+S+':read_session','calls',0.8),
E('class:'+T+':RouterTools','function:'+S+':read_topic_coverage','calls',0.8),
E('class:'+T+':RouterTools','function:'+S+':set_mode','calls',0.8),
E('class:'+T+':RouterTools','function:'+B+':build_brief','calls',0.8),
E('class:'+T+':RouterTools','function:'+D+':next_difficulty','calls',0.8),
E('class:'+T+':RouterTools','function:'+T+':_plain','calls',0.8),
E('function:'+D+':next_difficulty','function:'+D+':next_state','calls',0.8),
E('function:'+A+':_run','class:'+T+':RouterTools','calls',0.8)]
out[7]={"nodes":nodes,"edges":edges}
# Batch 8
CI='.github/workflows/ci.yml';CR='.github/workflows/claude-review.yml';DP='.github/workflows/deploy.yml'
nodes=[N('pipeline:'+CI,'pipeline','ci.yml',CI,"GitHub Actions CI for pull requests and non-main pushes: runs Python service, agent and infra tests, offline CDK synth with cdk-nag, frontend type-generation check, lint, typecheck, unit, build and Playwright e2e, plus a read-only CDK diff posted to the PR.",["ci-cd","testing","cdk","frontend","github-actions"],"moderate",ln="Uses GitHub OIDC (id-token: write) to assume an AWS role for cdk diff, falling back from a read-only DIFF_ROLE_ARN to the deploy role."),
N('pipeline:'+CR,'pipeline','claude-review.yml',CR,"GitHub Actions workflow that runs an automated Claude code review on same-repo pull requests, checking tenant isolation, schema validation of agent outputs and project steering rules.",["ci-cd","code-review","automation","github-actions"],"simple"),
N('pipeline:'+DP,'pipeline','deploy.yml',DP,"Production deploy workflow on merges to main or manual dispatch: reruns tests and frontend build, deploys all CDK stacks via OIDC, then writes config.json from stack outputs, syncs the web build to S3 with cache headers and invalidates CloudFront.",["ci-cd","deployment","cdk","s3","cloudfront"],"moderate",ln="The same frontend build is promoted to every environment; runtime settings are injected as an uncached config.json derived from CloudFormation outputs.")]
edges=[E('pipeline:'+CI,'file:infra/app.py','triggers',0.6),E('pipeline:'+CI,'config:frontend/package.json','triggers',0.6),E('pipeline:'+CI,'config:pytest.ini','triggers',0.6),E('pipeline:'+CI,'config:infra/pytest.ini','triggers',0.6),
E('pipeline:'+DP,'file:infra/app.py','deploys',0.7),E('pipeline:'+DP,'config:frontend/package.json','triggers',0.6),E('pipeline:'+DP,'config:pytest.ini','triggers',0.6),
E('pipeline:'+CR,'document:.kiro/steering/agent-prompts.md','related',0.5),E('pipeline:'+DP,'pipeline:'+CI,'related',0.5)]
out[8]={"nodes":nodes,"edges":edges}
# Batch 20
P='agents/profiler/'
nodes=[N('document:'+P+'README.md','document','README.md',P+'README.md',"Profiler agent overview describing its prompt, tools, agent flow (one model call with validation and a single retry), local golden-case runs and deploy status.",["documentation","agent","profiler","local-dev"],"simple"),
N('config:'+P+'agentcore.yaml','config','agentcore.yaml',P+'agentcore.yaml',"AgentCore Runtime settings for the Profiler: entrypoint, Python 3.12 runtime, requirements, environment variables for model, knowledge base and session table, and least-privilege permission notes.",["configuration","agentcore","deployment","security"],"simple"),
N('document:'+P+'prompt.txt','document','prompt.txt',P+'prompt.txt',"System prompt for the Profiler: a senior recruiter persona that compares resume and JD chunks and returns strict JSON gap analysis with cited sources, or an error object.",["prompt","agent","gap-analysis","llm"],"simple"),
N('document:'+P+'requirements.txt','document','requirements.txt',P+'requirements.txt',"Python dependencies for the Profiler agent: boto3, jsonschema and bedrock-agentcore.",["dependencies","python","build-system"],"simple")]
edges=[E('document:'+P+'README.md','file:'+P+'agent.py','documents',0.5),E('document:'+P+'README.md','file:'+P+'tools.py','documents',0.5),E('document:'+P+'README.md','file:'+P+'local.py','documents',0.5),
E('document:'+P+'README.md','document:'+P+'prompt.txt','documents',0.5),E('document:'+P+'README.md','config:'+P+'agentcore.yaml','documents',0.5),
E('config:'+P+'agentcore.yaml','file:'+P+'agent.py','configures',0.6),E('config:'+P+'agentcore.yaml','document:'+P+'requirements.txt','depends_on',0.6),
E('document:'+P+'prompt.txt','file:'+P+'agent.py','related',0.5),E('document:'+P+'prompt.txt','document:.kiro/steering/agent-prompts.md','related',0.5),
E('document:'+P+'prompt.txt','config:agents/shared/schemas/gap_analysis.schema.json','related',0.5),
E('document:'+P+'requirements.txt','file:'+P+'agent.py','configures',0.6)]
out[20]={"nodes":nodes,"edges":edges}
# Batch 21
R='agents/router/'
nodes=[N('document:'+R+'README.md','document','README.md',R+'README.md',"Router agent overview explaining its plain-Python design, tool scoping, per-tab brief allow-list table, and that next_difficulty only computes without writing.",["documentation","agent","routing","tenant-isolation"],"simple"),
N('document:'+R+'prompt.txt','document','prompt.txt',R+'prompt.txt',"System prompt for the Router orchestrator listing nine rules: running the Profiler, launching specialists with minimal briefs, adaptive difficulty, learning vs grill modes, transcription and grading handoff, and tenant scoping.",["prompt","agent","orchestration","llm"],"simple"),
N('document:'+R+'requirements.txt','document','requirements.txt',R+'requirements.txt',"Python dependencies for the Router agent: boto3, jsonschema and bedrock-agentcore.",["dependencies","python","build-system"],"simple")]
edges=[E('document:'+R+'README.md','file:'+R+x,'documents',0.5) for x in ('agent.py','tools.py','brief.py')]+[
E('document:'+R+'README.md','document:'+R+'prompt.txt','documents',0.5),E('document:'+R+'README.md','file:agents/shared/difficulty.py','documents',0.5),
E('document:'+R+'prompt.txt','file:'+R+'agent.py','related',0.5),E('document:'+R+'prompt.txt','document:.kiro/steering/agent-prompts.md','related',0.5),
E('document:'+R+'requirements.txt','file:'+R+'agent.py','configures',0.6)]
out[21]={"nodes":nodes,"edges":edges}
# Batch 22
SC='agents/shared/schemas/'
info={'cards.schema.json':("JSON Schema for a specialist's card batch: an object with a non-empty cards array of Flashcard items referenced by $id.",["flashcards"],"simple"),
'company_brief.schema.json':("JSON Schema for the Company Researcher's brief: mission, values, products, recent news and likely interview themes, each as sourced facts.",["company-research"],"simple"),
'evaluation_result.schema.json':("JSON Schema for a specialist's answer evaluation: card id, criteria met and missed, outcome, score, feedback (possibly deferred), an optional follow-up card and topics covered.",["evaluation"],"simple"),
'flashcard.schema.json':("JSON Schema for a single flashcard: card id, type (technical, behavioral, experience, company), difficulty, prompt, evaluation criteria, hint state, context pointer, status and parent card.",["flashcards"],"simple"),
'gap_analysis.schema.json':("JSON Schema for the Profiler's output: either a gap analysis with matched skills, critical gaps, verification points, competencies, company, fit score and rationale, or an error object.",["gap-analysis","profiler"],"moderate"),
'grade.schema.json':("JSON Schema for a Grading Agent result stored in GradingHistory: session, mode, readiness score, per-domain scores, rationale, improvement plan, comparison and deferred feedback.",["grading"],"moderate")}
nodes=[];edges=[]
for f,(s,t,c) in info.items():
    id='config:'+SC+f
    nodes.append(N(id,'config',f,SC+f,s,["schema-definition","json-schema","validation"]+t,c))
    edges.append(E(id,'file:agents/shared/validate.py','defines_schema',0.8))
    edges.append(E(id,'file:frontend/src/api/generated/schemas.ts','defines_schema',0.8))
edges.append(E('config:'+SC+'cards.schema.json','config:'+SC+'flashcard.schema.json','depends_on',0.6))
edges.append(E('config:'+SC+'evaluation_result.schema.json','config:'+SC+'flashcard.schema.json','related',0.5))
edges.append(E('config:'+SC+'gap_analysis.schema.json','file:agents/profiler/agent.py','defines_schema',0.8))
edges.append(E('config:'+SC+'flashcard.schema.json','file:frontend/scripts/gen-types.mjs','related',0.5))
out[22]={"nodes":nodes,"edges":edges}
for k,v in out.items():
    ids=[n['id'] for n in v['nodes']]; assert len(ids)==len(set(ids))
    assert all(e['source']!=e['target'] for e in v['edges'])
    json.dump(v,open(OUT+'batch-%d.json'%k,'w'),indent=1)
    print(k,len(v['nodes']),len(v['edges']),sum(e['type']=='imports' for e in v['edges']))
