import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Asks before a session is deleted. Modal: focus stays inside until the user answers, Escape counts
 * as Cancel (unless the request is running), and focus starts on Cancel because the other button
 * cannot be undone.
 */
export function DeleteSessionDialog({
  name,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  name: string;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  // Latest values without re-running the focus effect on every render.
  const latest = useRef({ busy, onCancel });
  useEffect(() => {
    latest.current = { busy, onCancel };
  }, [busy, onCancel]);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    cancel.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (!latest.current.busy) latest.current.onCancel();
        return;
      }
      if (e.key !== "Tab" || !box.current) return;
      const items = Array.from(
        box.current.querySelectorAll<HTMLElement>(FOCUSABLE),
      );
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      const inside = box.current.contains(document.activeElement);
      if (e.shiftKey && (document.activeElement === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    // Capture, so Escape here never also closes the picker behind the dialog.
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      if (before?.isConnected) before.focus();
    };
  }, []);

  return createPortal(
    <div className="dialog-backdrop">
      <div
        ref={box}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-session-title"
        aria-describedby="delete-session-body"
      >
        <h2 id="delete-session-title" className="dialog-title">
          Delete this session?
        </h2>
        <div id="delete-session-body">
          <p>
            <strong className="dialog-name">{name}</strong> will be removed with
            its cards, your recorded answers and its grades. This cannot be
            undone.
          </p>
          <p className="muted">
            Your resume and your other sessions stay as they are.
          </p>
        </div>
        {error ? (
          <p className="error-text" role="alert">
            {error}
          </p>
        ) : null}
        <div className="button-row">
          {/* Not disabled while busy, so focus stays put. The handler ignores a second click. */}
          <button
            type="button"
            className="btn btn-danger"
            onClick={() => {
              if (!busy) onConfirm();
            }}
            aria-busy={busy}
          >
            {busy ? "Deleting…" : "Delete session"}
          </button>
          <button
            ref={cancel}
            type="button"
            className="btn"
            disabled={busy}
            onClick={onCancel}
          >
            Cancel
          </button>
        </div>
        {busy ? (
          <p role="status" className="muted">
            Deleting this session…
          </p>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}
