import { defineConfig, devices } from "@playwright/test";
// Not part of the normal run. `npm run e2e:shots` writes design screenshots to
// ../.agents/tasks/frontend-restyle/screenshots/ (a gitignored folder).
export default defineConfig({
  testDir: "./e2e",
  testMatch: /screenshots\.capture\.ts/,
  reporter: "list",
  use: {
    baseURL: "http://localhost:5173",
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
    command: "npm run dev:mock",
    url: "http://localhost:5173",
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
