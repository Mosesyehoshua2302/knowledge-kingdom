/**
 * The laptop drawn for the landing intro: HTML and CSS only, decorative, hidden from assistive tech.
 * The headline and call to action on its screen are a small copy of the real ones, which stay in the page.
 * The motion lives in intro.css and runs off one timeline.
 */
export function LaptopIntro({ onEnd }: { onEnd: () => void }) {
  return (
    <div
      className="intro-overlay"
      aria-hidden="true"
      onAnimationEnd={(e) => {
        if (e.animationName === "intro-overlay") onEnd();
      }}
    >
      <div className="intro-stage">
        <div className="intro-cam">
          <div className="intro-base">
            <div className="intro-deck">
              <span className="intro-keys" />
              <span className="intro-pad" />
            </div>
            <div className="intro-front">
              <span className="intro-notch" />
            </div>
          </div>
          <div className="intro-lid">
            <div className="intro-outer">
              <span className="intro-mark" />
            </div>
            <div className="intro-screen-face">
              <div className="intro-screen">
                <p className="intro-h">
                  Practice the interview you will actually get.
                </p>
                <div className="intro-cta">
                  <span className="intro-tag">Sign in</span>
                  <span className="intro-btn">Continue to sign in</span>
                </div>
                <span className="intro-off" />
                <span className="intro-glow" />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
