import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
/** Length of the card swap, inside the 300 to 450ms the design allows. */
export const SWAP_MS = 380;
/** The same width the CSS uses for the two-column tab view (see DESIGN.md). */
export const TWO_COLUMN_QUERY = "(min-width: 64rem)";
// Mock builds only: `?swapFrame=0.5` freezes every swap at that progress (paused animations),
// so screenshots can show its start, middle and end. Set once from main.tsx.
let frozenFrame: number | undefined;
export function setSwapFrame(frame: number | undefined) {
  frozenFrame = frame;
}
function matches(query: string) {
  return (
    typeof window.matchMedia === "function" && window.matchMedia(query).matches
  );
}
function center(rect: DOMRect) {
  return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
}
/** The transform that puts `el` (now at `at`) over `target`, scaled to its width. */
function toward(at: DOMRect, target: DOMRect, clampTo?: DOMRect) {
  const a = center(at);
  const t = center(target);
  const y = clampTo
    ? Math.min(Math.max(t.y, clampTo.top), clampTo.bottom)
    : t.y;
  const s = Math.max(target.width / at.width, 0.2);
  return `translate(${t.x - a.x}px, ${y - a.y}px) scale(${s})`;
}
/**
 * Swaps the open card for one picked from the list, FLIP style.
 * `start` runs before the store switches cards: it copies the old card into a ghost that sits
 * exactly where the card was. `land` runs after React has put the new card in place, before
 * paint: it moves focus to the new prompt, then measures. Beside the list, the new card starts
 * shrunk over its row and grows into place while the ghost shrinks back to its own row and fades.
 * Stacked, the new card rises 24px and the ghost fades down. Only transform and opacity animate,
 * with `will-change` set while they run. A new swap cancels the running one first, so there is
 * never more than one ghost.
 */
export class SwapController {
  private stage: HTMLElement | null = null;
  private layer: HTMLElement | null = null;
  private armed = false;
  private list: HTMLElement | null = null;
  private oldId: string | null = null;
  private running: Animation[] = [];
  private ghost: HTMLElement | null = null;
  private target: HTMLElement | null = null;
  /** The stage holds the open card; the layer is where the outgoing copy travels. */
  attach(stage: HTMLElement | null, layer: HTMLElement | null) {
    this.stage = stage;
    this.layer = layer;
  }
  start(row: HTMLElement) {
    this.cancel();
    this.armed = true;
    this.list = row.closest<HTMLElement>(".card-list");
    const card = this.stage?.querySelector<HTMLElement>(
      "article.card[data-card-id]",
    );
    this.oldId = card?.dataset.cardId ?? null;
    const animate =
      !!card &&
      !!this.layer &&
      !matches("(prefers-reduced-motion: reduce)") &&
      typeof card.animate === "function";
    if (animate) this.ghost = copy(card, this.layer!);
    // React swaps the card in the same event. If nothing landed by the next task, drop the swap.
    setTimeout(() => {
      if (this.armed) this.cancel();
    }, 0);
  }
  land(cardId: string | null) {
    if (!this.armed || !this.stage) return;
    this.armed = false;
    const card = this.stage.querySelector<HTMLElement>(
      "article.card[data-card-id]",
    );
    if (!card || card.dataset.cardId !== cardId || cardId === this.oldId) {
      this.cancel();
      return;
    }
    // Focus moves with the card, so keyboard and screen reader users land on the new question.
    card.querySelector<HTMLElement>("#card-prompt")?.focus();
    const ghost = this.ghost;
    if (!ghost || (frozenFrame !== undefined && frozenFrame >= 1)) {
      this.cancel();
      return;
    }
    const wide = matches(TWO_COLUMN_QUERY);
    const slot = (id: string | null) =>
      id
        ? this.list
            ?.querySelector<HTMLElement>(`[data-row-id="${CSS.escape(id)}"]`)
            ?.getBoundingClientRect()
        : undefined;
    const rows = this.list?.querySelector(".rows")?.getBoundingClientRect();
    const newSlot = wide ? slot(cardId) : undefined;
    const oldSlot = wide ? slot(this.oldId) : undefined;
    const inFrom = newSlot
      ? toward(card.getBoundingClientRect(), newSlot, rows)
      : "translateY(24px)";
    const outTo = oldSlot
      ? toward(ghost.getBoundingClientRect(), oldSlot, rows)
      : "translateY(24px)";
    const ease =
      getComputedStyle(document.documentElement)
        .getPropertyValue("--ease")
        .trim() || "cubic-bezier(0.2, 0.8, 0.2, 1)";
    const options: KeyframeAnimationOptions = {
      duration: SWAP_MS,
      easing: ease,
    };
    for (const el of [card, ghost]) el.style.willChange = "transform, opacity";
    this.target = card;
    // The end frames are left empty so each card finishes on its own resting transform (the lift).
    const incoming = card.animate(
      [{ transform: inFrom, opacity: 0 }, { opacity: 1, offset: 0.6 }, {}],
      options,
    );
    const outgoing = ghost.animate(
      [
        { opacity: 1 },
        { opacity: 0, offset: 0.55 },
        { transform: outTo, opacity: 0 },
      ],
      options,
    );
    this.running = [incoming, outgoing];
    if (frozenFrame !== undefined) {
      for (const a of this.running) {
        a.pause();
        a.currentTime = frozenFrame * SWAP_MS;
      }
      return;
    }
    incoming.onfinish = () => {
      if (this.running[0] === incoming) this.cancel();
    };
  }
  /** Ends the swap at once: no ghost, no running animation, no leftover will-change. */
  cancel() {
    for (const a of this.running) a.cancel();
    this.running = [];
    this.ghost?.remove();
    this.ghost = null;
    if (this.target) this.target.style.willChange = "";
    this.target = null;
    this.armed = false;
  }
  /** True while a swap is on screen. Tests use it. */
  get active() {
    return this.running.length > 0;
  }
}
/** A still, hidden copy of the card at the card's place in the stage. */
function copy(card: HTMLElement, layer: HTMLElement) {
  const ghost = card.cloneNode(true) as HTMLElement;
  for (const el of ghost.querySelectorAll("[id]")) el.removeAttribute("id");
  for (const el of ghost.querySelectorAll("audio")) el.remove();
  for (const attr of ["tabindex", "aria-labelledby", "data-card-id"])
    ghost.removeAttribute(attr);
  ghost.setAttribute("aria-hidden", "true");
  ghost.setAttribute("inert", "");
  ghost.classList.add("card-ghost");
  ghost.style.left = `${card.offsetLeft}px`;
  ghost.style.top = `${card.offsetTop}px`;
  ghost.style.width = `${card.offsetWidth}px`;
  layer.append(ghost);
  return ghost;
}
/** The card area: the open card, and the layer the outgoing card travels in. */
export function SwapStage({
  controller,
  cardId,
  children,
}: {
  controller: SwapController;
  cardId: string | null;
  children: ReactNode;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const layer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    controller.attach(stage.current, layer.current);
    controller.land(cardId);
  }, [controller, cardId]);
  useEffect(() => () => controller.cancel(), [controller]);
  return (
    <div className="stage" ref={stage}>
      {children}
      <div className="swap-layer" aria-hidden="true" ref={layer} />
    </div>
  );
}
