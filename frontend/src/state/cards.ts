import type { CardView, Mode } from "../api/types";

const OPEN = new Set(["not_started", "in_progress"]);

/**
 * A card can take an answer when it is open and has no follow-up under it. The API
 * refuses an answer to a card whose follow-up exists ("answer the follow-up card instead").
 */
export function openCards(cards: CardView[]): CardView[] {
  const parents = new Set(cards.map((c) => c.parent_card_id).filter((id): id is string => !!id));
  return cards.filter((c) => OPEN.has(c.status) && !parents.has(c.card_id));
}

export interface Progress {
  done: number;
  total: number;
}

/** Cards with an answer on its way count as done, so Grill mode moves the bar when the user submits. */
export function progressOf(cards: CardView[], pendingIds: ReadonlySet<string> = new Set()): Progress {
  const open = new Set(openCards(cards).filter((c) => !pendingIds.has(c.card_id)).map((c) => c.card_id));
  return { done: cards.filter((c) => !open.has(c.card_id)).length, total: cards.length };
}

/**
 * The card to show. The one the user is on stays up (so Learning mode can show its feedback)
 * until they move on. Otherwise the first open card. In Grill mode a card whose answer is
 * already sent is skipped while the server is still working on it.
 */
export function pickCard(cards: CardView[], viewingId: string | null, pendingIds: ReadonlySet<string>, mode: Mode): CardView | null {
  const viewing = viewingId ? cards.find((c) => c.card_id === viewingId) : undefined;
  if (viewing) return viewing;
  const open = openCards(cards).filter((c) => mode === "learning" || !pendingIds.has(c.card_id));
  return open[0] ?? null;
}
