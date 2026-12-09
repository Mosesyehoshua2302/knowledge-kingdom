import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chooseSession, recordAnswer } from "./helpers";
// Design screenshots for review. Run with `npm run e2e:shots`; the normal e2e run skips this file.
// SHOTS_DIR picks another folder under .agents/tasks (for example provision-fix), and SHOTS_ONLY=progress
// captures only the tab-building states.
const TASKS = resolve(dirname(fileURLToPath(import.meta.url)), "../../.agents/tasks");
const OUT = resolve(TASKS, process.env.SHOTS_DIR ?? "frontend-restyle", "screenshots");
const ONLY = process.env.SHOTS_ONLY;
const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;
async function shot(page: Page, size: string, name: string, fullPage = true) {
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${OUT}/${size}-${name}.png`, fullPage });
}
async function open(page: Page, scenario: string) {
  await page.goto(`/?scenario=${scenario}`);
  await page.locator("h1").first().waitFor();
}
for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport });
    test.beforeEach(async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
    });
    test(`capture progress ${size}`, async ({ page }) => {
      test.skip(!!ONLY && ONLY !== "progress");
      await open(page, "ready");
      await page.evaluate(() => {
        window.__mock!.advance("s-mixed", "behavioral", 20, "Planning your questions");
      });
      await chooseSession(page, "Platform Engineer");
      await page.getByRole("tab", { name: /Behavioral/ }).click();
      const bar = page.getByRole("progressbar", { name: "Building the Behavioral tab" });
      await bar.waitFor();
      await shot(page, size, "progress-20");
      await page.evaluate(() => {
        window.__mock!.advance("s-mixed", "behavioral", 60, "Writing your questions");
      });
      await page.waitForFunction(
        () => document.querySelector('[role="progressbar"]')?.getAttribute("aria-valuenow") === "60",
      );
      await shot(page, size, "progress-60");
      await page.evaluate(() => window.__mock!.stall("s-mixed", "company"));
      await chooseSession(page, "Senior Backend Engineer");
      await chooseSession(page, "Platform Engineer");
      await page.getByRole("tab", { name: /Company/ }).click();
      await page.getByText("Taking longer than usual", { exact: true }).waitFor();
      await shot(page, size, "progress-stalled");
    });

    test(`capture ${size}`, async ({ page }) => {
      test.skip(!!ONLY);
      test.setTimeout(120_000);
      await open(page, "signed-out");
      await shot(page, size, "01-signin");
      await open(page, "empty");
      await page.getByLabel("Resume file").waitFor();
      await shot(page, size, "02-onboarding");
      await open(page, "ready");
      await page.locator("#card-prompt").waitFor();
      await shot(page, size, "03-card-learning");
      await page.getByRole("button", { name: "Show a hint" }).click();
      await page.getByRole("button", { name: "Start recording" }).click();
      await page.getByRole("button", { name: "Stop recording" }).waitFor();
      await page.waitForTimeout(1200);
      await shot(page, size, "04-recording");
      await page.getByRole("button", { name: "Stop recording" }).click();
      await page.getByRole("button", { name: "Record again" }).waitFor();
      await shot(page, size, "05-recorded-hint");
      await page.evaluate(() => window.__mock!.setNextOutcome("failed"));
      await page.getByRole("button", { name: "Submit answer" }).click();
      await page.getByRole("button", { name: "Next card" }).waitFor();
      await shot(page, size, "06-feedback");
      await page.getByRole("button", { name: /^Session/ }).click();
      await shot(page, size, "07-session-picker", false);
      await page.keyboard.press("Escape");
      await page.getByRole("tab", { name: "Results" }).click();
      await page.getByRole("button", { name: "Get my readiness score" }).click();
      await page.locator(".dial-number").waitFor();
      await shot(page, size, "08-results");
      await open(page, "ready");
      await chooseSession(page, "Data Engineer");
      await page.locator("#card-prompt").waitFor();
      await shot(page, size, "09-card-grill");
      await recordAnswer(page);
      await page.getByRole("button", { name: "Submit answer" }).click();
      await page.getByText("Answer recorded.", { exact: false }).waitFor();
      await shot(page, size, "10-grill-recorded");
      await page.getByRole("tab", { name: "Results" }).click();
      await page.getByRole("button", { name: "Get my readiness score" }).click();
      await page.getByRole("region", { name: "Deferred feedback" }).waitFor();
      await shot(page, size, "11-results-grill");
      await open(page, "ready");
      await page.locator("#card-prompt").waitFor();
      await page.evaluate(() => window.__mock!.resumeIndexed(true));
      await page.getByRole("dialog").waitFor();
      await shot(page, size, "12-refresh-dialog", false);
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Settings" }).click();
      await page.getByRole("button", { name: "Delete my data" }).click();
      await shot(page, size, "13-settings");
    });
  });
}
