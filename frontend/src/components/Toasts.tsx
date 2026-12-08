import type { Toast } from "../state/store";

/** Notifications stay until dismissed, so nobody has to race a timer. */
export function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div className="toasts" role="region" aria-label="Notifications">
      <div role="status" aria-live="polite">
        {toasts
          .filter((t) => t.kind === "info")
          .map((t) => (
            <ToastItem key={t.id} toast={t} onDismiss={onDismiss} />
          ))}
      </div>
      <div role="alert">
        {toasts
          .filter((t) => t.kind === "error")
          .map((t) => (
            <ToastItem key={t.id} toast={t} onDismiss={onDismiss} />
          ))}
      </div>
    </div>
  );
}

function ToastItem({ toast, onDismiss }: { toast: Toast; onDismiss: (id: number) => void }) {
  return (
    <div className={`toast toast-${toast.kind}`}>
      <span>{toast.text}</span>
      <button type="button" onClick={() => onDismiss(toast.id)} aria-label={`Dismiss: ${toast.text}`}>
        Dismiss
      </button>
    </div>
  );
}
