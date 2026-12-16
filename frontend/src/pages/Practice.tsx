import { useCallback, useEffect, useState } from "react";
import { TABS, TAB_LABELS, type Tab } from "../api/types";
import { BuildProgress } from "../components/BuildProgress";
import { CardList } from "../components/CardList";
import { CardView } from "../components/CardView";
import { FocusPanel } from "../components/FocusPicker";
import { FocusStrip } from "../components/FocusStrip";
import { SubmitBar } from "../components/SubmitTab";
import { SwapController, SwapStage } from "../components/SwapStage";
import { TabSummary } from "../components/TabSummary";
import type { RecorderDeps } from "../audio/useRecorder";
import { pickCard } from "../state/cards";
import { useApp } from "../state/StoreContext";
import {
  isAnswered,
  isAwaitingFocus,
  isBuilding,
  isPractising,
  isStalled,
} from "../state/store";

/** The current time, updated every `ms` while `active`, so a stall shows without new data. */
function useNow(active: boolean, ms = 15_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(timer);
  }, [active, ms]);
  return now;
}

export function Practice({
  tab,
  recorderDeps,
}: {
  tab: Tab;
  recorderDeps?: RecorderDeps;
}) {
  const label = TAB_LABELS[tab];
  const data = useApp((s) => s.tabs[tab]);
  const mode = useApp((s) => s.mode);
  const viewing = useApp((s) => s.viewing[tab]);
  const pending = useApp((s) => s.pending);
  const recorded = useApp((s) => s.recorded[tab]);
  const refresh = useApp((s) => s.refreshTab);
  const next = useApp((s) => s.nextCard);
  const retry = useApp((s) => s.retryTab);
  const retrying = useApp((s) => s.retrying[tab]);
  const retryError = useApp((s) => s.retryError[tab]);
  const submitted = useApp((s) => s.submitted[tab]);
  const submitting = useApp((s) => s.submitting[tab]);
  const submitError = useApp((s) => s.submitError[tab]);
  const submitTab = useApp((s) => s.submitTab);
  const building = data.loaded && !data.error && isBuilding(data.status);
  const now = useNow(building);
  const [swap] = useState(() => new SwapController());
  // A live or unsent recording on the open card. Opening another card would throw it away.
  const [recording, setRecording] = useState<"recording" | "recorded" | null>(
    null,
  );
  const [blocked, setBlocked] = useState<string | null>(null);
  const onRecordingChange = useCallback(
    (state: "recording" | "recorded" | null) => {
      setRecording(state);
      if (!state) setBlocked(null);
    },
    [],
  );

  if (!data.loaded) {
    return (
      <div className="state skeleton" role="status">
        <span className="sr-only">Loading the {label} tab…</span>
        <div className="skeleton-bar" />
        <div className="skeleton-bar short" />
      </div>
    );
  }

  if (data.error && data.cards.length === 0) {
    return (
      <div className="state">
        <p className="error-text" role="alert">
          {data.error}
        </p>
        <button type="button" className="btn" onClick={() => void refresh(tab)}>
          Try again
        </button>
      </div>
    );
  }

  if (data.status === "failed") {
    return (
      <div className="state state-failed">
        <h3 className="state-title">The {label} tab could not be built</h3>
        <p>
          Something went wrong while preparing these cards. Your other tabs are
          not affected.
        </p>
        <button
          type="button"
          className="btn"
          disabled={retrying}
          onClick={() => void retry(tab)}
        >
          {retrying ? "Retrying…" : "Retry this tab"}
        </button>
        <p className="sr-only" role="status">
          {retrying ? `Retrying the ${label} tab…` : ""}
        </p>
        {retryError ? (
          <p className="error-text" role="alert">
            {retryError}
          </p>
        ) : null}
      </div>
    );
  }

  // The three focus tabs show the same picker until the user chooses. Company never waits.
  if (isAwaitingFocus(data.status)) return <FocusPanel />;

  if (isBuilding(data.status)) {
    return (
      <BuildProgress
        label={label}
        progress={data.progress}
        stalled={isStalled(data, now)}
        retrying={retrying}
        retryError={retryError}
        onRetry={() => void retry(tab)}
      />
    );
  }

  const pendingIds = new Set(Object.keys(pending));
  const locked = data.status === "submitted";
  const card = locked
    ? (data.cards.find((c) => c.card_id === viewing) ?? data.cards[0] ?? null)
    : pickCard(data.cards, viewing, pendingIds, mode);
  const answered = data.cards.filter(isAnswered).length;
  const pendingHere = data.cards.filter((c) =>
    pendingIds.has(c.card_id),
  ).length;
  return (
    <div className="practice">
      <FocusStrip tab={tab} />
      {locked ? (
        <>
          <TabSummary
            tab={tab}
            mode={mode}
            result={submitted}
            cards={data.cards}
          />
          <ReadinessOffer />
        </>
      ) : null}
      {recorded && !locked ? (
        <p className="notice" role="status">
          Answer recorded.
          {card
            ? " Here is your next card."
            : " That was the last card in this tab."}
        </p>
      ) : null}
      <div className="practice-body">
        <SwapStage controller={swap} cardId={card?.card_id ?? null}>
          {card ? (
            <CardView
              key={card.card_id}
              tab={tab}
              card={card}
              locked={locked}
              recorderDeps={recorderDeps}
              onRecordingChange={onRecordingChange}
            />
          ) : (
            <div className="state">
              <p>
                {data.cards.length === 0
                  ? "There are no cards in this tab yet."
                  : "You have answered every card in this tab. Pick any card in the list to record it again, or submit the tab."}
              </p>
            </div>
          )}
        </SwapStage>
        <div className="recede">
          <CardList
            tab={tab}
            cards={data.cards}
            currentId={card?.card_id ?? null}
            pendingIds={pendingIds}
            mode={mode}
            message={blocked}
            onPick={(id, row) => {
              // Never lose a recording: the user stops, then submits or discards it first.
              if (recording) {
                setBlocked(
                  recording === "recording"
                    ? "You are recording an answer. Stop the recording, then submit or discard it before you open another card."
                    : "Your recording has not been sent. Submit or discard it before you open another card.",
                );
                return;
              }
              swap.start(row);
              next(tab, id);
            }}
          />
        </div>
      </div>
      {isPractising(data.status) && data.cards.length > 0 ? (
        <SubmitBar
          tab={tab}
          answered={answered}
          total={data.cards.length}
          pending={pendingHere}
          busy={submitting}
          error={submitError}
          onSubmit={() => void submitTab(tab)}
        />
      ) : null}
    </div>
  );
}

/** Offered once all four card tabs are submitted. The full grade is available at any time on Results. */
export function ReadinessOffer() {
  const tabs = useApp((s) => s.tabs);
  const setActive = useApp((s) => s.setActiveTab);
  const startGrading = useApp((s) => s.startGrading);
  if (!TABS.every((t) => tabs[t].status === "submitted")) return null;
  return (
    <div className="readiness-offer">
      <p>All four tabs are submitted.</p>
      <button
        type="button"
        className="btn btn-primary"
        onClick={() => {
          setActive("results");
          void startGrading();
        }}
      >
        Get your readiness report
      </button>
    </div>
  );
}
