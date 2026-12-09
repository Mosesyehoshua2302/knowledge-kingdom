import { useEffect, useRef } from "react";
import { TAB_LABELS, type CardView as Card, type Tab } from "../api/types";
import { useApp } from "../state/StoreContext";
import type { RecorderDeps } from "../audio/useRecorder";
import { AudioButton } from "./AudioButton";
import { FeedbackPanel } from "./FeedbackPanel";
import { HintButton } from "./HintButton";
import { ProgressBar } from "./ProgressBar";
import { Recorder } from "./Recorder";
import { progressOf } from "../state/cards";

const DIFFICULTY = {
  basic: "Basic",
  intermediate: "Intermediate",
  advanced: "Advanced",
} as const;

export function CardView({
  tab,
  card,
  recorderDeps,
}: {
  tab: Tab;
  card: Card;
  recorderDeps?: RecorderDeps;
}) {
  const mode = useApp((s) => s.mode);
  const cards = useApp((s) => s.tabs[tab].cards);
  const pendingMap = useApp((s) => s.pending);
  const result = useApp((s) => s.results[card.card_id]);
  const failure = useApp((s) => s.failures[card.card_id]);
  const hintText = useApp((s) => s.hints[card.card_id]);
  const submit = useApp((s) => s.submitAnswer);
  const hint = useApp((s) => s.requestHint);
  const next = useApp((s) => s.nextCard);
  const refresh = useApp((s) => s.refreshTab);
  const focusCard = useApp((s) => s.focusCard);
  const clearFocus = useApp((s) => s.clearFocus);
  const ref = useRef<HTMLElement>(null);

  // A retry link on Results sends the user here. Move focus to the card so they land on it.
  useEffect(() => {
    if (focusCard !== card.card_id) return;
    ref.current?.focus();
    clearFocus();
  }, [focusCard, card.card_id, clearFocus]);

  const waiting = card.card_id in pendingMap;
  const open = card.status === "not_started" || card.status === "in_progress";
  const progress = progressOf(cards, new Set(Object.keys(pendingMap)));
  const evaluated = result?.status === "evaluated" ? result : null;
  const followUp = evaluated?.follow_up_card?.card_id ?? null;
  const showNext = mode === "learning" && !!evaluated && !waiting;

  return (
    <article
      ref={ref}
      tabIndex={-1}
      className="card"
      data-tab={TAB_LABELS[tab]}
      data-mode={mode}
      aria-labelledby="card-prompt"
      data-card-id={card.card_id}
    >
      <header className="card-head">
        <span className={`chip chip-${card.difficulty}`}>{DIFFICULTY[card.difficulty]}</span>
        <ProgressBar
          done={progress.done}
          total={progress.total}
          label="Progress in this tab"
        />
      </header>
      <p id="card-prompt" className="prompt">
        {card.prompt_content}
      </p>
      <div className="button-row">
        <AudioButton
          url={card.prompt_audio_url}
          label="Play the question"
          onFailed={() => void refresh(tab)}
        />
      </div>
      <HintButton
        card={card}
        mode={mode}
        hintText={hintText}
        onRequest={() => hint(card)}
      />
      {open && !showNext ? (
        <Recorder
          busy={waiting}
          onSubmit={(recording) => submit(card, recording)}
          deps={recorderDeps}
        />
      ) : null}
      <FeedbackPanel
        mode={mode}
        result={result}
        failure={failure}
        waiting={waiting}
      />
      {showNext ? (
        <div className="button-row">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => next(tab, followUp)}
          >
            {followUp ? "Go to the follow-up" : "Next card"}
          </button>
        </div>
      ) : null}
    </article>
  );
}
