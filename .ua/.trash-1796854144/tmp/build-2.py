import json
ex=json.load(open('.ua/tmp/ua-file-extract-results-2.json'))
inp=json.load(open('.ua/tmp/ua-file-analyzer-input-2.json'))
R={r['path']:r for r in ex['results']}
P='frontend/src/'
files={
'App.tsx':("Root React component that drives the sign-in lifecycle, builds the API client, app store and live notifier for a signed-in user, and renders the session shell with tabs, mode toggle, refresh dialog and page routing.",["entry-point","component","react","authentication","routing"],"complex"),
'api/client.ts':("Typed HTTP API client for the interview coach backend: session creation with base64 document upload, card listing, answer upload tickets, hints, mode changes, tab retry, grading and profile deletion, plus file validation helpers and an ApiError type.",["api-client","service","http","validation","factory"],"complex"),
'api/generated/schemas.ts':("Auto-generated TypeScript interfaces mirroring the shared agent JSON schemas (Flashcard, EvaluationResult, Cards, Grade and related payloads). Produced by scripts/gen-types.mjs and not edited by hand.",["type-definition","generated","schema","data-model"],"moderate"),
'api/types.ts':("Frontend API contract types built on the generated schemas: tabs, modes, card views, request/response shapes, WebSocket server events and grading payloads, plus tab constants and the isTab type guard.",["type-definition","data-model","api-contract","websocket-events"],"moderate"),
'audio/useRecorder.ts':("React hook wrapping MediaRecorder to capture microphone answers with a time limit, MIME type selection, friendly mic error messages and a clock formatter.",["hook","audio","media-recorder","react","utility"],"moderate"),
'audio/wav.ts':("Converts recorded audio blobs into uploadable 16-bit PCM WAV files by resampling with OfflineAudioContext and encoding a RIFF header, falling back to the original blob when decoding fails.",["audio","encoding","utility","serialization"],"moderate"),
'auth/auth.ts':("Cognito Hosted UI authentication client implementing OAuth authorization code flow with PKCE, token storage and refresh in sessionStorage, JWT claim decoding, sign-out, and a stub auth for local mock mode.",["authentication","oauth-pkce","cognito","security","factory"],"complex"),
'components/AudioButton.tsx':("Play/stop button for a card's prompt audio that manages an HTMLAudioElement and reports playback failures such as expired links.",["component","react","audio","ui"],"moderate"),
'components/BuildProgress.tsx':("Accessible progress indicator for a tab whose cards are still being built, showing percent and current step, with a stalled notice and retry action.",["component","react","progress","accessibility","ui"],"moderate"),
'components/CardList.tsx':("Lists the flashcards in a tab with status and difficulty labels, letting the user pick an open card depending on learning or grill mode.",["component","react","list","ui"],"moderate"),
'components/CardView.tsx':("Detail view for the active flashcard: plays the prompt audio, shows hints, records and submits an answer, displays feedback and tab progress, reading state from the app store.",["component","react","practice","ui"],"moderate"),
'components/DotArt.tsx':("Purely decorative dot-matrix SVG art rendered on the left or right side of the page and hidden from assistive technology.",["component","react","svg","decorative"],"simple"),
'components/FeedbackPanel.tsx':("Shows the grading feedback for an answered card: outcome, score, criteria met and missed, and written feedback.",["component","react","feedback","ui"],"moderate"),
'components/HintButton.tsx':("Button that requests and reveals a concept hint for the current card in learning mode.",["component","react","hint","ui"],"simple"),
'components/ModeToggle.tsx':("Radio-style toggle between Learning mode (per-card feedback and hints) and Grill mode (strict interviewer with feedback at the end).",["component","react","settings","ui"],"simple"),
'components/ProgressBar.tsx':("Simple accessible progress bar showing how many cards in a tab have been completed.",["component","react","progress","ui"],"simple"),
'components/Recorder.tsx':("Answer recording UI built on useRecorder: start/stop, elapsed clock against the maximum, playback, re-record and submit, converting audio to WAV before upload.",["component","react","audio","recording","ui"],"moderate"),
'components/RefreshDialog.tsx':("Modal dialog asking whether to move the open session to the newest resume index, with focus trapping, Escape-to-dismiss and focus restoration.",["component","react","modal","accessibility"],"moderate"),
'components/SessionPicker.tsx':("Session selector listing past practice sessions with labels, last-active time and per-tab summaries, and controls to resume one or start a new session.",["component","react","session-management","ui"],"moderate"),
}
fn={
('App.tsx','App'):("Top-level component that finishes the auth redirect, tracks loading/signed-out/ready phases and renders either the signed-out page or the signed-in app.",["entry-point","component","authentication"]),
('App.tsx','Signed'):("Signed-in wrapper that memoizes the API client, app store and WebSocket notifier for the user and provides the store context to the shell.",["component","composition","state"]),
('App.tsx','Shell'):("Main application shell reading sessions, mode, active tab, toasts and refresh offers from the store and rendering the header, session picker, tab bar and active page.",["component","layout","routing"]),
('api/client.ts','fileToBase64'):("Reads a Blob and returns its base64 payload for JSON document uploads.",["utility","encoding","file"]),
('api/client.ts','checkDocument'):("Validates an uploaded resume or JD file by extension and size, returning a user-facing problem message or null.",["validation","utility","file"]),
('api/client.ts','createApi'):("Factory building the authenticated API client with methods for sessions, cards, answers, hints, mode, retry, index refresh, grading and profile deletion.",["factory","api-client","http"]),
('api/client.ts','ApiError'):("Error subclass carrying the HTTP status and server message for failed API requests.",["error-handling","class","api-client"]),
('api/types.ts','isTab'):("Type guard checking whether an unknown value is one of the known card tabs.",["type-guard","validation","utility"]),
('audio/useRecorder.ts','pickMimeType'):("Chooses the first audio MIME type the MediaRecorder implementation supports.",["utility","audio"]),
('audio/useRecorder.ts','describeMicError'):("Maps microphone getUserMedia errors to friendly recorder error states.",["utility","error-handling","audio"]),
('audio/useRecorder.ts','useRecorder'):("Hook managing microphone recording state, elapsed time, auto-stop at the maximum length and the resulting audio blob.",["hook","audio","state"]),
('audio/useRecorder.ts','formatClock'):("Formats seconds as an m:ss clock string.",["utility","formatting"]),
('audio/wav.ts','encodeWav'):("Encodes mono float samples as a 16-bit PCM WAV blob with a RIFF header.",["encoding","audio","utility"]),
('audio/wav.ts','toUploadable'):("Decodes and resamples a recorded blob to mono WAV for upload, falling back to the original blob on failure.",["audio","conversion","utility"]),
('auth/auth.ts','base64Url'):("Encodes bytes as unpadded base64url, used for PKCE verifier, state and challenge.",["utility","encoding","security"]),
('auth/auth.ts','decodeJwt'):("Decodes the payload claims of a JWT without verifying the signature.",["utility","jwt","authentication"]),
('auth/auth.ts','createAuth'):("Factory for the Cognito auth client handling PKCE sign-in redirects, code exchange, token refresh, current user and sign-out.",["factory","authentication","oauth-pkce"]),
('auth/auth.ts','createStubAuth'):("Returns a fake always-signed-in auth client for mock mode development.",["factory","mock","authentication"]),
('components/SessionPicker.tsx','sessionLabel'):("Builds a display label for a session summary.",["utility","formatting"]),
('components/SessionPicker.tsx','lastActive'):("Formats a session's last activity timestamp as a human-readable string.",["utility","formatting","date"]),
('components/SessionPicker.tsx','tabSummary'):("Summarizes per-tab progress of a session for display.",["utility","formatting"]),
}
comp_fn={'AudioButton','BuildProgress','CardList','CardView','DotArt','FeedbackPanel','HintButton','ModeToggle','ProgressBar','Recorder','RefreshDialog','SessionPicker'}
nodes=[];edges=[]
def E(s,t,ty,w): edges.append(dict(source=s,target=t,type=ty,direction="forward",weight=w))
for rel,(summ,tags,cx) in files.items():
    p=P+rel; r=R[p]; fid='file:'+p
    n=dict(id=fid,type='file',name=rel.split('/')[-1],filePath=p,summary=summ,tags=tags,complexity=cx)
    if rel=='api/generated/schemas.ts': n['languageNotes']="Uses tuple unions to encode JSON Schema minItems/maxItems constraints on arrays."
    if rel=='auth/auth.ts': n['languageNotes']="Dependency-injected browser APIs (storage, fetch, crypto, location) make the PKCE flow testable without a DOM."
    nodes.append(n)
    exps={e['name'] for e in r.get('exports',[])}
    for f in r.get('functions',[]):
        key=(rel,f['name'])
        if key in fn: s,t=fn[key]
        elif f['name'] in comp_fn: s,t=summ,tags[:4]
        else: continue
        nid=f"function:{p}:{f['name']}"
        ln=f['endLine']-f['startLine']+1
        nodes.append(dict(id=nid,type='function',name=f['name'],filePath=p,lineRange=[f['startLine'],f['endLine']],summary=s,tags=t,complexity='complex' if ln>100 else 'moderate' if ln>25 else 'simple'))
        E(fid,nid,'contains',1.0)
        if f['name'] in exps: E(fid,nid,'exports',0.8)
    for c in r.get('classes',[]):
        key=(rel,c['name']); s,t=fn[key]
        nid=f"class:{p}:{c['name']}"
        nodes.append(dict(id=nid,type='class',name=c['name'],filePath=p,lineRange=[c['startLine'],c['endLine']],summary=s,tags=t,complexity='simple'))
        E(fid,nid,'contains',1.0); E(fid,nid,'exports',0.8)
bid=inp['batchImportData']; tot=0
for src,tl in bid.items():
    for t in tl: E('file:'+src,'file:'+t,'imports',0.7); tot+=1
F=lambda f,n:f"function:{P}{f}:{n}"
for s,t in [(F('App.tsx','Signed'),F('api/client.ts','createApi')),
            (F('App.tsx','Signed'),F('state/store.ts','createAppStore')),
            (F('App.tsx','Signed'),F('state/notifier.ts','createNotifier')),
            (F('components/Recorder.tsx','Recorder'),F('audio/useRecorder.ts','useRecorder')),
            (F('components/Recorder.tsx','Recorder'),F('audio/wav.ts','toUploadable')),
            (F('components/Recorder.tsx','Recorder'),F('audio/useRecorder.ts','formatClock')),
            (F('components/CardList.tsx','CardList'),F('state/cards.ts','openCards')),
            (F('components/CardView.tsx','CardView'),F('state/cards.ts','progressOf')),
            (F('audio/wav.ts','toUploadable'),F('audio/wav.ts','encodeWav')),
            (F('audio/useRecorder.ts','useRecorder'),F('audio/useRecorder.ts','pickMimeType')),
            (F('audio/useRecorder.ts','useRecorder'),F('audio/useRecorder.ts','describeMicError')),
            (F('auth/auth.ts','createAuth'),F('auth/auth.ts','decodeJwt')),
            (F('auth/auth.ts','createAuth'),F('auth/auth.ts','base64Url')),
            (F('api/client.ts','createApi'),F('api/client.ts','fileToBase64'))]:
    E(s,t,'calls',0.8)
ids={n['id'] for n in nodes}
assert len(ids)==len(nodes)
assert sum(1 for e in edges if e['type']=='imports')==tot
print(len(nodes),len(edges),tot)
json.dump(dict(nodes=nodes,edges=edges),open('.ua/intermediate/batch-2.json','w'),indent=1)
