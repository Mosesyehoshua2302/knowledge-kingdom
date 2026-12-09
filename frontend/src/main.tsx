import "@fontsource-variable/inter-tight";
import "@fontsource-variable/jetbrains-mono";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createAuth, createStubAuth, type AuthClient } from "./auth/auth";
import { MOCK_CONFIG, loadConfig, type AppConfig } from "./config";
import "./styles.css";

async function boot() {
  const root = createRoot(document.getElementById("root") as HTMLElement);
  try {
    let config: AppConfig;
    let auth: AuthClient;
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
    } else {
      config = await loadConfig();
      auth = createAuth(config);
    }
    root.render(
      <StrictMode>
        <App config={config} auth={auth} />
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
