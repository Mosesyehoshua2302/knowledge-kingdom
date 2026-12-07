import type { CardStatus, CardView, Mode, Tab } from "../api/types";
import { openCards } from "../state/cards";

const STATUS: Record<CardStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  cleared: "Cleared",
  failed: "Not cleared",
  answered: "Answered",
};

const LEVEL = { basic: "Basic", intermediate: "Intermediate", advanced: "Advanced" } as const;

interface Props {
  tab: Tab;
  cards: CardView[];
  currentId: string | null;
  pendingIds: ReadonlySet<string>;
  mode: Mode;
  onPick: (cardId: string) => void;
}

/** Every card in the tab as a row. Open cards can be picked; settled ones are listed for reference. */
export function CardList({ tab, cards, currentId, pendingIds, mode, onPick }: Props) {
  if (cards.length < 2) return null;
  const pickable = new Set(openCards(cards).filter((c) => mode === "learning" || !pendingIds.has(c.card_id)).map((c) => c.card_id));
  return (
    <section className="card-list" aria-labelledby={`card-list-${tab}`}>
      <h3 id={`card-list-${tab}`}>All cards in this tab</h3>
      <ol className="rows">
        {cards.map((card, i) => {
          const current = card.card_id === currentId;
          const status = pendingIds.has(card.card_id) ? (mode === "grill" ? "Answered" : "Checking") : STATUS[card.status];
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
                <span className="row-status">{current ? `${status} · On screen` : status}</span>
              </span>
            </>
          );
          return (
            <li key={card.card_id}>
              {pickable.has(card.card_id) && !current ? (
                <button type="button" className="row" onClick={() => onPick(card.card_id)}>
                  {body}
                </button>
              ) : (
                <div className="row row-static" aria-current={current ? "true" : undefined}>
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
