# 08 Remaining specialists and grading: requirements

## Specialists

1. THE Technical Specialist SHALL produce 8-12 `technical` cards, prioritising critical gaps, using the prompt in `agent-prompts.md` 3.4 and the shared contract.
2. THE Behavioral Specialist SHALL produce `behavioral` cards from JD competencies and the `company_brief`, with evaluation criteria covering each STAR element plus the competency, using prompt 3.5.
3. IF no `company_brief` is available, THEN THE Behavioral Specialist SHALL still run on competencies alone and mark the brief as missing in its output metadata.
4. THE Company Researcher SHALL write a `company_brief` with mission, values, products, recent_news and likely_themes, each fact carrying a source and date, using prompt 3.7.
5. IF a fact cannot be sourced, THEN THE brief SHALL mark it `unknown` instead of filling it in.
6. THE Company Researcher SHALL then produce `company` cards.

## Grading

7. WHEN the user calls `POST /sessions/{id}/grade`, THE SYSTEM SHALL pass the full session history to the Grading Agent (prompt 3.8) and write the result to `GradingHistory`.
8. THE domain scores SHALL weight harder cards more (basic 1, intermediate 2, advanced 3) and reduce a card's score by 10% when `hint_used` is true.
9. THE weighting and hint penalty SHALL be computed in code; THE Grading Agent SHALL write the rationale and improvement plan from those numbers.
10. THE improvement plan SHALL list the top three weaknesses, practice for each, and card ids to retry.
11. THE result SHALL compare against the user's previous grades and state improvement or decline.
12. IN Grill mode, THE result SHALL include the deferred feedback per card; IN Learning mode it SHALL NOT repeat feedback already shown.
13. IF a domain has no answered cards, THEN its score SHALL be null and excluded from `readiness_score`.
14. THE UI Results view SHALL show readiness score, domain scores, plan, retry links, and a trend across sessions.
