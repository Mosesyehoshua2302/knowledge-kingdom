import { setupWorker } from "msw/browser";
import { createMockServer, type MockController } from "./server";

declare global {
  interface Window {
    __mock?: MockController;
  }
}

/** Start the mock API and socket. `?scenario=empty` starts with no sessions. */
export async function startMocks() {
  const scenario = new URLSearchParams(window.location.search).get("scenario") ?? "ready";
  const { handlers, controller } = createMockServer(scenario);
  window.__mock = controller;
  await setupWorker(...handlers).start({ quiet: true, onUnhandledFrame: "bypass" });
}
