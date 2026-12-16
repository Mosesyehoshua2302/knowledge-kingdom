# Interview Coach: design

## Direction

**Annotated paper.** A light, flat, warm off-white page with structure drawn in 1px hairlines. The only shadows are on buttons and on the open question card, which lifts off the page. The layout, type and "detection box" motif are inspired by computer-vision product sites (a reference screenshot is kept locally in `frontend/docs/`, gitignored). We take the feel only: no logos, copy, photos or artwork from the reference. The wordmark is plain text, "Interview Coach", with a small box-and-tag mark drawn in CSS.

Why this fits: practice is stressful. A quiet light page with dark text keeps the question easy to read, and the detection-box frame and mono label tags make it obvious what you are looking at (which tab, which level, which mode) without extra words.

Patterns:

- **Grid header.** Sign-in only. Three cells split by vertical hairlines with a hairline under the bar: wordmark, an empty middle cell, and the account cell. On a phone (48rem and below) the cells stack into rows, each separated by a hairline.
- **Left panel (signed in).** A fixed-width column (17rem, 14.5rem on tablets), full height, with a hairline on its right edge. From the top: the wordmark, a quiet mono group label ("Practice areas"), the session's tabs as a vertical tab list (Technical, Behavioral, Experience, Company, then Results), the mode toggle under its own label, and the account cell at the bottom (email, Settings, Sign out) above a hairline. Each tab has a small stroked icon, its label and a status marker: the build percent, Ready, answered/total while in progress, Submitted (ink tag) or Failed (clay tag). The selected tab is solid plum with `aria-selected`; arrow keys (up/down and left/right), Home and End move between tabs. On a phone the panel becomes a top bar with the wordmark and a Menu button; the menu opens the same panel as a drawer (a modal dialog: focus stays inside, Escape or picking a tab closes it, focus goes back to Menu).
- **Centre area.** Open and calm: the session picker on a hairline row at the top, then the tab's title and status in mono, the raised card, the card list, and the Submit bar fixed to the bottom right of the area while it scrolls. Generous padding. From 64rem (1024px at the default font size, so laptops and tablets in landscape) the tab view is two columns inside an area up to 96rem wide: the open card on the left and the tab's "Questions in this tab" list on the right. The card takes up to 46rem so prose stays near 60 to 75 characters; the list gets the rest, between 20rem and 34rem. So at laptop widths the list shrinks to 20rem before the card loses any width (at 1024px the card is about 25rem, at 1280px about 36rem), and on wide screens the list grows instead of leaving an empty gutter (at 1600px the card is 46rem and the list about 30rem). The gap is 1.5rem, 2.25rem from 80rem. Past 96rem the spare room is the page margin. In source and tab order the card comes first, then the list.

Below 64rem the tab view is one column, up to 64rem wide, with the list under the card. Two columns would push the card under about 25rem there (the left panel still takes 14.5rem down to 48rem), which wraps the prompt every few words; on phones the panel becomes a drawer and the card needs the full width. Stacked, the list is not sticky and scrolls with the page.

**The question list.** A mono uppercase label, "Questions in this tab · 3 of 10 answered", hangs above a hairline frame like the card's tab tag, and the frame's top lines up with the card's frame. Beside the card the list is sticky 1rem from the top of the view and fills the height down to the Submit bar (100dvh minus 1rem and 6.5rem kept for the bar). Only the rows scroll, on their own (`overscroll-behavior: contain`), so the label and count stay in view. The scroll affordance is a thin muted scrollbar plus soft ink shadows at the top and bottom edge that only show where rows are hidden (`background-attachment: local` covers, no script). The list never shows criteria or feedback, in either mode.
- **Focus strip.** At the top of the Technical, Behavioral and Experience tabs, a labelled group: "Focus:" followed by the picked topics as label tags (plum tag style), then an "Edit focus" button that opens the Change focus dialog. With nothing picked it reads "Whole job description" ("Whole resume" on Experience). Company has no picker, so it shows a quiet line saying it covers the company. The strip wraps under the tags on a phone.
- **Display headline.** Very large, semi-bold, tight. Used on sign-in and on the first-run onboarding page only. Inside the app, sizes stay calm so cards stay readable.
- **Detection box.** A 1px rectangle with a small filled tag on its top edge in uppercase mono. Used for the practice card, the sign-in card, and the plan and deferred-feedback items on Results.
- **Rows.** Round outlined icon, a primary line, a secondary mono line and a status line, separated by hairlines (session picker, card list, sign-in). The last row of the session picker is "New job description" with a plus.
- **Dot-matrix art.** Pale plum square dots in blocky shapes flanking the sign-in headline. Inline SVG patterns, `aria-hidden`, no images, hidden on phone width.

## Colour

One light theme. There is no dark theme for now. All values live in `src/theme/tokens.css`, mirrored in `src/theme/tokens.ts`. `src/theme/tokens.test.ts` fails the build if the two disagree, if a listed pair drops below WCAG 2.1 AA (4.5:1 text, 3:1 large text and UI parts), if sand is listed as a foreground, or if a dark theme appears.

### Palette mapping

| Token         | Value      | Role                                                                                                                                                  |
| ------------- | ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--ink`       | `#210F37`  | Text; solid dark buttons (record); outlined button borders; tab bar and picker frames; the Company tag                                                |
| `--plum`      | `#4F1C51`  | Primary accent: solid accent button, active tab, selected Learning mode, focus ring, card frame and its tab tag, progress, dial, trend, Technical tag |
| `--clay`      | `#A55B4B`  | Annotation colour: Grill marker and selected Grill mode, delete button, recording dot, failed-tab and delete-section rules, Behavioral tag            |
| `--sand`      | `#DCA06D`  | Annotation colour: hint box border, "Answer recorded" rule, Basic level tag, Experience tag. Fill or border only, never text                          |
| `--paper`     | `#F3F2EE`  | Page background                                                                                                                                       |
| `--panel`     | `#E8E5DE`  | Wells: recorder, feedback, hint, onboarding steps' inner well, skeletons, progress track, open row                                                    |
| `--white`     | `#FFFFFF`  | Inputs; text on plum, ink and clay fills; the Learning marker fill                                                                                    |
| `--muted`     | `#5C506B`  | Secondary text and mono metadata, disabled labels and borders, input borders                                                                          |
| `--plum-tint` | `#E2D3E3`  | Hover and keyboard-focus fill on rows and buttons, Intermediate level tag, dial track                                                                 |
| `--danger`    | `#8E2A1B`  | Error text                                                                                                                                            |
| `--dot`       | `#CDB4CF`  | Dot-matrix art only (decorative, not checked)                                                                                                         |
| `--chassis`, `--chassis-deep`, `--chassis-edge` | `#2E1D44`, `#170A27`, `#6B5A7E` | The laptop in the landing intro only: deck, bezel and dark screen, hairline highlight. Neutral shades of ink, no text on them |
| `--line`      | ink at 16% | Hairlines (decorative structure; nothing relies on them alone)                                                                                        |

### Measured contrast (from the test)

| Pair                                      | Ratio                     | Use                                                    |
| ----------------------------------------- | ------------------------- | ------------------------------------------------------ |
| ink on paper / panel / plum-tint / white  | 16.5 / 14.6 / 12.3 / 17.9 | body text, wells, selected rows, inputs                |
| muted on paper / panel / plum-tint        | 6.7 / 5.9 / 5.2           | secondary text, mono metadata, disabled labels         |
| white on plum                             | 13.0                      | accent button, active tab, tags                        |
| white on ink                              | 17.9                      | dark buttons, Company tag                              |
| white on clay                             | 5.0                       | Grill marker, delete button, Behavioral tag            |
| ink on sand                               | 7.8                       | Basic tag, Experience tag                              |
| plum on white / paper / plum-tint / panel | 13.0 / 12.0 / 9.1 / 10.3  | Learning marker, links, Intermediate tag, status lines |
| danger on paper / panel                   | 7.5 / 6.7                 | errors                                                 |
| plum on paper / panel (UI)                | 12.0 / 10.3               | focus ring, card frame, progress, trend                |
| ink / muted / danger on white             | 17.9 / 7.5 / 8.4          | text on the raised card                                |
| plum / ink on white (UI)                  | 13.0 / 17.9               | raised card frame, button borders on it                |
| ink / muted / plum at 88% on paper        | 11.6 / 5.0 / 8.4          | the receded card list                                  |
| muted on paper / panel / white (UI)       | 6.7 / 5.9 / 7.5           | input and disabled borders                             |
| clay on paper / panel (UI)                | 4.5 / 4.0                 | recording dot, failed and delete rules                 |

Rules:

- Sand is 2.0:1 on paper, so it is never text and never the only cue. It is a fill behind ink text or a border next to words that say the same thing.
- Clay is not used for text. Text on a clay fill is white (5.0:1).
- Colour never carries meaning alone: every tag has a word in it, and every coloured rule sits next to a heading or message.
- Disabled controls keep readable labels (muted) and switch to a dashed border.
- Colours switch instantly; only `transform` animates, so a state change never passes through a low-contrast mix.

### Tag colours

| Tag             | Fill              | Text  |
| --------------- | ----------------- | ----- |
| TECHNICAL       | plum              | white |
| BEHAVIORAL      | clay              | white |
| EXPERIENCE      | sand              | ink   |
| COMPANY         | ink               | white |
| BASIC           | sand              | ink   |
| INTERMEDIATE    | plum-tint         | plum  |
| ADVANCED        | ink               | white |
| LEARNING marker | white, plum frame | plum  |
| GRILL marker    | clay              | white |

The card frame is always plum. The tab tag sits on its top-left edge (filled from `data-tab`), and the mode marker on its top-right edge (from `data-mode`). Both are CSS generated content; the same information is in the tab bar and the mode toggle for assistive tech.

## Type

Two variable fonts, bundled from npm and served from our own origin (the CSP allows only `'self'`). No font CDN.

- `@fontsource-variable/inter-tight`: display and body, a neo-grotesk. Headings 600, display 600 at -0.04em, body 400.
- `@fontsource-variable/jetbrains-mono`: buttons, labels, tags, metadata, the recording clock. Buttons and tags are uppercase with 0.06 to 0.1em tracking.

The serif display face (Fraunces) and Inter were removed.

Fluid scale (`clamp()`):

| Step             | Size                  | Use                                     |
| ---------------- | --------------------- | --------------------------------------- |
| `--mono-s`       | 0.8125rem             | buttons, labels, secondary mono lines   |
| `--step--1`      | 0.875 to 0.94rem      | notes                                   |
| `--step-0`       | 1 to 1.125rem         | body                                    |
| `--step-1`       | 1.2 to 1.45rem        | section headings, wordmark              |
| `--step-2`       | 1.5 to 2.05rem        | page titles, the card prompt, the clock |
| `--step-3`       | 2 to 3.1rem           | score number                            |
| `--step-display` | 2.75rem to 8rem (9vw) | sign-in headline, line-height 0.95      |

The first-run onboarding title uses a smaller display size (2.5 to 5rem). Body copy never drops below 16px; tags are 12px uppercase mono with a word in them. Prompts are capped at 40ch.

## Space and shape

Spacing steps `--space-1` to `--space-7`: 0.25, 0.5, 0.75, 1, 1.5, 2.25, 3.5rem. Radii are 2px (tags, notes) and 4px (buttons, inputs, wells). Round shapes are only the row icons and the recording dot. Shadows appear on buttons, on the open card's lift and on the row hover preview. Every control is at least 44px tall.

**The open card's lift.** The card on screen sits raised above the centre area: a white surface (so it separates from the paper page), the plum detection-box frame and its tab tag as before, a soft layered ink shadow (`--shadow-card-lift`, three `rgba(33, 15, 55, a)` layers built like the button shadows) and a 4px rise (`--card-lift`). The card list and the rest of the centre step back to 88% opacity (`--recede`), and come back to full when hovered or focused; the token test checks ink, muted and plum text at that opacity still meet AA on paper. When the user moves to another card with Next card, the new one lifts in over `--base` (260ms) with `--ease`, using transform and opacity only.

**The card swap.** Picking a card from the list swaps it with the open one (`src/components/SwapStage.tsx`), FLIP style, over 380ms with `--ease`. Before the switch, a still copy of the old card (hidden from assistive tech, inert) is laid over the stage; React then renders the new card in its final place and, before paint, the new card is moved back over its list row with a transform and scaled to the row's width, then eased to its place while fading in. The copy shrinks back toward its own row (kept inside the visible part of the list) and fades out by 55% of the run. Stacked, there are no rows beside the card to travel from, so the new card rises 24px and the copy fades down. Only transform and opacity animate (Web Animations API, no library); `will-change` is set on the two layers only while it runs. The row shows as current at once, the recorder belongs to the new card, and focus moves to the new card's question (`#card-prompt`, scrolled into view when needed) for clicks and keys alike. A new pick cancels a running swap first, so there is at most one copy on screen. With reduced motion the swap is an instant switch with no copy. Mock builds only: `?swapFrame=0.5` freezes every swap at that progress for screenshots.

**Recording and the list.** A pick from the list is refused while the microphone is on, or while a recording waits to be submitted, so a recording can never be thrown away by a stray click. The list shows a notice in an alert ("You are recording an answer. Stop the recording, then submit or discard it before you open another card." or "Your recording has not been sent. Submit or discard it before you open another card."), and the recorder has a "Discard recording" button as the way out. We chose this over a confirm dialog because a dialog's default button can still discard a three-minute answer with one key press. With a real pointer (`(hover: hover) and (pointer: fine)`), other rows in the card list lift 2px with a small shadow (`--shadow-row-lift`) on a pseudo-element that fades with opacity, as a preview. With reduced motion nothing animates and the card is shown raised with its shadow only, without the rise.


**Button shadows and pop.** Filled buttons (`btn-primary`, `btn-dark`, `btn-record`, `btn-danger`) rest with a quiet ink shadow (`--shadow-btn`). On hover with a real pointer, any `.btn` except quiet text buttons lifts 2px and gains a deeper shadow (`--shadow-btn-hover`). The lift is a transform, and the deeper shadow sits on a pseudo-element that fades with opacity, so nothing repaints a box-shadow. With reduced motion the lift is off and only the shadow change remains. Pressed buttons drop back and scale to 0.97. Disabled buttons have no shadow. Rows, tabs and quiet buttons keep their flat hover fill.


## Motion

| Token       | Value                            | Use                                   |
| ----------- | -------------------------------- | ------------------------------------- |
| `--fast`    | 140ms                            | press                                 |
| `--base`    | 260ms                            | sign-in, panels, toasts, picker       |
| `--slow`    | 460ms                            | tab, card and row entrances; progress |
| `--stagger` | 55ms                             | delay between siblings                |
| `--ease`    | `cubic-bezier(0.2, 0.8, 0.2, 1)` | everything                            |

- Only `transform` and `opacity` animate. The progress bar fills with `scaleX`.
- Tabs, card parts, rows and Results sections rise in with a stagger; the dot art fades in.
- The recording dot pulses and loading bars shimmer while work is happening.
- All of this sits inside `@media (prefers-reduced-motion: no-preference)`. With reduced motion the UI is static and complete.
- Hover fills sit inside `@media (hover: hover) and (pointer: fine)`. Press feedback (`scale(0.97)`) works wherever motion is allowed.

## Views

- **Sign-in.** Grid header, display headline with dot art either side, then a sign-in detection box (tag "SIGN IN") with a short subtitle and one "Continue to sign in" row.
- **Onboarding.** Display-size title on first run, then two outlined steps (resume, job description) with mono labels and white inputs.
- **Practice.** The raised card detection box: level tag (and "Answered N times" once a card has more than one answer) and progress ("0 of 3 answered"), the prompt as text, play button, hint (Learning only), recorder well, feedback well. The question list sits beside it from 64rem, or below it, as hairline rows; every card can be opened, and a re-answered card says "Answered N times".
- **Record again and Submit.** A card with an answer shows "Record again" (outlined) until the tab is submitted; the recorder opens and the newest result replaces the shown one. A card whose follow-up is waiting says to answer the follow-up instead. The Submit bar is a paper box with an ink frame, sticky at the bottom right, holding a mono note ("2 of 6 answered") and the plum primary "Submit <Tab>" button, enabled once one card is answered and while no answer is still being checked. It opens a confirmation dialog (focus on Cancel) that states the answered and skipped counts and that the tab cannot be reopened. A submitted tab shows a summary box with the score as a large number, "N answered · M skipped · Submitted" in mono, and each answered card's feedback as a plum detection box tagged with its outcome. In Grill mode this is where the held feedback appears, for that tab only. Recording and hints are gone, and the left panel marks the tab Submitted. Once all four card tabs are submitted, a panel well with a plum rule offers "Get your readiness report", which opens Results and starts the grade.
- **Recorder.** Mono clock; a pulsing clay dot while recording; record is the solid dark button, submit is the solid plum one. Every state is also written in words.
- **Building a tab.** A plum percent tag and the server's step in uppercase mono ink, then a plum bar on a panel track (`scaleX`, eased only when motion is allowed), then a muted note. When the progress has not moved for 6 minutes the note becomes "Taking longer than usual" in ink beside a sand rule, and a Retry button appears. The step is announced once per stage in a polite live region. No new colour pairs: white on plum, ink and muted on paper, plum on panel.
- **Hint and feedback.** The hint sits in a panel well with a sand rule. Feedback is a panel well; in Grill mode it only says feedback is held.
- **Toasts.** Top right, so they never cover the Submit bar. Paper with an ink frame and a plum left rule; errors use a clay rule and an alert role.
- **Results.** Hairline sections: score dial (plum on plum-tint), By area with the four domain tags and plum bars, the improvement plan and deferred feedback as detection boxes in each domain's colour, and the trend line in plum.
- **Settings.** The delete section is a panel well with a 6px clay rule; "Delete everything" is white on clay.
- **Index-refresh dialog.** A paper card with an ink frame over ink at 55%.

## Results data rules

Results reads grades from `GET /sessions/{id}/grades` when the session opens, when the Results tab opens and when a `grading_complete` event arrives. If no event comes 90 seconds after a run starts, the page polls every 10 seconds for a minute, then stops and says so with a "Check again" button. Grill feedback cut to 300 characters ends with a "Shortened" note. Deferred feedback appears only on Results.

## Landing intro

The signed-out page opens with a short motion piece the first time it is shown in a browser session: a closed laptop in the centre opens, its screen shows the sign-in prompt, and the view pushes in until the screen becomes the page. It is the one place the app has an entry sequence.

**Drawing.** HTML and CSS only (`src/intro/LaptopIntro.tsx`, `src/intro/intro.css`), no images, SVG files, WebGL or library. The lid outside is a plum-to-ink gradient with a sand badge, the deck is `--chassis` with a hairline keyboard grid and trackpad in `--chassis-edge`, the front lip is `--chassis-deep` with a sand notch, and the screen is `--paper`. The laptop is sized from one width, `--sw = min(64vw, 62vh)` (`min(66vw, 62vh)` on phones), so it scales with the viewport and never sets the page width. The dot-matrix art shows at 35% around it.

**Beats** (one 4.4s timeline; percentages of it):

| Beat | Time | What happens |
| --- | --- | --- |
| 1. Closed | 0 to 0.44s (0-10%) | The closed laptop fades up 14px into place, seen from above and in front. |
| 2. Opens | 0.44 to 2.1s (10-48%) | The lid swings open on its bottom edge (`rotateX` -90° to 17°, settling back to 14°) while the camera drops from 40° above to 14°. The screen goes from dark to a soft white glow at 1.5 to 2.0s, then to paper. |
| 3. Prompt | 1.9 to 2.7s (44-62%) | The headline, then the SIGN IN tag and its frame, then "Continue to sign in" rise in 0.4em, about 0.18s apart. |
| Hold | 2.7 to 3.3s (62-74%) | Still. |
| 4. Push-in | 3.3 to 4.4s (74-100%) | The whole stage scales by `--k` (2.8, or 5.6 on phones) and moves down so the screen covers the viewport. The miniature copy fades out at 3.6 to 4.0s, the real page fades in from 4.05s and the overlay fades out over the last 0.3s. |

**Rules.**

- Only `transform` and `opacity` animate. `will-change` sits on the moving layers only while `data-intro="playing"` is set, and the overlay is removed from the DOM when the intro ends. The page's own rise-in animations are turned off for the hand-off so nothing replays, and the final page is the same markup and CSS as before.
- The real heading, text and sign-in button are in the DOM from the first frame. The laptop and its miniature copy are `aria-hidden` and ignore the pointer, so a click where the sign-in button sits reaches it. Focusing anything on the real page ends the intro.
- "Skip intro" is a `btn btn-dark` fixed at the bottom right and first in the tab order. It and Escape end the intro at once; if Skip had focus, focus moves to the sign-in button.
- It plays once per browser session (`sessionStorage` key `ic.landingIntro`). With `prefers-reduced-motion: reduce`, or when the flag cannot be read, it never renders. The real page is visible by default and only the `data-intro` attribute hides it, so there is nothing to flash.
- Text on the laptop screen is ink on paper and white on plum, both already in the contrast test.
- Mock builds only: `?scenario=signed-out&introFrame=0.35` freezes the intro at that progress (paused animations with a negative delay). `introFrame=1` is the final page. The query is read only inside the mock-mode branch of `main.tsx`.

## What we leave out on purpose

This is a practice tool, not a landing page. Apart from the landing intro above, no preloader beyond the loading skeleton, no scroll-jacking or smooth-scroll library, no custom cursor or magnetic buttons, no pinned or horizontal scroll sections, no WebGL, no images for decoration and no animation library.

## Accessibility rules that win over style

- WCAG 2.1 AA contrast, checked by the token test and by axe in the Playwright flows.
- A 3px plum focus ring on every control, offset 3px so it reads next to filled buttons.
- Full keyboard use: a skip link, arrow keys, Home and End on the tab bar, Escape closes the session picker and the dialog.
- Every control has a visible label or an accessible name. The mode toggle is a radio group.
- The prompt is always shown as text next to its play button.
- Recording, processing, failed and "answer recorded" states are written in words and announced through live regions.
- Grill mode never shows feedback or hints and never asks for evaluation criteria, until the user submits a tab: then that tab, and only that tab, shows its feedback.
- The left panel is a vertical tab list with `aria-orientation="vertical"`; each tab's status marker is read out in words ("in progress, 2 of 6 answered").
