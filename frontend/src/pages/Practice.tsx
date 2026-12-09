import { useEffect, useState } from "react";
import { TAB_LABELS, type Tab } from "../api/types";
import { BuildProgress } from "../components/BuildProgress";
import { CardList } from "../components/CardList";
import { CardView } from "../components/CardView";
import type { RecorderDeps } from "../audio/useRecorder";
import { pickCard } from "../state/cards";
import { useApp } from "../state/StoreContext";
import { isBuilding, isStalled } from "../state/store";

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
  const building = data.loaded && !data.error && isBuilding(data.status);
  const now = useNow(building);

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
  const card = pickCard(data.cards, viewing, pendingIds, mode);
  return (
    <div>
      {recorded ? (
        <p className="notice" role="status">
          Answer recorded.
          {card
            ? " Here is your next card."
            : " That was the last card in this tab."}
        </p>
      ) : null}
      {card ? (
        <CardView
          key={card.card_id}
          tab={tab}
          card={card}
          recorderDeps={recorderDeps}
        />
      ) : (
        <div className="state">
          <p>
            {data.cards.length === 0
              ? "There are no cards in this tab yet."
              : "You have answered every card in this tab."}
          </p>
        </div>
      )}
      <CardList
        tab={tab}
        cards={data.cards}
        currentId={card?.card_id ?? null}
        pendingIds={pendingIds}
        mode={mode}
        onPick={(id) => next(tab, id)}
      />
    </div>
  );
}
