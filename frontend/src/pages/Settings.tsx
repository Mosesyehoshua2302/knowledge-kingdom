import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { Api } from "../api/client";

/** What the person types to confirm. Shown on screen, compared without case. */
export const CONFIRM_WORD = "DELETE";

type Step =
  | { kind: "idle" }
  | { kind: "confirm"; error?: string }
  | { kind: "deleting" }
  | { kind: "done" };

/**
 * Settings, with the one thing it holds in v1: deleting the user's data.
 * The request starts the deletion and returns at once; the data goes in the background.
 * After that the user is signed out. The sign-in account itself stays.
 */
export function Settings({
  api,
  onDeleted,
  onBack,
  signOutDelayMs = 8000,
}: {
  api: Api;
  /** Called once the deletion has started. Clears local state and signs out. */
  onDeleted: () => void;
  onBack: () => void;
  signOutDelayMs?: number;
}) {
  const [step, setStep] = useState<Step>({ kind: "idle" });
  const [typed, setTyped] = useState("");
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);
  const doneHeading = useRef<HTMLHeadingElement>(null);
  const startButton = useRef<HTMLButtonElement>(null);
  const firstRender = useRef(true);
  const matches = typed.trim().toUpperCase() === CONFIRM_WORD;

  // Move focus with the flow: into the field when it opens, back to the button when
  // it is cancelled, and to the result when it is done.
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    if (step.kind === "confirm" && !step.error) input.current?.focus();
    if (step.kind === "idle") startButton.current?.focus();
    if (step.kind === "done") doneHeading.current?.focus();
  }, [step]);

  useEffect(() => {
    if (step.kind !== "done") return;
    const timer = window.setTimeout(onDeleted, signOutDelayMs);
    return () => window.clearTimeout(timer);
  }, [step.kind, onDeleted, signOutDelayMs]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!matches || step.kind === "deleting") return;
    setStep({ kind: "deleting" });
    try {
      await api.deleteProfile();
      setStep({ kind: "done" });
    } catch {
      setStep({
        kind: "confirm",
        error: "We could not start deleting your data. Nothing was removed. Please try again.",
      });
    }
  }

  if (step.kind === "done") {
    return (
      <section className="settings" aria-labelledby="settings-done">
        <h2 id="settings-done" className="page-title" ref={doneHeading} tabIndex={-1}>
          Your data is being deleted
        </h2>
        <p role="status">
          We have started removing everything. It finishes in the background over the next few minutes.
        </p>
        <p className="muted">We are signing you out now.</p>
        <div className="button-row">
          <button type="button" className="btn btn-primary" onClick={onDeleted}>
            Sign out now
          </button>
        </div>
      </section>
    );
  }

  const busy = step.kind === "deleting";
  return (
    <section className="settings" aria-labelledby="settings-title">
      <h2 id="settings-title" className="page-title">
        Settings
      </h2>
      <div className="panel danger-zone">
        <h3>Delete my data</h3>
        <p>This removes everything Interview Coach keeps about you:</p>
        <ul className="plain-list">
          <li>your resume and every version of it</li>
          <li>your job descriptions and practice sessions</li>
          <li>your recorded answers, transcripts and feedback</li>
          <li>your readiness scores and history</li>
        </ul>
        <p className="muted">
          Your sign-in account stays, so you can sign in again later and start fresh. This cannot be undone.
        </p>
        {step.kind === "idle" ? (
          <div className="button-row">
            <button
              ref={startButton}
              type="button"
              className="btn btn-danger"
              onClick={() => setStep({ kind: "confirm" })}
            >
              Delete my data
            </button>
            <button type="button" className="btn btn-quiet" onClick={onBack}>
              Back to practice
            </button>
          </div>
        ) : (
          <form onSubmit={(e) => void submit(e)} aria-busy={busy} noValidate>
            <div className="field">
              <label htmlFor={inputId}>Type {CONFIRM_WORD} to confirm</label>
              <input
                ref={input}
                id={inputId}
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                aria-invalid={step.kind === "confirm" && step.error ? true : undefined}
              />
            </div>
            {step.kind === "confirm" && step.error ? (
              <p className="error-text" role="alert">
                {step.error}
              </p>
            ) : null}
            {busy ? (
              <p role="status" className="muted">
                Starting the deletion…
              </p>
            ) : null}
            <div className="button-row">
              <button type="submit" className="btn btn-danger" disabled={!matches || busy}>
                {busy ? "Deleting…" : "Delete everything"}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => {
                  setTyped("");
                  setStep({ kind: "idle" });
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
