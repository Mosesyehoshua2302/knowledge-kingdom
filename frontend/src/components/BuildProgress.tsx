import type { TabProgress } from "../api/types";

/**
 * The building state of one tab: a progress bar with the percent and the step the server
 * reported. When nothing has moved for a while the note says so and Retry appears.
 * Only the step label is announced, politely, so a screen reader hears each stage once.
 */
export function BuildProgress({
  label,
  progress,
  stalled,
  retrying,
  retryError,
  onRetry,
}: {
  label: string;
  progress: TabProgress | null;
  stalled: boolean;
  retrying: boolean;
  retryError: string | null;
  onRetry: () => void;
}) {
  const percent = Math.max(0, Math.min(100, Math.round(progress?.percent ?? 0)));
  const step = progress?.step ?? "Waiting to start";
  const announcement = stalled
    ? `The ${label} tab is taking longer than usual. You can retry it.`
    : `${label} tab: ${step}, ${percent}%.`;
  return (
    <div
      className={`state state-working${stalled ? " state-stalled" : ""}`}
    >
      <h3 className="state-title">Building your {label} tab</h3>
      <div className="build">
        <p className="build-head" aria-hidden="true">
          <span className="tag build-percent">{percent}%</span>
          <span className="build-step">{step}</span>
        </p>
        <div
          role="progressbar"
          aria-label={`Building the ${label} tab`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={`${percent}%, ${step}`}
          className="progress-track build-track"
        >
          <div
            className="progress-fill"
            style={{ transform: `scaleX(${percent / 100})` }}
          />
        </div>
      </div>
      {stalled ? (
        <>
          <p className="build-note build-note-stalled">
            Taking longer than usual
          </p>
          <button
            type="button"
            className="btn"
            disabled={retrying}
            onClick={onRetry}
          >
            {retrying ? "Retrying…" : "Retry this tab"}
          </button>
          {retryError ? (
            <p className="error-text" role="alert">
              {retryError}
            </p>
          ) : null}
        </>
      ) : (
        <p className="build-note">
          We will tell you when it is ready. You can keep working in the other
          tabs.
        </p>
      )}
      <p className="sr-only" role="status" aria-live="polite">
        {retrying ? `Retrying the ${label} tab…` : announcement}
      </p>
    </div>
  );
}
