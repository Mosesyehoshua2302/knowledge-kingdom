import { useCallback, useEffect, useState } from "react";

/** sessionStorage flag: set once the intro has started in this browser session. */
export const INTRO_KEY = "ic.landingIntro";
/** Whole sequence, in milliseconds. Keep in step with --intro-d in intro.css. */
export const INTRO_MS = 4400;

export interface IntroEnv {
  reducedMotion: boolean;
  /** null when the browser will not give us session storage. */
  storage: Pick<Storage, "getItem" | "setItem"> | null;
}

/** The intro plays when motion is allowed and the flag is readable and not yet set. If the flag cannot be read we show the final state. */
export function shouldPlayIntro(env: IntroEnv): boolean {
  if (env.reducedMotion || !env.storage) return false;
  try {
    return env.storage.getItem(INTRO_KEY) === null;
  } catch {
    return false;
  }
}

export function markIntroPlayed(storage: IntroEnv["storage"]): void {
  try {
    storage?.setItem(INTRO_KEY, "1");
  } catch {
    // The intro just plays again next time. Nothing to report.
  }
}

export function readIntroEnv(): IntroEnv {
  let storage: IntroEnv["storage"] = null;
  try {
    storage = window.sessionStorage;
  } catch {
    storage = null;
  }
  const reducedMotion =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return { reducedMotion, storage };
}

/** "playing": the sequence is on screen. "settled": it just ended or was skipped. "off": it never ran. */
export type IntroPhase = "playing" | "settled" | "off";

/**
 * `frame` (mock builds only) freezes the sequence at that progress, 0 to 1, so tests can capture it.
 * A frozen intro ignores the session flag and the timer.
 */
export function useLandingIntro(frame?: number) {
  const frozen = frame !== undefined;
  // Frozen at 1 (or later) is the finished page, the same as after the intro ends.
  const [phase, setPhase] = useState<IntroPhase>(() => {
    if (frozen) return frame >= 1 ? "settled" : "playing";
    return shouldPlayIntro(readIntroEnv()) ? "playing" : "off";
  });
  const skip = useCallback(() => setPhase("settled"), []);

  useEffect(() => {
    if (phase !== "playing") return;
    if (!frozen) markIntroPlayed(readIntroEnv().storage);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") skip();
    };
    document.addEventListener("keydown", onKey);
    const mq =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : null;
    mq?.addEventListener?.("change", skip);
    const timer = frozen ? undefined : window.setTimeout(skip, INTRO_MS + 400);
    return () => {
      document.removeEventListener("keydown", onKey);
      mq?.removeEventListener?.("change", skip);
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [phase, frozen, skip]);

  return {
    phase,
    skip,
    frame: frozen ? Math.min(1, Math.max(0, frame)) : undefined,
  };
}
