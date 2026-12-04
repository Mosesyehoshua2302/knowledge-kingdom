# 07 Frontend: requirements

1. THE SYSTEM SHALL sign users in through the Cognito hosted UI with their federated provider, and sign them out.
2. THE UI SHALL be tab-based, not chat: Technical, Behavioral, Experience, Company, Results, with a global mode toggle and a session picker at the top.
3. WHEN a tab's status is `provisioning`, THE UI SHALL show a loading state; WHEN `ready`, it SHALL show the cards; WHEN `failed`, it SHALL show a retry action.
4. WHEN a `tab_ready` WebSocket event arrives, THE UI SHALL show a notification such as "Your Technical tab is ready" and update the tab without a reload.
5. EACH tab SHALL show one card at a time with a play-audio button, a record/submit button, a hint button, a feedback panel and a progress indicator.
6. THE hint button SHALL be visible only in Learning mode. THE feedback panel SHALL show feedback only in Learning mode.
7. IN Grill mode, after submitting an answer THE UI SHALL show only a neutral "answer recorded" state and move to the next card.
8. THE record control SHALL use `MediaRecorder`, show elapsed time, allow re-record before submit, and stop at 3 minutes.
9. IF microphone permission is denied, THEN THE UI SHALL explain how to enable it.
10. THE UI SHALL let the user upload a resume once and add a JD (paste or file) to start a session, and reopen any previous session from the picker.
11. THE UI SHALL meet WCAG 2.1 AA for keyboard use, focus order, labels, and contrast, and offer a text view of every audio prompt.
12. THE UI SHALL never display `evaluation_criteria` for an uncleared card.
