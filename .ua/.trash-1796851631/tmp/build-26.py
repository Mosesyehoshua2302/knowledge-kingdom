import json
N=[];E=[]
def node(id,type,name,fp,summary,tags,cx,lr=None,ln=None):
    n={"id":id,"type":type,"name":name,"filePath":fp,"summary":summary,"tags":tags,"complexity":cx}
    if lr: n["lineRange"]=lr
    if ln: n["languageNotes"]=ln
    N.append(n)
def edge(s,t,ty,w): E.append({"source":s,"target":t,"type":ty,"direction":"forward","weight":w})
def fn(fp,name,lr,summary,tags,cx="simple",exported=False):
    id=f"function:{fp}:{name}"
    node(id,"function",name,fp,summary,tags,cx,lr)
    edge(f"file:{fp}",id,"contains",1.0)
    if exported: edge(f"file:{fp}",id,"exports",0.8)

node("document:docs/post-deploy-checks.md","document","post-deploy-checks.md","docs/post-deploy-checks.md",
 "Ordered, read-only checklist to run after the first real AWS deploy, covering CDK bootstrap, the seven AgentCore runtimes, presigned audio uploads with retention tags, and other per-spec pass/fail checks.",
 ["documentation","deployment","runbook","verification","aws"],"moderate")
edge("document:docs/post-deploy-checks.md","pipeline:.github/workflows/deploy.yml","related",0.5)

fp="frontend/eslint.config.js"
node(f"file:{fp}","file","eslint.config.js",fp,"ESLint flat config for the frontend combining recommended JS, typescript-eslint, jsx-a11y and react-hooks rules, ignoring generated API types and the MSW worker, with Node globals for scripts and config files.",
 ["config","linting","build-system","accessibility"],"simple")

fp="frontend/mock-public/mockServiceWorker.js"
node(f"file:{fp}","file","mockServiceWorker.js",fp,"Vendored Mock Service Worker (MSW 3.0.9) script served only in mock mode; it intercepts fetches from registered clients and relays them to the page so the app can run against mocked APIs without AWS.",
 ["service-worker","mocking","vendored","testing","event-handler"],"complex","Generated third-party file that must not be edited by hand; communicates with the page over MessageChannel.")
fn(fp,"restoreActiveClientIds",[196,213],"Rebuilds the set of active client ids after the worker restarts, from persisted storage filtered against currently open clients.",["state","service-worker","persistence"])
fn(fp,"readStoredActiveClientIds",[218,227],"Reads the persisted list of active client ids from worker storage.",["persistence","service-worker","utility"])
fn(fp,"writeActiveClientIds",[241,253],"Persists the current active client ids so mocking survives a worker restart.",["persistence","service-worker","utility"])
fn(fp,"handleRequest",[266,354],"Core fetch handler: resolves the owning client, asks it for a mocked response and falls back to the network, emitting request and response lifecycle events.",["event-handler","mocking","fetch","core-logic"],"complex")
fn(fp,"resolveMainClient",[364,389],"Finds the window client that should handle a request, handling iframes and clients that are not yet active.",["service-worker","routing","utility"],"moderate")
fn(fp,"getResponse",[397,480],"Sends the serialized request to the client and returns a mocked response, a passthrough network fetch, or an error depending on the client's reply.",["mocking","fetch","core-logic"],"complex")
fn(fp,"serializeError",[486,498],"Converts an Error into a plain object safe to post across the worker boundary.",["serialization","error-handling","utility"])
fn(fp,"sendToClient",[506,523],"Posts a message to a client over a MessageChannel and resolves with its reply.",["messaging","service-worker","utility"])
fn(fp,"respondWithMock",[550,579],"Builds a Response from the client's mock payload and tags it as a mocked response.",["mocking","response","utility"],"moderate")
fn(fp,"serializeRequest",[584,600],"Serializes a Request (method, url, headers, body and more) into a transferable object.",["serialization","fetch","utility"])

fp="frontend/playwright.config.ts"
node(f"file:{fp}","file","playwright.config.ts",fp,"Playwright config for headless end-to-end tests against the MSW mock dev server, with a fake pre-allowed microphone, CI-aware retries and reporters, and a configurable port.",
 ["config","test","e2e","playwright"],"simple")
edge(f"file:{fp}","file:frontend/e2e/landing.spec.ts","configures",0.6)

fp="frontend/playwright.screenshots.config.ts"
node(f"file:{fp}","file","playwright.screenshots.config.ts",fp,"Separate Playwright config that runs only the screenshot and intro capture scripts to write design screenshots, outside the normal e2e run.",
 ["config","e2e","screenshots","playwright","design"],"simple")
edge(f"file:{fp}","file:frontend/e2e/intro.capture.ts","configures",0.6)

fp="frontend/scripts/gen-types.mjs"
node(f"file:{fp}","file","gen-types.mjs",fp,"Build script that compiles the agents' shared JSON schemas into src/api/generated/schemas.ts with json-schema-to-typescript, with a --check mode that fails CI when the generated file is stale.",
 ["script","code-generation","build-system","schema","type-definition"],"moderate","Uses top-level await in an ES module and a custom $ref resolver that maps schema $id URLs to local files.")
edge(f"file:{fp}","file:frontend/src/api/generated/schemas.ts","depends_on",0.6)
for s in ["flashcard","evaluation_result","cards","gap_analysis","grade"]:
    edge(f"file:{fp}",f"config:agents/shared/schemas/{s}.schema.json","depends_on",0.6)

fp="frontend/src/intro/intro.css"
node(f"file:{fp}","file","intro.css",fp,"Stylesheet for the landing intro animation: a laptop opens, shows the sign-in prompt and pushes in to the page on one percentage-keyed timeline that can be frozen at any progress for screenshots.",
 ["styles","animation","landing","css","component"],"complex","All animations share one duration custom property; freezing uses a negative animation-delay with the animation paused.")
edge(f"file:{fp}","file:frontend/src/intro/LaptopIntro.tsx","related",0.5)
edge(f"file:{fp}","file:frontend/src/theme/tokens.css","depends_on",0.6)

fp="frontend/src/styles.css"
node(f"file:{fp}","file","styles.css",fp,"Main application stylesheet for layout and components (header, sign-in, buttons, mode toggle, session picker, tabs, flashcards, progress, results, settings, dialogs and motion), drawing every colour from the theme tokens.",
 ["styles","css","design-system","layout","component"],"complex","Restricts motion to transform and opacity under prefers-reduced-motion checks, and gates hover fills on pointer media queries.")
edge(f"file:{fp}","file:frontend/src/theme/tokens.css","depends_on",0.6)

fp="frontend/src/test/setup.ts"
node(f"file:{fp}","file","setup.ts",fp,"Vitest setup that loads jest-dom matchers and cleans up React Testing Library renders after each test.",
 ["test","setup","config","testing-library"],"simple")

fp="frontend/src/theme/tokens.css"
node(f"file:{fp}","file","tokens.css",fp,"Design tokens as CSS custom properties: brand and derived colours, hairlines, dot-matrix art, type families and other scales for the single light theme, mirroring tokens.ts.",
 ["design-system","css","theme","design-tokens"],"moderate")
edge(f"file:{fp}","file:frontend/src/theme/tokens.ts","related",0.5)

fp="frontend/src/theme/tokens.ts"
node(f"file:{fp}","file","tokens.ts",fp,"Single source of the colour palette and the list of foreground/background pairs the UI uses, plus WCAG relative-luminance and contrast helpers so a unit test can enforce AA contrast and parity with tokens.css.",
 ["design-system","theme","accessibility","design-tokens","utility"],"moderate")
fn(fp,"luminance",[167,175],"Computes WCAG 2.1 relative luminance of a hex colour.",["accessibility","color","utility"],exported=True)
fn(fp,"contrast",[177,183],"Returns the WCAG contrast ratio between two hex colours.",["accessibility","color","utility"],exported=True)
edge(f"function:{fp}:contrast",f"function:{fp}:luminance","calls",0.8)
edge(f"file:{fp}","file:frontend/src/theme/tokens.test.ts","tested_by",0.5)

fp="frontend/src/vite-env.d.ts"
node(f"file:{fp}","file","vite-env.d.ts",fp,"Ambient type reference that pulls in Vite client types for the frontend TypeScript build.",
 ["type-definition","vite","config"],"simple")

fp="frontend/vite.config.ts"
node(f"file:{fp}","file","vite.config.ts",fp,"Vite and Vitest configuration: React plugin, MSW public dir only in mock mode, fixed dev port, no sourcemaps, and a jsdom test environment with the shared setup file.",
 ["config","build-system","vite","test"],"simple")
edge(f"file:{fp}","file:frontend/src/test/setup.ts","depends_on",0.6)
edge(f"file:{fp}","file:frontend/src/main.tsx","configures",0.6)

fp="infra/tenancy.py"
node(f"file:{fp}","file","tenancy.py",fp,"Tenant-isolation checker for synthesized CDK templates: verifies every DynamoDB table and IAM policy on data paths is scoped to the user_id principal tag, with documented table and role exceptions.",
 ["security","validation","multi-tenancy","iam","infrastructure"],"moderate")
fn(fp,"check_tables",[51,71],"Returns violations for DynamoDB tables not keyed by user_id, unless excepted and backed by a user_id GSI.",["validation","dynamodb","multi-tenancy"],exported=True)
fn(fp,"_statement_is_scoped",[74,86],"Decides whether an IAM statement on data actions restricts its resources or conditions to the tenant user_id tag.",["iam","validation","security"])
fn(fp,"check_policies",[94,117],"Scans IAM policies in the template and reports unscoped data-access statements, skipping roles in the exception list.",["iam","validation","security"],"moderate",exported=True)
fn(fp,"check_template",[120,121],"Entry point that runs the table and policy checks over a synthesized template.",["validation","entry-point","multi-tenancy"],exported=True)
edge(f"function:{fp}:check_template",f"function:{fp}:check_tables","calls",0.8)
edge(f"function:{fp}:check_template",f"function:{fp}:check_policies","calls",0.8)
edge(f"function:{fp}:check_policies",f"function:{fp}:_statement_is_scoped","calls",0.8)
edge(f"file:{fp}","file:infra/tests/test_tenancy.py","tested_by",0.5)

for svc,desc in [("deletion","Lambda handlers that delete all of a user's data"),("grading","Lambda handlers that grade interview sessions"),("ingestion","resume and job description upload and indexing handlers")]:
    fp=f"services/{svc}/__init__.py"
    node(f"file:{fp}","file","__init__.py",fp,f"Empty package marker for the {svc} service, which holds the {desc}.",["entry-point","package-marker","python"],"simple")

reqs={
 "services/deletion/requirements.txt":("Python dependencies bundled into the deletion Lambda asset: only jsonschema for shared schema validation, since boto3 ships with the runtime.",[]),
 "services/grading/requirements.txt":("Grading Lambda dependencies, which reuse the provisioning requirements because the grading asset bundles provisioning's notify and common modules.",["services/provisioning/requirements.txt"]),
 "services/ingestion/requirements.txt":("Ingestion Lambda dependencies: a pinned pypdf for extracting resume and JD text.",[]),
 "services/provisioning/requirements.txt":("Provisioning Lambda dependencies: jsonschema for schema validation and PyJWT plus cryptography for token handling.",[]),
 "services/requirements-dev.txt":("Development and test dependencies for all services: ingestion requirements plus boto3, moto for DynamoDB/S3 mocks, pytest, jsonschema, PyJWT and cryptography.",["services/ingestion/requirements.txt"]),
 "services/voice/requirements.txt":("Voice Lambda dependencies, which reuse the provisioning requirements because the voice asset bundles provisioning's notify module.",["services/provisioning/requirements.txt"]),
}
for fp,(s,deps) in reqs.items():
    id=f"document:{fp}"
    tags=["dependencies","python","lambda","configuration"]
    if "dev" in fp: tags=["dependencies","python","testing","development"]
    node(id,"document","requirements.txt" if "dev" not in fp else "requirements-dev.txt",fp,s,tags,"simple")
    for d in deps: edge(id,f"document:{d}","depends_on",0.6)

fp="services/ingestion/README.md"
node(f"document:{fp}","document","README.md",fp,"Ingestion service guide describing the upload-to-index flow (validation, S3 layout, EventBridge queue, chunking with metadata sidecars, Knowledge Base ingestion, two-version retention), chunk id format, request format and tests.",
 ["documentation","ingestion","knowledge-base","data-pipeline"],"moderate")
for t in ["handlers.py","indexer.py","retention.py","split.py"]:
    edge(f"document:{fp}",f"file:services/ingestion/{t}","documents",0.5)

json.dump({"nodes":N,"edges":E},open(".ua/intermediate/batch-26.json","w"),indent=1)
ids={n["id"] for n in N}
print(len(N),len(E),len(ids)==len(N))
print(sorted({e["target"] for e in E if e["target"] not in ids}))
