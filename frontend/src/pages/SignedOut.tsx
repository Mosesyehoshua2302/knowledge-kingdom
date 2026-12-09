import { useEffect, useRef, type CSSProperties } from "react";
import type { AuthClient } from "../auth/auth";
import { DotArt } from "../components/DotArt";
import { LaptopIntro } from "../intro/LaptopIntro";
import { useLandingIntro } from "../intro/landingIntro";

/** The signed-out landing page: headline, dot-matrix art and the sign-in card, behind a short laptop intro. */
export function SignedOut({
  auth,
  error,
  introFrame,
}: {
  auth: AuthClient;
  error?: string;
  introFrame?: number;
}) {
  const { phase, skip, frame } = useLandingIntro(introFrame);
  const skipRef = useRef<HTMLButtonElement>(null);
  const signInRef = useRef<HTMLButtonElement>(null);
  const hadFocus = useRef(false);

  // If Skip had focus when the intro ended, hand focus to the sign-in button instead of dropping it.
  useEffect(() => {
    if (phase !== "playing") {
      if (hadFocus.current) signInRef.current?.focus();
      hadFocus.current = false;
    }
  }, [phase]);

  const style =
    frame === undefined ? undefined : ({ "--intro-p": frame } as CSSProperties);

  return (
    <div
      className="signin-screen"
      data-intro={phase === "off" ? undefined : phase}
      data-frozen={frame === undefined ? undefined : ""}
      style={style}
      onFocusCapture={(e) => {
        // Tabbing into the real page ends the intro, so focus never sits on something still faded out.
        if (phase === "playing" && (e.target as Element) !== skipRef.current)
          skip();
      }}
    >
      {phase === "playing" ? (
        <>
          <button
            ref={skipRef}
            type="button"
            className="btn btn-dark intro-skip"
            onFocus={() => (hadFocus.current = true)}
            onBlur={(e) => {
              // A blur with no new target is the button being removed as the intro ends: keep the flag.
              if (e.relatedTarget) hadFocus.current = false;
            }}
            onClick={skip}
          >
            Skip intro
          </button>
          <LaptopIntro onEnd={skip} />
        </>
      ) : null}
      <header className="app-header">
        <div className="hdr-cell hdr-brand">
          <span className="brand">Interview Coach</span>
        </div>
        <div className="hdr-cell hdr-nav" aria-hidden="true" />
        <div className="hdr-cell hdr-account">
          <span className="mono-note">Voice practice for job interviews</span>
        </div>
      </header>
      <main className="hero">
        <DotArt side="left" />
        <DotArt side="right" />
        <h1 className="display">
          Practice the interview you will actually get.
        </h1>
        <div className="signin">
          <p className="signin-sub">
            Bring your resume and a job description. You get questions about the
            role and about your own experience, and you answer out loud.
          </p>
          {error ? (
            <p className="error-text" role="alert">
              {error}
            </p>
          ) : null}
          <ul className="rows">
            <li>
              <button
                ref={signInRef}
                type="button"
                className="row"
                onClick={() => auth.signIn()}
              >
                <span className="row-icon" aria-hidden="true">
                  →
                </span>
                <span className="row-text">
                  <span className="row-primary">Continue to sign in</span>
                  <span className="row-secondary">
                    Google, Yahoo or your company account
                  </span>
                </span>
              </button>
            </li>
          </ul>
        </div>
      </main>
    </div>
  );
}
