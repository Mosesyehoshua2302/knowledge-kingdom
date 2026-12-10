import { TAB_LABELS, type CardView, type Mode, type SubmitTabResponse, type Tab } from "../api/types";

const OUTCOME = { cleared: "Cleared", failed: "Not cleared", follow_up: "Partly answered" } as const;

/** A submitted tab: its score, how many cards were answered and skipped, and each card's feedback. */
export function TabSummary({
  tab,
  mode,
  result,
  cards,
}: {
  tab: Tab;
  mode: Mode;
  result: SubmitTabResponse | null;
  cards: CardView[];
}) {
  const label = TAB_LABELS[tab];
  const prompt = (id: string) => cards.find((c) => c.card_id === id)?.prompt_content ?? "";
  return (
    <section className="tab-summary" aria-labelledby={`summary-${tab}`}>
      <h3 id={`summary-${tab}`} className="sr-only">
        {label} tab score
      </h3>
      {result ? (
        <>
          <div className="summary-score">
            <span className="summary-number">{result.score ?? "–"}</span>
            <span className="summary-of">out of 100</span>
          </div>
          <p className="mono-note">
            {result.answered} answered · {result.skipped} skipped · Submitted
          </p>
          <p className="muted">
            This tab is submitted and locked. Skipped cards are left out of the score.
          </p>
          {result.feedback.length > 0 ? (
            <>
              <h4 className="summary-heading">
                {mode === "grill" ? "Your held feedback" : "Feedback on each card"}
              </h4>
              <ol className="summary-list">
                {result.feedback.map((item) => (
                  <li key={item.card_id} className="box summary-item" data-tag={OUTCOME[item.outcome]}>
                    <p className="summary-prompt">{prompt(item.card_id)}</p>
                    <p className="mono-note">
                      Score {item.score} of 100{item.hint_used ? " · Hint used" : ""}
                    </p>
                    <p>{item.feedback}</p>
                  </li>
                ))}
              </ol>
            </>
          ) : null}
        </>
      ) : (
        <p role="status">Loading your score…</p>
      )}
    </section>
  );
}
