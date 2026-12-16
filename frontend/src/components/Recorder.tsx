import { useEffect, useMemo, useState } from "react";
import { toUploadable } from "../audio/wav";
import { formatClock, MAX_RECORDING_SECONDS, useRecorder, type RecorderDeps } from "../audio/useRecorder";
import type { Recording } from "../state/store";

interface Props {
  /** True while an earlier answer for this card is on its way. */
  busy: boolean;
  onSubmit: (recording: Recording) => Promise<void>;
  deps?: RecorderDeps;
  /** "recording" while the microphone is live, "recorded" while an answer waits to be sent. */
  onActiveChange?: (state: "recording" | "recorded" | null) => void;
}

const MESSAGES = {
  denied:
    "Microphone access is blocked. To record, allow the microphone for this site: open the site settings from the lock icon in the address bar, set Microphone to Allow, then reload this page.",
  unavailable: "No microphone was found, or this browser cannot record. Connect a microphone, or try a current version of Chrome, Firefox or Safari.",
  error: "The recording did not work. Please try again.",
} as const;

export function Recorder({ busy, onSubmit, deps, onActiveChange }: Props) {
  const { state, elapsed, audio, start, stop, reset } = useRecorder(deps);
  const [sending, setSending] = useState(false);
  const [prepError, setPrepError] = useState<string | null>(null);

  const previewUrl = useMemo(() => (audio ? URL.createObjectURL(audio.blob) : null), [audio]);
  useEffect(() => () => (previewUrl ? URL.revokeObjectURL(previewUrl) : undefined), [previewUrl]);

  const active = state === "recording" || state === "requesting" ? "recording" : state === "recorded" ? "recorded" : null;
  useEffect(() => {
    onActiveChange?.(active);
  }, [active, onActiveChange]);
  useEffect(() => () => onActiveChange?.(null), [onActiveChange]);
  async function submit() {
    if (!audio) return;
    setSending(true);
    setPrepError(null);
    try {
      const file = await toUploadable(audio.blob);
      await onSubmit({ blob: file.blob, contentType: file.contentType, durationSeconds: audio.seconds });
      reset();
    } catch (e) {
      setPrepError(e instanceof Error ? e.message : "Your recording could not be prepared.");
    } finally {
      setSending(false);
    }
  }

  const recording = state === "recording";
  const announce =
    state === "recording" ? "Recording." : state === "recorded" ? `Recording stopped at ${formatClock(elapsed)}. You can play it back, record again, or submit.` : "";
  const problem = state === "denied" || state === "unavailable" || state === "error" ? MESSAGES[state] : null;

  return (
    <section className="recorder" aria-labelledby="recorder-heading">
      <h3 id="recorder-heading">Your answer</h3>
      <p className={recording ? "clock clock-live" : "clock"}>
        <span role="timer" aria-label="Recording time">
          {formatClock(elapsed)}
        </span>
        <span className="muted"> of {formatClock(MAX_RECORDING_SECONDS)} maximum</span>
      </p>
      <p className="sr-only" role="status">
        {announce}
      </p>
      {problem ? (
        <p className="error-text" role="alert">
          {problem}
        </p>
      ) : null}
      {prepError ? (
        <p className="error-text" role="alert">
          {prepError}
        </p>
      ) : null}
      {/* The user's own recording, played back before submit. There is no text to caption it with. */}
      {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
      {state === "recorded" && previewUrl ? <audio controls src={previewUrl} aria-label="Play back your recording" /> : null}
      <div className="button-row">
        {recording ? (
          <button type="button" className="btn btn-record" onClick={stop}>
            Stop recording
          </button>
        ) : (
          <button type="button" className="btn btn-record" onClick={() => void start()} disabled={state === "requesting" || sending || busy}>
            {state === "recorded" ? "Record again" : state === "denied" || state === "error" ? "Try again" : "Start recording"}
          </button>
        )}
        {state === "recorded" ? (
          <button type="button" className="btn" onClick={reset} disabled={sending}>
            Discard recording
          </button>
        ) : null}
        {state === "recorded" ? (
          <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={sending || busy}>
            {sending ? "Sending…" : "Submit answer"}
          </button>
        ) : null}
      </div>
      {busy ? (
        <p role="status" className="muted">
          Your answer is being processed.
        </p>
      ) : null}
    </section>
  );
}
