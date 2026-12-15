# 10 Focus topics and card count: design

## Decisions (user, recorded before build)

1. Topics come from the Profiler's output, built in code. No new topic agent.
2. Card count is per tab, 4 to 24, default 10.
3. Picking topics holds up the build of Technical, Behavioral and Experience. There is no timeout; "Use defaults" is the explicit skip. Company builds right away.
4. The Shared Specialist Contract changes from "Create 8-12 cards per tab" to use the count in the brief (default 8-12). Approved.

## Flow

```
indexer -> ProvisionSession
  PlanTabs -> Profile -> BuildTopics (code)
  -> Parallel
       Company branch: Company -> WriteTab(company)        (unchanged, starts now)
       Focus branch:   MarkAwaitingFocus(technical, behavioral, experience)
                       -> WaitForFocus (task token)
                       -> Behavioral waits for the company brief as today
                       -> Technical, Behavioral, Experience build with the selection
```

- `BuildTopics` is a Lambda that turns `gap_analysis` into `focus_topics{tab: [{topic_id, label, kind, critical, sources[]}]}` on the session row. `topic_id` is a short hash of tab and normalised label, stable across reruns. Only sources the Profiler cited are kept.
- `WaitForFocus` uses the Step Functions `.waitForTaskToken` pattern. The token is stored on the session row (`focus_task_token`, never sent to the client). The route below calls `SendTaskSuccess` with the selection. The token wait has a long heartbeat-free timeout (7 days) so an abandoned session ends cleanly as `awaiting_focus` expired, and can be restarted through the existing retry route.
- Alternative considered: end the execution after the Profiler and start a second one from the route. Simpler to test, but it splits one session's build across two executions and loses the Company-to-Behavioral wait. The task token keeps one execution per build.

## Contract changes (need a tech.md edit at build time)

- `GET /sessions/{id}/focus` returns `{status, topics{tab: [...]}, counts{tab: n}, defaults{count: 10, min: 4, max: 24}}`. 404 for another user's session.
- `PATCH /sessions/{id}` gains `focus: {technical?: {topic_ids[], count}, behavioral?: {...}, experience?: {...}}` and `use_defaults: true`. Validation: topic_ids must exist in that tab's `focus_topics`; count is an integer 4 to 24. While the session is `awaiting_focus`, a valid focus or use_defaults releases the task token. After the build, a changed focus for a tab rebuilds that tab through the retry path.
- New WebSocket event `focus_ready {session_id}` when the topics are written.
- `tab_status` gains `awaiting_focus`.
- SessionState gains `focus_topics{}`, `focus{tab: {topic_ids[], count}}` and the internal `focus_task_token`.

## Specialists

- The brief gains `focus_topics` (labels and source chunk ids for the selected topics) and `card_count`. The Router's brief allow-list is extended for these two fields only.
- Retrieval: selected topics' labels are used as the first queries and their source chunks are always included; general queries fill the rest.
- The REPLY FORMAT block says "exactly N cards" and names the focus topics. Post-checks take the count from the brief.
- Batching: counts above 12 are split into batches of at most 12. Each later batch gets the earlier batches' topics as covered topics and their prompts as "do not repeat". Card ids continue across batches. The guardrail runs per card as today. Progress reports a step per batch so percent stays monotonic.

## Rebuild after a change

A changed focus or count for a built tab marks only that tab `provisioning` and runs a single-tab build. Answered cards (any status other than `not_started`) and their attempts stay; unanswered cards are replaced. Topic coverage from answered cards is passed as covered topics.

## UI

- After the Profiler, the session opens on a "Choose your focus" view: three columns (stacked on phones) for Technical, Behavioral and Experience. Topics are checkable chips; critical gaps get a clay tag. Each column has a card-count stepper (4 to 24) and a note when the count is high for the topics picked. Company shows "Building now".
- Buttons: "Start" (primary) and "Use defaults" (outlined). Both are keyboard accessible and follow DESIGN.md.
- A "Change focus" entry in the session menu reopens the picker for a built session and explains which tabs will rebuild.

## Risks

- Topic labels from the Profiler can be coarse ("AWS"). If users find them too broad, a later version can add a topic agent; the data shape above already allows it.
- 24 cards on one topic will repeat. The warning and the batching "do not repeat" list reduce it but do not remove it.
- Cost and time roughly double at 24 cards per tab.

- Technical validation (tool gateway spec) must handle the larger card counts (4 to 24) and batches.
## Tests

Topic building from fixture gap analyses (sources kept and dropped, merging, ids stable), PATCH validation, task-token release and the 7-day expiry path in the ASL runner, Company builds while others wait, per-tab counts in post-checks, batching with no repeats and continuous ids, progress across batches, rebuild keeps answered cards, isolation matrix for the new route, contract text test updated for the approved prompt change, and Playwright plus axe for the picker.
