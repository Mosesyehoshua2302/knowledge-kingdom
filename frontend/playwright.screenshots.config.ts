import { defineConfig, devices } from "@playwright/test";
// PW_PORT runs the mock server on another port when 5173 is taken by something else.
const PORT = Number(process.env.PW_PORT ?? 5173);
// Not part of the normal run. `npm run e2e:shots` writes design screenshots to
// ../.agents/tasks/frontend-restyle/screenshots/ (a gitignored folder).
export default defineConfig({
  testDir: "./e2e",
  testMatch: /(screenshots|intro|sessions|layout|focus|tablayout|cardswap)\.capture\.ts/,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    permissions: ["microphone"],
    launchOptions: {
      args: [
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
      ],
    },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run dev:mock -- --port ${PORT}`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
