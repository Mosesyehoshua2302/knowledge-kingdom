# 07 Frontend: design

Code: `frontend/` (Vite, React, TypeScript).

## Structure

```
frontend/src/
  api/          # typed client generated from the REST contract in tech.md 2.4
  auth/         # Cognito hosted UI (OIDC code + PKCE), token refresh
  state/        # session store (Zustand), WebSocket event reducer
  components/   # TabBar, CardView, Recorder, HintButton, FeedbackPanel, ProgressBar, ModeToggle, SessionPicker, Toasts
  pages/        # Onboarding (resume + JD), Practice, Results
```

## Decisions

- State: server is the source of truth. After each submit, refetch the tab's cards; WebSocket events trigger refetch, not local patching. Avoids drift.
- Types for Flashcard, Evaluation and Grade are generated from `agents/shared/schemas/` so UI and agents cannot diverge.
- Grill-mode privacy is enforced by the API (spec 06 response builder). The UI also hides the controls, but the client never receives deferred feedback or criteria, so hiding is cosmetic.
- Recording: `MediaRecorder` with `audio/webm;codecs=opus`, fallback to `audio/mp4` on Safari. Upload through the presigned URL returned by the answer endpoint.
- Audio playback uses the Polly URL from the API; no client-side TTS.
- Styling follows the project's design choices later; v1 uses a plain component library (Radix primitives + CSS modules). Visual design polish is a separate pass.

## Build before backend is ready

An MSW mock layer implements the 2.4 endpoints and WebSocket events with fixture cards so UI work can start after the API shape is stubbed.

## Tests

Vitest and Testing Library for components and the event reducer; Playwright for sign-in-stubbed flows: onboarding, answer a card in each mode, tab-ready notification, session switching. Axe checks in Playwright.
