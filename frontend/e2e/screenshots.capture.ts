import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chooseSession, recordAnswer } from "./helpers";
// Design screenshots for review. Run with `npm run e2e:shots`; the normal e2e run skips this file.
const OUT = resolve(dirname(fileURLToPath(import.meta.url)), "../../.agents/tasks/frontend-restyle/screenshots");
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
    test(`capture ${size}`, async ({ page }) => {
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
