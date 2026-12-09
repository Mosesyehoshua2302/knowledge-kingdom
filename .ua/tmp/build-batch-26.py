import json
N=[];E=[]
def node(id,type,name,fp,summary,tags,cx,lr=None,ln=None):
    n={"id":id,"type":type,"name":name,"filePath":fp,"summary":summary,"tags":tags,"complexity":cx}
    if lr: n["lineRange"]=lr
    if ln: n["languageNotes"]=ln
    N.append(n)
def edge(s,t,ty,w): E.append({"source":s,"target":t,"type":ty,"direction":"forward","weight":w})
F=lambda p:"file:"+p
node(F("frontend/mock-public/mockServiceWorker.js"),"file","mockServiceWorker.js","frontend/mock-public/mockServiceWorker.js",
 "Generated Mock Service Worker script served only in Vite mock mode; it intercepts browser fetches so the frontend and Playwright e2e flows run against MSW handlers without AWS.",
 ["generated","mocking","service-worker","msw","test-infrastructure"],"complex")
node(F("frontend/playwright.config.ts"),"file","playwright.config.ts","frontend/playwright.config.ts",
 "Playwright configuration for headless Chromium e2e tests against the MSW mock dev server, with a fake pre-allowed microphone and CI-aware retries and reporters.",
 ["config","test","e2e","playwright"],"simple")
node(F("frontend/playwright.screenshots.config.ts"),"file","playwright.screenshots.config.ts","frontend/playwright.screenshots.config.ts",
 "Separate Playwright configuration that runs only the screenshot and intro capture specs to produce design screenshots against the mock server.",
 ["config","test","e2e","screenshots"],"simple")
node(F("frontend/scripts/gen-types.mjs"),"file","gen-types.mjs","frontend/scripts/gen-types.mjs",
 "Build script that compiles the agents' shared JSON schemas into TypeScript types at src/api/generated/schemas.ts, with a --check mode for CI to detect stale output.",
 ["build-system","code-generation","script","json-schema","type-definition"],"moderate",
 ln="Uses a custom $ref resolver so schemas that reference each other by $id resolve to local files.")
node(F("frontend/src/intro/intro.css"),"file","intro.css","frontend/src/intro/intro.css",
 "Styles and keyframe timeline for the landing intro animation: a laptop opens, shows the sign-in prompt, then pushes in to the real page; supports freezing at a given progress for mock builds.",
 ["styles","animation","landing-page","css"],"complex",
 ln="Drives every beat from one duration custom property and uses negative animation-delay with paused state to freeze frames.")
node(F("frontend/src/styles.css"),"file","styles.css","frontend/src/styles.css",
 "Global layout and component stylesheet for the app (header, sign-in, buttons, mode toggle, session picker, tabs, cards, results, settings, dialogs, motion) using colours from the theme tokens.",
 ["styles","component","css","design-system","accessibility"],"complex")
node(F("frontend/src/test/setup.ts"),"file","setup.ts","frontend/src/test/setup.ts",
 "Vitest setup file that registers jest-dom matchers and cleans up React Testing Library renders after each test.",
 ["test","config","setup","vitest"],"simple")
node(F("frontend/src/theme/tokens.css"),"file","tokens.css","frontend/src/theme/tokens.css",
 "Design token stylesheet declaring the brand and derived colour palette as CSS custom properties on :root, mirroring tokens.ts.",
 ["design-system","theme","css","configuration"],"simple")
node(F("frontend/src/theme/tokens.ts"),"file","tokens.ts","frontend/src/theme/tokens.ts",
 "Single source of the colour tokens plus the list of foreground/background pairs the UI uses and WCAG 2.1 luminance and contrast helpers used to verify AA compliance.",
 ["design-system","theme","accessibility","utility","constants"],"moderate")
node("function:frontend/src/theme/tokens.ts:luminance","function","luminance","frontend/src/theme/tokens.ts",
 "Computes the WCAG relative luminance of a hex colour from its sRGB channels.",["utility","color","accessibility"],"simple",lr=[167,175])
node("function:frontend/src/theme/tokens.ts:contrast","function","contrast","frontend/src/theme/tokens.ts",
 "Returns the WCAG contrast ratio between two hex colours.",["utility","color","accessibility"],"simple",lr=[177,183])
node(F("frontend/src/vite-env.d.ts"),"file","vite-env.d.ts","frontend/src/vite-env.d.ts",
 "Ambient type reference pulling in Vite client types for the frontend.",["type-definition","vite","config"],"simple")
node(F("frontend/vite.config.ts"),"file","vite.config.ts","frontend/vite.config.ts",
 "Vite and Vitest configuration: React plugin, mock mode serving the MSW worker from mock-public, fixed dev port, and jsdom unit test settings.",
 ["config","build-system","vite","test"],"simple")
node(F("infra/tenancy.py"),"file","tenancy.py","infra/tenancy.py",
 "Tenant-isolation checker for synthesized CDK templates: verifies DynamoDB tables and IAM policies are scoped to the user_id principal tag, with documented table and role exceptions; used by the infra unit tests.",
 ["security","validation","infrastructure","multi-tenancy","test-utility"],"moderate")
node("function:infra/tenancy.py:check_tables","function","check_tables","infra/tenancy.py",
 "Checks every DynamoDB table in a template is keyed by user_id or is a listed exception with a user_id GSI, returning violations.",["validation","dynamodb","multi-tenancy"],"moderate",lr=[51,71])
node("function:infra/tenancy.py:_statement_is_scoped","function","_statement_is_scoped","infra/tenancy.py",
 "Decides whether an IAM policy statement touching DynamoDB items or S3 objects is constrained to the caller's user_id tag.",["validation","iam","multi-tenancy"],"moderate",lr=[74,86])
node("function:infra/tenancy.py:check_policies","function","check_policies","infra/tenancy.py",
 "Scans IAM policies in a template and reports data-access statements not scoped to the tenant, skipping documented cross-user roles.",["validation","iam","security"],"moderate",lr=[94,117])
node("function:infra/tenancy.py:check_template","function","check_template","infra/tenancy.py",
 "Entry point combining the table and policy checks for a synthesized template.",["validation","entry-point","security"],"simple",lr=[120,121])
for p,s in [("services/deletion/__init__.py","Empty package marker for the deletion service."),
            ("services/grading/__init__.py","Empty package marker for the grading service."),
            ("services/ingestion/__init__.py","Empty package marker for the ingestion service.")]:
    node(F(p),"file","__init__.py",p,s,["package-marker","python","barrel"],"simple")
D=lambda p:"document:"+p
for p,s,t in [
 ("services/deletion/requirements.txt","Python dependencies bundled into the deletion Lambda asset (jsonschema); boto3 comes from the Lambda runtime.",["dependencies","python","lambda","configuration"]),
 ("services/grading/requirements.txt","Grading Lambda dependencies, inheriting the provisioning requirements because the grading bundle includes provisioning modules.",["dependencies","python","lambda","configuration"]),
 ("services/ingestion/requirements.txt","Ingestion Lambda dependencies: pinned pypdf for resume and JD text extraction.",["dependencies","python","lambda","configuration"]),
 ("services/provisioning/requirements.txt","Provisioning Lambda dependencies: jsonschema, PyJWT and cryptography, bundled with agents/shared.",["dependencies","python","lambda","configuration"]),
 ("services/requirements-dev.txt","Development and test dependencies for the services: boto3, moto for DynamoDB/S3, pytest, plus runtime libraries.",["dependencies","python","test","development"]),
 ("services/voice/requirements.txt","Voice Lambda dependencies, inheriting the provisioning requirements because the voice bundle includes provisioning's notify module.",["dependencies","python","lambda","configuration"])]:
    node(D(p),"document",p.split("/")[-1],p,s,t,"simple")
node(D("services/ingestion/README.md"),"document","README.md","services/ingestion/README.md",
 "Documents the ingestion service: upload validation, S3/EventBridge-driven indexing into the Knowledge Base, two-version resume retention, chunk id and metadata format, request format limits and how to run tests.",
 ["documentation","ingestion","knowledge-base","architecture"],"moderate")
for t in ["frontend/src/theme/tokens.ts","frontend/src/intro/intro.css","frontend/src/styles.css","frontend/src/theme/tokens.css"]:
    pass
for fid,fns in [(F("frontend/src/theme/tokens.ts"),["luminance","contrast"]),(F("infra/tenancy.py"),["check_tables","_statement_is_scoped","check_policies","check_template"])]:
    p=fid[5:]
    kind="function"
    for f in fns: edge(fid,f"function:{p}:{f}","contains",1.0)
edge(F("frontend/src/theme/tokens.ts"),"function:frontend/src/theme/tokens.ts:luminance","exports",0.8)
edge(F("frontend/src/theme/tokens.ts"),"function:frontend/src/theme/tokens.ts:contrast","exports",0.8)
edge(F("infra/tenancy.py"),"function:infra/tenancy.py:check_tables","exports",0.8)
edge(F("infra/tenancy.py"),"function:infra/tenancy.py:check_policies","exports",0.8)
edge(F("infra/tenancy.py"),"function:infra/tenancy.py:check_template","exports",0.8)
edge("function:infra/tenancy.py:check_policies","function:infra/tenancy.py:_statement_is_scoped","calls",0.8)
edge("function:infra/tenancy.py:check_template","function:infra/tenancy.py:check_tables","calls",0.8)
edge("function:infra/tenancy.py:check_template","function:infra/tenancy.py:check_policies","calls",0.8)
edge("function:frontend/src/theme/tokens.ts:contrast","function:frontend/src/theme/tokens.ts:luminance","calls",0.8)
edge(F("frontend/src/theme/tokens.ts"),F("frontend/src/theme/tokens.css"),"related",0.5)
edge(F("frontend/src/styles.css"),F("frontend/src/theme/tokens.css"),"depends_on",0.6)
edge(F("frontend/vite.config.ts"),F("frontend/src/test/setup.ts"),"depends_on",0.6)
edge(F("frontend/vite.config.ts"),F("frontend/mock-public/mockServiceWorker.js"),"depends_on",0.6)
edge(F("frontend/playwright.screenshots.config.ts"),F("frontend/playwright.config.ts"),"related",0.5)
edge(F("frontend/src/theme/tokens.ts"),F("frontend/src/theme/tokens.test.ts"),"tested_by",0.5)
edge(F("infra/tenancy.py"),F("infra/tests/test_tenancy.py"),"tested_by",0.5)
edge(F("frontend/scripts/gen-types.mjs"),F("frontend/src/api/generated/schemas.ts"),"related",0.5)
edge(D("services/grading/requirements.txt"),D("services/provisioning/requirements.txt"),"depends_on",0.6)
edge(D("services/voice/requirements.txt"),D("services/provisioning/requirements.txt"),"depends_on",0.6)
edge(D("services/requirements-dev.txt"),D("services/ingestion/requirements.txt"),"depends_on",0.6)
edge(D("services/ingestion/README.md"),F("services/ingestion/__init__.py"),"documents",0.5)
edge(D("services/ingestion/README.md"),D("services/requirements-dev.txt"),"related",0.5)
ids={n["id"] for n in N}; assert len(ids)==len(N)
json.dump({"nodes":N,"edges":E},open(".ua/intermediate/batch-26.json","w"),indent=1)
print(len(N),len(E))
