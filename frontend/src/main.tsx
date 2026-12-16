import "@fontsource-variable/inter-tight";
import "@fontsource-variable/jetbrains-mono";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createAuth, createStubAuth, type AuthClient } from "./auth/auth";
import { setSwapFrame } from "./components/SwapStage";
import { MOCK_CONFIG, loadConfig, type AppConfig } from "./config";
import "./styles.css";
import "./intro/intro.css";

async function boot() {
  const root = createRoot(document.getElementById("root") as HTMLElement);
  try {
    let config: AppConfig;
    let auth: AuthClient;
    let introFrame: number | undefined;
    if (import.meta.env.MODE === "mock") {
      // Mock build: fixture API, fake socket, no sign-in redirect. Left out of real builds.
      const { startMocks } = await import("./mocks/browser");
      await startMocks();
      config = MOCK_CONFIG;
      auth = createStubAuth();
      // `?scenario=signed-out` shows the sign-in screen (used for design screenshots).
      if (new URLSearchParams(window.location.search).get("scenario") === "signed-out") {
        auth = { ...auth, init: async () => null };
      }
      // `?introFrame=0.35` freezes the landing intro at that progress, for deterministic screenshots. Mock builds only.
      const frame = new URLSearchParams(window.location.search).get("introFrame");
      if (frame !== null && frame.trim() !== "" && Number.isFinite(Number(frame))) {
        introFrame = Number(frame);
      }
      // `?swapFrame=0.5` freezes the card swap at that progress, for the same reason. Mock builds only.
      const swap = new URLSearchParams(window.location.search).get("swapFrame");
      if (swap !== null && swap.trim() !== "" && Number.isFinite(Number(swap))) {
        setSwapFrame(Math.min(1, Math.max(0, Number(swap))));
      }
    } else {
      config = await loadConfig();
      auth = createAuth(config);
    }
    root.render(
      <StrictMode>
        <App config={config} auth={auth} introFrame={introFrame} />
      </StrictMode>,
    );
  } catch (e) {
    root.render(
      <main className="center-screen">
        <p role="alert" className="error-text">
          {e instanceof Error ? e.message : "The app could not start."}
        </p>
      </main>,
    );
  }
}

void boot();
