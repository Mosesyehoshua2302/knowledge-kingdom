import { useState } from "react";
import { ApiError, type Api } from "../api/client";

/** Placeholder until the grading spec lands. It only starts grading through POST /sessions/{id}/grade. */
export function Results({ api, sessionId }: { api: Api; sessionId: string }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  async function grade() {
    setBusy(true);
    setFailed(false);
    try {
      await api.grade(sessionId);
      setMessage("Grading has started. Your readiness score and plan will show here once the results view is released.");
    } catch (e) {
      setFailed(true);
      setMessage(
        e instanceof ApiError && e.status === 501
          ? "Grading is not available yet. It is coming in an upcoming release."
          : e instanceof Error
            ? e.message
            : "Grading could not be started.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="state">
      <h2 className="state-title">Results</h2>
      <p>When you have practiced, ask for a readiness score and an improvement plan for this session.</p>
      <button type="button" className="btn btn-primary" onClick={() => void grade()} disabled={busy}>
        {busy ? "Starting…" : "Get my readiness score"}
      </button>
      {message ? (
        <p role={failed ? "alert" : "status"} className={failed ? "error-text" : undefined}>
          {message}
        </p>
      ) : null}
    </div>
  );
}
