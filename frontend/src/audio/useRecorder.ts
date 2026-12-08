import { useCallback, useEffect, useRef, useState } from "react";

export const MAX_RECORDING_SECONDS = 180;

export type RecorderState = "idle" | "requesting" | "recording" | "recorded" | "denied" | "unavailable" | "error";

export interface RecordedAudio {
  blob: Blob;
  seconds: number;
}

export interface RecorderDeps {
  getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  MediaRecorderImpl?: typeof MediaRecorder;
  now?: () => number;
}

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];

export function pickMimeType(Impl: Pick<typeof MediaRecorder, "isTypeSupported"> | undefined): string | undefined {
  if (!Impl?.isTypeSupported) return undefined;
  return MIME_CANDIDATES.find((type) => Impl.isTypeSupported(type));
}

export function describeMicError(error: unknown): RecorderState {
  const name = (error as { name?: string } | null)?.name;
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return "denied";
  if (name === "NotFoundError" || name === "DevicesNotFoundError") return "unavailable";
  return "error";
}

/** Record one answer with MediaRecorder. Stops by itself at 3 minutes. */
export function useRecorder(deps: RecorderDeps = {}) {
  const [state, setState] = useState<RecorderState>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [audio, setAudio] = useState<RecordedAudio | null>(null);

  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const chunks = useRef<Blob[]>([]);
  const startedAt = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | undefined>(undefined);
  const depsRef = useRef(deps);
  useEffect(() => {
    depsRef.current = deps;
  });

  const clock = () => (depsRef.current.now ?? Date.now)();

  const release = useCallback(() => {
    clearInterval(timer.current);
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  }, []);

  const stop = useCallback(() => {
    const active = recorder.current;
    if (active && active.state !== "inactive") active.stop();
  }, []);

  const start = useCallback(async () => {
    const Impl = depsRef.current.MediaRecorderImpl ?? (typeof MediaRecorder === "undefined" ? undefined : MediaRecorder);
    const getUserMedia =
      depsRef.current.getUserMedia ?? (navigator.mediaDevices?.getUserMedia ? navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices) : undefined);
    if (!Impl || !getUserMedia) {
      setState("unavailable");
      return;
    }
    setAudio(null);
    setElapsed(0);
    setState("requesting");
    let media: MediaStream;
    try {
      media = await getUserMedia({ audio: true });
    } catch (error) {
      setState(describeMicError(error));
      return;
    }
    stream.current = media;
    chunks.current = [];
    try {
      const mimeType = pickMimeType(Impl);
      const rec = new Impl(media, mimeType ? { mimeType } : undefined);
      recorder.current = rec;
      rec.ondataavailable = (e: BlobEvent) => {
        if (e.data && e.data.size > 0) chunks.current.push(e.data);
      };
      rec.onerror = () => {
        release();
        setState("error");
      };
      rec.onstop = () => {
        const seconds = Math.min(MAX_RECORDING_SECONDS, (clock() - startedAt.current) / 1000);
        release();
        const blob = new Blob(chunks.current, { type: rec.mimeType || mimeType || "audio/webm" });
        if (blob.size === 0) {
          setState("error");
          return;
        }
        setElapsed(Math.floor(seconds));
        setAudio({ blob, seconds });
        setState("recorded");
      };
      startedAt.current = clock();
      rec.start();
      setState("recording");
      timer.current = setInterval(() => {
        const seconds = (clock() - startedAt.current) / 1000;
        setElapsed(Math.min(MAX_RECORDING_SECONDS, Math.floor(seconds)));
        if (seconds >= MAX_RECORDING_SECONDS) stop();
      }, 250);
    } catch {
      release();
      setState("error");
    }
  }, [release, stop]);

  const reset = useCallback(() => {
    const active = recorder.current;
    if (active) {
      active.onstop = null;
      if (active.state !== "inactive") active.stop();
    }
    release();
    chunks.current = [];
    setAudio(null);
    setElapsed(0);
    setState("idle");
  }, [release]);

  useEffect(() => reset, [reset]);

  return { state, elapsed, audio, start, stop, reset };
}

export function formatClock(totalSeconds: number): string {
  const m = Math.floor(totalSeconds / 60);
  const s = Math.floor(totalSeconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}
