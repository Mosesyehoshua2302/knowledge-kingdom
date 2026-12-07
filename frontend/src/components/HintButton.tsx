import { useState } from "react";
import type { CardView, Mode } from "../api/types";

interface Props {
  card: CardView;
  mode: Mode;
  hintText?: string;
  onRequest: () => Promise<void>;
}

/** Learning mode only. In Grill mode this renders nothing, and the API refuses the route as well. */
export function HintButton({ card, mode, hintText, onRequest }: Props) {
  const [busy, setBusy] = useState(false);
  if (mode !== "learning" || !card.hint_available) return null;

  async function click() {
    setBusy(true);
    try {
      await onRequest();
    } finally {
      setBusy(false);
    }
  }

  const label = hintText || !card.hint_used ? "Show a hint" : "Show the hint again";
  return (
    <div className="hint">
      <button type="button" onClick={() => void click()} disabled={busy} aria-describedby="hint-note">
        {busy ? "Getting the hint…" : label}
      </button>
      <p id="hint-note" className="muted">
        {card.hint_used ? "You used a hint on this card." : "Using a hint lowers this card's score slightly."}
      </p>
      {hintText ? (
        <p className="hint-text" role="note">
          <strong>Hint:</strong> {hintText}
        </p>
      ) : null}
    </div>
  );
}
