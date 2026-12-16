import { useEffect, useRef, useState } from "react";
import { TAB_LABELS, type CardView as Card, type Tab } from "../api/types";
import { useApp } from "../state/StoreContext";
import type { RecorderDeps } from "../audio/useRecorder";
import { AudioButton } from "./AudioButton";
import { FeedbackPanel } from "./FeedbackPanel";
import { HintButton } from "./HintButton";
import { ProgressBar } from "./ProgressBar";
import { Recorder } from "./Recorder";
import { progressOf } from "../state/cards";
import { isAnswered } from "../state/store";

const DIFFICULTY = {
  basic: "Basic",
  intermediate: "Intermediate",
  advanced: "Advanced",
} as const;

export function CardView({
  tab,
  card,
  locked = false,
  recorderDeps,
  onRecordingChange,
}: {
  tab: Tab;
  card: Card;
  /** The tab is submitted: no recording or hints, and the card's feedback shows in either mode. */
  locked?: boolean;
  recorderDeps?: RecorderDeps;
  /** Tells the page whether a recording is under way or waiting to be sent. */
  onRecordingChange?: (state: "recording" | "recorded" | null) => void;
}) {
  const mode = useApp((s) => s.mode);
  const cards = useApp((s) => s.tabs[tab].cards);
  const pendingMap = useApp((s) => s.pending);
  const latest = useApp((s) => s.results[card.card_id]);
  const failure = useApp((s) => s.failures[card.card_id]);
  const hintText = useApp((s) => s.hints[card.card_id]);
  const submit = useApp((s) => s.submitAnswer);
  const hint = useApp((s) => s.requestHint);
  const next = useApp((s) => s.nextCard);
  const refresh = useApp((s) => s.refreshTab);
  const focusCard = useApp((s) => s.focusCard);
  const clearFocus = useApp((s) => s.clearFocus);
  const ref = useRef<HTMLElement>(null);
  const [again, setAgain] = useState(false);

  // A retry link on Results sends the user here. Move focus to the card so they land on it.
  useEffect(() => {
    if (focusCard !== card.card_id) return;
    ref.current?.focus();
    clearFocus();
  }, [focusCard, card.card_id, clearFocus]);

  const waiting = card.card_id in pendingMap;
  // Once a new answer is on its way, the old outcome is no longer the one that counts.
  // A Grill acknowledgement ("received") never hides an evaluation the server has since revealed.
  const result = waiting
    ? undefined
    : latest?.status === "evaluated"
      ? latest
      : (card.evaluation ?? latest);
  // The API refuses an answer to a card whose follow-up exists: the user answers the follow-up.
  const hasFollowUp = cards.some((c) => c.parent_card_id === card.card_id);
  const answered = isAnswered(card) || result?.status === "evaluated";
  const progress = progressOf(cards, new Set(Object.keys(pendingMap)));
  const evaluated = result?.status === "evaluated" ? result : null;
  const followUp = evaluated?.follow_up_card?.card_id ?? null;
  const showNext = mode === "learning" && !!evaluated && !waiting && !locked;
  const canRecord = !locked && !hasFollowUp;
  // A card with no answer shows the recorder. One that has an answer offers "Record again" first.
  const showRecorder =
    canRecord && (waiting || again || (!answered && !showNext));

  return (
    <article
      ref={ref}
      tabIndex={-1}
      className="card card-raised"
      data-tab={TAB_LABELS[tab]}
      data-mode={mode}
      aria-labelledby="card-prompt"
      data-card-id={card.card_id}
    >
      <header className="card-head">
        <span className="card-tags">
          <span className={`chip chip-${card.difficulty}`}>
            {DIFFICULTY[card.difficulty]}
          </span>
          {(card.answers ?? 0) > 1 ? (
            <span className="chip chip-again">
              Answered {card.answers} times
            </span>
          ) : null}
        </span>
        <ProgressBar
          done={progress.done}
          total={progress.total}
          label="Progress in this tab"
        />
      </header>
      <p id="card-prompt" className="prompt" tabIndex={-1}>
        {card.prompt_content}
      </p>
      <div className="button-row">
        <AudioButton
          url={card.prompt_audio_url}
          label="Play the question"
          onFailed={() => void refresh(tab)}
        />
      </div>
      {locked ? null : (
        <HintButton
          card={card}
          mode={mode}
          hintText={hintText}
          onRequest={() => hint(card)}
        />
      )}
      {showRecorder ? (
        <Recorder
          busy={waiting}
          onSubmit={(recording) => {
            // Once the new answer is sent, the card shows its result and offers Record again.
            setAgain(false);
            return submit(card, recording);
          }}
          deps={recorderDeps}
          onActiveChange={onRecordingChange}
        />
      ) : null}
      <FeedbackPanel
        mode={mode}
        result={result}
        failure={failure}
        waiting={waiting}
        revealed={locked}
        answered={answered}
      />
      {hasFollowUp && !locked ? (
        <p className="muted">
          This card has a follow-up question. Answer the follow-up to carry on.
        </p>
      ) : null}
      {!showRecorder && (showNext || (answered && canRecord)) ? (
        <div className="button-row">
          {showNext ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => next(tab, followUp)}
            >
              {followUp ? "Go to the follow-up" : "Next card"}
            </button>
          ) : null}
          {!canRecord || followUp ? null : (
            <button
              type="button"
              className="btn"
              onClick={() => setAgain(true)}
            >
              Record again
            </button>
          )}
        </div>
      ) : null}
      {again && !waiting ? (
        <p className="muted" id="record-again-note">
          Your newest answer is the one that counts. Earlier answers stay in
          your history.
        </p>
      ) : null}
    </article>
  );
}
