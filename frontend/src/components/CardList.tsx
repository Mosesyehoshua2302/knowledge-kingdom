import type { CardStatus, CardView, Mode, Tab } from "../api/types";

const STATUS: Record<CardStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  cleared: "Cleared",
  failed: "Not cleared",
  answered: "Answered",
};

const LEVEL = {
  basic: "Basic",
  intermediate: "Intermediate",
  advanced: "Advanced",
} as const;

interface Props {
  tab: Tab;
  cards: CardView[];
  currentId: string | null;
  pendingIds: ReadonlySet<string>;
  mode: Mode;
  onPick: (cardId: string) => void;
}

/**
 * Every card in the tab as a row. Any card can be opened, so an answered one can be recorded
 * again until the tab is submitted. In Grill mode a card whose answer is still on its way
 * stays closed, so nothing about it shows early.
 */
export function CardList({
  tab,
  cards,
  currentId,
  pendingIds,
  mode,
  onPick,
}: Props) {
  if (cards.length < 2) return null;
  return (
    <section className="card-list" aria-labelledby={`card-list-${tab}`}>
      <h3 id={`card-list-${tab}`}>Questions in this tab</h3>
      <ol className="rows">
        {cards.map((card, i) => {
          const current = card.card_id === currentId;
          const pending = pendingIds.has(card.card_id);
          const pickable = !current && !(mode === "grill" && pending);
          const status = pending
            ? mode === "grill"
              ? "Answered"
              : "Checking"
            : STATUS[card.status];
          const again =
            (card.answers ?? 0) > 1 ? ` · Answered ${card.answers} times` : "";
          const body = (
            <>
              <span className="row-icon" aria-hidden="true">
                {i + 1}
              </span>
              <span className="row-text">
                <span className="row-primary">{card.prompt_content}</span>
                <span className="row-secondary">
                  {LEVEL[card.difficulty]}
                  {card.parent_card_id ? " · Follow-up" : ""}
                </span>
                <span className="row-status">
                  {status}
                  {again}
                  {current ? " · On screen" : ""}
                </span>
              </span>
            </>
          );
          return (
            <li key={card.card_id}>
              {pickable ? (
                <button
                  type="button"
                  className="row row-lift"
                  onClick={() => onPick(card.card_id)}
                >
                  {body}
                </button>
              ) : (
                <div
                  className="row row-static"
                  aria-current={current ? "true" : undefined}
                >
                  {body}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
