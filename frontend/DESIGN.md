# Interview Coach: design

## Direction

**Quiet stage.** A dark, warm room where one question at a time sits under a spotlight. It borrows the layered surfaces and soft depth of the "organic fluidity" direction, held back for a tool people use for an hour at a stretch: rounded cards, a frosted header, slow gentle entrances, no bounce. The page is ink, the things you work with are plum, and sand marks what you can act on next.

Why this fits: practice is stressful. A dark, low-glare surface with one bright accent keeps attention on the prompt and the record button, and the serif display face gives the questions the weight of a real interview.

Layout borrows the account-picker pattern: a centred card with a large heading and a small subtitle (sign-in), and list rows with a round icon, a primary line, a secondary line and a quiet status line (the session picker and the card list in each tab). The last row of the session picker is "New job description" with a plus icon. Rows highlight across their full width on hover and keyboard focus.

## Colour

All values live in `src/theme/tokens.css`, mirrored in `src/theme/tokens.ts`. `src/theme/tokens.test.ts` fails the build if the two disagree or if any listed pair drops below WCAG 2.1 AA (4.5:1 text, 3:1 large text and UI parts).

| Token           | Value     | Role                                                                          |
| --------------- | --------- | ----------------------------------------------------------------------------- |
| `--ink`         | `#210F37` | Page background; text on sand                                                 |
| `--plum`        | `#4F1C51` | Raised surfaces: cards, header, tab bar, picker, toasts                       |
| `--clay`        | `#A55B4B` | Secondary accent: record button, Grill marker, hover borders, failed-tab rule |
| `--sand`        | `#DCA06D` | Primary actions, focus ring, active tab, selected mode, progress, row icons   |
| `--cream`       | `#F7EDE2` | Text                                                                          |
| `--white`       | `#FFFFFF` | Text on clay only                                                             |
| `--ink-raised`  | `#2C1542` | Inputs                                                                        |
| `--plum-deep`   | `#3D1641` | Wells inside a card: recorder, feedback, card list, mode toggle track         |
| `--plum-high`   | `#62285F` | Row and button hover, keyboard-focused row, skeleton bars                     |
| `--cream-muted` | `#D9C8BC` | Secondary text, borders of inputs and buttons, disabled labels                |
| `--danger`      | `#FFB4A6` | Error text                                                                    |

Measured contrast for the pairs in use (from the test):

| Pair                                              | Ratio                  | Use                                  |
| ------------------------------------------------- | ---------------------- | ------------------------------------ |
| cream on ink                                      | 15.3                   | body text                            |
| cream on plum                                     | 11.2                   | text on cards                        |
| cream on plum-deep / plum-high                    | 13.1 / 9.1             | text in wells and highlighted rows   |
| cream-muted on ink / plum / plum-deep / plum-high | 10.9 / 8.0 / 9.3 / 6.5 | secondary text, borders              |
| sand on ink / plum / plum-deep / plum-high        | 7.8 / 5.8 / 6.7 / 4.7  | accents, status lines, focus ring    |
| ink on sand                                       | 7.8                    | primary buttons, active tab          |
| white on clay                                     | 5.0                    | record button, selected Grill mode   |
| danger on ink / plum                              | 10.4 / 7.6             | errors                               |
| clay on ink                                       | 3.5                    | UI only: recording dot, large shapes |

Rules:

- Clay is never used for text. On ink (3.5:1) it may draw large shapes, borders and icons of 24px or more. On plum (2.6:1) it is decoration only, never the sole cue for anything.
- Text on a clay fill is white (5.0:1). Cream on clay is 4.3:1 and is not used.
- Hover borders in clay sit next to a change in fill (plum-high), so the clay is never the only hover cue.
- Disabled controls keep readable labels (cream-muted) and switch to a dashed border instead of fading.

## Type

Two variable fonts, bundled from npm (`@fontsource-variable/fraunces`, `@fontsource-variable/inter`) and served from our own origin. No font CDN.

- Display: Fraunces Variable, weight 500 for prompts, 650 for headings.
- Body and controls: Inter Variable, 400 to 650.

Fluid scale (`clamp()`):

| Step        | Size             | Use                                               |
| ----------- | ---------------- | ------------------------------------------------- |
| `--step--1` | 0.875 to 0.94rem | secondary lines, notes                            |
| `--step-0`  | 1 to 1.125rem    | body                                              |
| `--step-1`  | 1.2 to 1.45rem   | section headings, brand                           |
| `--step-2`  | 1.5 to 2.05rem   | page titles, the card prompt, the recording clock |
| `--step-3`  | 2 to 3.1rem      | sign-in heading                                   |

Body copy never drops below 16px. Prompts are capped at 40ch so they read as one spoken question.

## Space and shape

Spacing steps `--space-1` to `--space-7`: 0.25, 0.5, 0.75, 1, 1.5, 2.25, 3.5rem. Radii: 10px (inputs, notes), 16px (wells, rows, toasts), 24px (cards, header, picker), pill for buttons and tabs. Every control is at least 44px tall.

## Surface

- A fine SVG noise layer over the page at 5% opacity, `mix-blend-mode: overlay`, `pointer-events: none`.
- Two soft radial glows (plum top left, clay top right) in the page background.
- The sticky header is frosted plum glass (`backdrop-filter: blur(16px)`), falling back to solid plum where the filter is not supported. Text on it always sits over plum or darker, so contrast does not depend on what scrolls under it.

## Motion

| Token       | Value                            | Use                                   |
| ----------- | -------------------------------- | ------------------------------------- |
| `--fast`    | 140ms                            | press and hover                       |
| `--base`    | 260ms                            | panels, toasts, picker                |
| `--slow`    | 460ms                            | tab and card entrances, progress fill |
| `--stagger` | 55ms                             | delay between siblings                |
| `--ease`    | `cubic-bezier(0.2, 0.8, 0.2, 1)` | everything                            |

- Only `transform` and `opacity` animate. The progress bar fills with `scaleX`, not `width`.
- Tabs, the parts of a card and list rows rise in with a stagger.
- The recording dot pulses and loading bars shimmer while work is happening.
- All of this sits inside `@media (prefers-reduced-motion: no-preference)`. With reduced motion the UI is static and complete.
- Hover lift and hover colour sit inside `@media (hover: hover) and (pointer: fine)`, so touch screens never get stuck hover states. Press feedback (`scale(0.97)`) works everywhere motion is allowed.

## Results

The Results tab is a debrief, laid out as a column of plum-deep wells on the plum panel.

- **Start and status.** One sand primary button ("Get my readiness score", then "Grade again"). While grading, the button says "Grading…" and a live region says what is happening. A failed run shows its plain message as an alert and keeps the last result on screen.
- **Score dial.** An SVG ring: plum-high track, sand arc. The number and "out of 100" are always written next to it as text; the ring is decoration. A session with nothing answered shows words instead of a dial, never a zero.
- **By area.** Four rows with the area name, a bar (the progress bar style on an ink track) and the value as text. An area with no answers says "Not answered yet".
- **Improvement plan.** Up to three items, each with a sand left rule, the area in small caps, the weakness, what to practice and "Retry card" buttons. A retry button opens the card's tab, puts that card on screen and moves focus to it. If the card is not loaded, it opens the tab.
- **Trend.** An SVG line of readiness over time in sand with a dashed 50 guide, readable with one point. A visually hidden table carries the same numbers for screen readers.
- **Deferred feedback.** Only when the grade carries it (Grill mode). It appears on Results and nowhere else.

The entrance is the same staggered rise as cards, inside the reduced-motion query. Results reads the session's grades from `GET /sessions/{id}/grades` when the session opens, when the Results tab opens and when a `grading_complete` event arrives, so a reload shows the last grade and nothing is kept in the browser. If no event comes 90 seconds after a run starts, the page polls every 10 seconds for a minute, then stops and says in the status line that the grade is taking longer than usual, with a "Check again" button. Grill feedback that was cut to 300 characters ends with a small "Shortened" note in cream-muted.

## Settings

The header has a quiet "Settings" button next to "Sign out". Settings opens in the main panel in place of the tabs, and the same button reads "Back to practice" while it is open.

- **Delete my data.** A plum-deep well with a 6px clay left rule (decoration; the heading carries the meaning). It lists what is removed in plain words and says the sign-in account stays.
- **Confirm.** "Delete my data" opens a text field labelled "Type DELETE to confirm" and moves focus into it. "Delete everything" (white on clay, `.btn-danger`) stays disabled with its dashed border until the word matches. Cancel puts focus back on the first button.
- **Progress and done.** While the request runs, the button says "Deleting…" and a status line says the deletion is starting. When it is accepted, focus moves to the heading "Your data is being deleted", a status line explains it finishes in the background, and the app signs out after a few seconds or straight away from "Sign out now". A failure is an alert that says nothing was removed.

## What we leave out on purpose

This is a practice tool, not a landing page. No preloader beyond the loading skeleton, no scroll-jacking or smooth-scroll library, no custom cursor or magnetic buttons, no pinned or horizontal scroll sections, no WebGL, and no animation library: CSS covers the transitions.

## Accessibility rules that win over style

- WCAG 2.1 AA contrast, checked by the token test and by axe in the Playwright flows.
- A 3px sand focus ring on every control, offset so it reads on ink and plum.
- Full keyboard use: a skip link, arrow keys, Home and End on the tab bar, Escape closes the session picker.
- Every control has a visible label or an accessible name. The mode toggle is a radio group.
- The prompt is always shown as text next to its play button.
- Recording, processing, failed and "answer recorded" states are written out in words and announced through live regions, not shown by colour alone.
