import type { EvaluationEvent, Mode } from "../api/types";

interface Props {
  mode: Mode;
  result: EvaluationEvent | undefined;
  failure: string | undefined;
  waiting: boolean;
  /** The tab is submitted, so its feedback shows in either mode. */
  revealed?: boolean;
  /** The card has an answer the server has settled. */
  answered?: boolean;
}

const OUTCOME_TEXT = {
  cleared: "Cleared",
  failed: "Not cleared",
  follow_up: "A follow-up question is next",
} as const;

/**
 * Feedback shows in Learning mode, and in Grill mode only once the tab is submitted.
 * Criteria are never listed for a card that was not cleared: the panel shows the score and
 * the written feedback, and for a cleared card the points the user covered.
 */
export function FeedbackPanel({
  mode,
  result,
  failure,
  waiting,
  revealed = false,
  answered = false,
}: Props) {
  const show =
    (mode === "learning" || revealed) && result?.status === "evaluated";
  return (
    <section
      className="feedback"
      aria-labelledby="feedback-heading"
      aria-live="polite"
    >
      <h3 id="feedback-heading">Feedback</h3>
      {failure ? <p className="error-text">{failure}</p> : null}
      {show && result?.status === "evaluated" ? (
        <>
          <p>
            <strong>{OUTCOME_TEXT[result.outcome]}.</strong> Score{" "}
            {result.score} out of 100.
          </p>
          <p>{result.feedback}</p>
          {result.outcome === "cleared" && result.criteria_met.length > 0 ? (
            <>
              <h4>What you covered</h4>
              <ul>
                {result.criteria_met.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </>
          ) : null}
          {result.feedback_audio_url && !revealed ? (
            <p>
              {/* The written feedback above is the text of this audio. */}
              {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
              <audio
                controls
                src={result.feedback_audio_url}
                aria-label="Spoken feedback"
              />
            </p>
          ) : null}
        </>
      ) : revealed ? (
        <p className="muted">
          You did not answer this card before you submitted the tab.
        </p>
      ) : mode === "grill" ? (
        <p className="muted">
          Feedback is held until you submit this tab
          {answered ? ". Your answer is recorded." : "."}
        </p>
      ) : waiting ? (
        <p role="status">Checking your answer…</p>
      ) : (
        <p className="muted">
          Your feedback will show here after you submit an answer.
        </p>
      )}
    </section>
  );
}
