# 04 Router and provisioning: design

## Split of responsibility

Deterministic work goes in code and Step Functions. Judgment goes in the Router agent. The Router agent is thin: it builds briefs, applies mode and difficulty rules, and decides what to tell the user. Parallel fan-out, retries and timeouts belong to Step Functions.

## State machine `ProvisionSession`

```
(started by the indexer once the JD is indexed, when provision_on_index is on)
PlanTabs (which tabs to build; ready tabs are skipped)
  -> Profile (invoke Profiler, only when no gap_analysis exists)
  -> Parallel
       Branch Company:   CompanyResearcher -> WriteTab(company)
                           -> Behavioral -> WriteTab(behavioral)
       Branch Technical: Technical -> WriteTab(technical)
       Branch Experience: ExperienceAuditor -> WriteTab(experience)
  -> Done
```

- Each `WriteTab` task validates cards, writes them to `SessionState.flashcards`, sets `tab_status`, and posts to the WebSocket API.
- Each branch has a `Catch` that sets `failed` and returns, so one failure does not fail the Parallel state.
- Retry: 2 attempts, exponential backoff, on throttling and timeout errors only.
- Company then Behavioral is one branch so Behavioral starts as soon as the brief exists. Per `tech.md`, Company cards are still written when Company finishes.
- The state machine calls the Profiler, not the Router. The Router agent only builds each tab's brief (`Assign`).

## Re-runs and retry

- `PlanTabs` moves each missing, `provisioning` or `failed` tab to `provisioning` and skips any tab that is `ready` or further on, so a re-run never appends cards twice. A failed mark never overwrites a ready tab.
- The execution input may carry `tabs`. `provisioning.retry.retry_tab(user_id, session_id, tab)` checks the tab is `failed` in that user's session and starts a new execution with `tabs: [tab]` (Company also takes a failed Behavioral with it). It is an internal function; exposing it to the UI needs a new route, which needs approval first.

## Router agent (`agents/router/`)

Tools: `read_session`, `build_brief(tab)`, `set_mode`, `next_difficulty(tab)`. Difficulty rule is plain code in `agents/shared/difficulty.py` (two cleared up, two failed down, clamp at basic/advanced) so it is testable without a model; the Router calls it.

## State concurrency

Specialists write only their own tab keys (`flashcards` items tagged by tab, `tab_status.<tab>`) with DynamoDB `UpdateItem` on nested paths, not read-modify-write of the whole item. Cards live in a list today per `tech.md`; use list-append with a condition on `tab_status` to avoid duplicate writes on retry.

## Notifications

WebSocket Lambda looks up connections by `user_id` in the connection table and posts `{type, session_id, tab}`. Stale connections are removed on `GoneException`.

## Tests

State-machine definition tests, a local run with stubbed specialists (one failing), difficulty rule table tests, and a test that a notification for user A is never sent to user B's connection.
