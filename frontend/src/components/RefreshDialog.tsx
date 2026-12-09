import { useEffect, useRef } from "react";

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Asks whether to move the open session to the newest resume index. Modal: focus stays inside
 * until the user answers, Escape counts as "Not now", and focus goes back where it was.
 */
export function RefreshDialog({
  busy,
  error,
  onAccept,
  onDecline,
}: {
  busy: boolean;
  error: string | null;
  onAccept: () => void;
  onDecline: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const accept = useRef<HTMLButtonElement>(null);

  // Latest handler without re-running the focus effect on every render.
  const decline = useRef(onDecline);
  useEffect(() => {
    decline.current = onDecline;
  }, [onDecline]);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    accept.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        decline.current();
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
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      before?.focus?.();
    };
  }, []);

  return (
    <div className="dialog-backdrop">
      <div
        ref={box}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="refresh-title"
        aria-describedby="refresh-body"
      >
        <h2 id="refresh-title" className="dialog-title">
          Use your updated resume?
        </h2>
        <div id="refresh-body">
          <p>
            Your new resume is ready. Switch this session to it so new questions
            draw on the latest version.
          </p>
          <p className="muted">Cards you already have stay as they are.</p>
        </div>
        {error ? (
          <p className="error-text" role="alert">
            {error}
          </p>
        ) : null}
        <div className="button-row">
          {/* Not disabled while busy, so focus stays put. The store ignores a second click. */}
          <button
            ref={accept}
            type="button"
            className="btn btn-primary"
            onClick={onAccept}
            aria-busy={busy}
          >
            {busy ? "Switching…" : "Use updated resume"}
          </button>
          <button type="button" className="btn" onClick={onDecline}>
            Not now
          </button>
        </div>
      </div>
    </div>
  );
}
