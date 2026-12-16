# 10 Focus topics and card count: requirements

Status: built, not yet deployed. Decisions are recorded in design.md.

Goal: let the user choose which topics a session focuses on and how many cards each tab gets, instead of a fixed 8 to 12 cards drawn from the whole JD.

## Topic selection

1. WHEN a session's gap analysis is written, THE SYSTEM SHALL build a list of candidate topics from the Profiler's output, in code, with no extra model call: critical gaps and matched skills for Technical, competencies for Behavioral, and verification points for Experience. Each topic has a short label, its tab, and the chunk ids it cites.
2. EACH topic SHALL cite at least one chunk id that the Profiler cited for this user and session. Topics with no valid source SHALL be dropped. Duplicate labels within a tab SHALL be merged.
3. THE Company tab SHALL have no topic picker and SHALL start building as soon as the gap analysis exists, as today.
4. AFTER the Profiler finishes, THE Technical, Behavioral and Experience tabs SHALL wait for the user's choice. Their status SHALL be `awaiting_focus`, and the user SHALL be notified that topics are ready to pick.
5. THE UI SHALL show the candidate topics grouped by tab, with critical gaps marked and listed first, plus a card-count control per tab.
6. THE user MAY select any number of topics per tab, or none. Selecting none for a tab SHALL mean "cover the whole JD" for that tab, which is today's behaviour.
7. A "Start" action SHALL save the selection and card counts and start building. A "Use defaults" action SHALL start building with no topics selected and default counts. Nothing builds until one of the two is chosen.
8. A session left in `awaiting_focus` SHALL stay there across reloads and devices, and the picker SHALL reopen when the session is opened.
9. WHEN topics are selected for a tab, THE specialist SHALL build that tab's cards around those topics first, and only use other JD or resume topics to reach the card count if the selected ones run out.
10. THE user SHALL be able to change the selection or count later. This rebuilds only the affected tabs. Cards already answered SHALL keep their history and stay in the tab.

## Card count

11. THE user SHALL choose a card count per tab, from 4 to 24. The default SHALL be 10.
12. Follow-up cards SHALL not count against the card count.
13. THE post-checks SHALL enforce the chosen count for each tab instead of the fixed 8 to 12.
14. A count above 12 SHALL be generated in batches of at most 12, with covered topics and earlier questions passed to later batches so no question repeats.
15. tab_progress SHALL stay monotonic and accurate across batches.
16. THE UI SHALL warn when the count is high for the number of topics selected (for example, more than 6 cards per selected topic), because questions start to repeat.

## Constraints

17. Every read and write stays scoped to user_id and session_id. The selection and counts come from the user's request and the session row, never from the model.
18. THE Shared Specialist Contract line "Create 8-12 cards per tab" SHALL change to use the count in the brief, with 8 to 12 as the default when the brief has none. The user approved this prompt change.
19. Grading weights and scoring are unchanged. A tab with few cards still produces a domain score, and the null-domain rule for tabs with no answered cards is unchanged.
20. Learning and Grill mode rules, the retry route and the stalled-tab handling SHALL keep working; `awaiting_focus` is not a stalled state.
