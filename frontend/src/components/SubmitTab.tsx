import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { TAB_LABELS, type Tab } from "../api/types";
import { useFocusTrap } from "./useFocusTrap";

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** Asks before a tab is submitted. Focus starts on Cancel, because submitting cannot be undone. */
export function SubmitDialog({
  tab,
  answered,
  skipped,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  tab: Tab;
  answered: number;
  skipped: number;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  useFocusTrap(box, true, () => (busy ? undefined : onCancel()), cancel);
  const label = TAB_LABELS[tab];
  return createPortal(
    <div className="dialog-backdrop">
      <div
        ref={box}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="submit-tab-title"
        aria-describedby="submit-tab-body"
      >
        <h2 id="submit-tab-title" className="dialog-title">
          Submit the {label} tab?
        </h2>
        <div id="submit-tab-body">
          <p>
            You answered <strong>{plural(answered, "card")}</strong>
            {skipped > 0 ? (
              <>
                {" "}
                and skipped <strong>{plural(skipped, "card")}</strong>. Skipped cards are left out of the score
              </>
            ) : null}
            .
          </p>
          <p>Once it is submitted you cannot reopen this tab or record new answers in it.</p>
        </div>
        {error ? (
          <p className="error-text" role="alert">
            {error}
          </p>
        ) : null}
        <div className="button-row">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              if (!busy) onConfirm();
            }}
            aria-busy={busy}
          >
            {busy ? "Submitting…" : `Submit ${label}`}
          </button>
          <button ref={cancel} type="button" className="btn" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
        {busy ? (
          <p role="status" className="muted">
            Submitting this tab…
          </p>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}

/** The Submit control that sits at the bottom right of a tab. */
export function SubmitBar({
  tab,
  answered,
  total,
  pending,
  busy,
  error,
  onSubmit,
}: {
  tab: Tab;
  answered: number;
  total: number;
  /** Answers still being checked. Submit waits for them, so none is lost. */
  pending: number;
  busy: boolean;
  error: string | null;
  onSubmit: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const disabled = answered === 0 || pending > 0;
  const note =
    pending > 0
      ? "Waiting for your answer to be checked."
      : answered === 0
        ? "Answer at least one card to submit."
        : `${answered} of ${total} answered`;
  return (
    <div className="submit-bar">
      <p className="submit-note" id={`submit-note-${tab}`}>
        {note}
      </p>
      <button
        type="button"
        className="btn btn-primary"
        disabled={disabled}
        aria-describedby={`submit-note-${tab}`}
        onClick={() => setAsking(true)}
      >
        Submit {TAB_LABELS[tab]}
      </button>
      {asking ? (
        <SubmitDialog
          tab={tab}
          answered={answered}
          skipped={total - answered}
          busy={busy}
          error={error}
          onConfirm={onSubmit}
          onCancel={() => setAsking(false)}
        />
      ) : null}
    </div>
  );
}
