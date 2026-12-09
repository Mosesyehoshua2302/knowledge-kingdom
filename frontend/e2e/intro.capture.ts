import { test } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Frames of the landing intro for review. Run with `SHOTS_DIR=landing-intro npm run e2e:shots`, or
// `npx playwright test -c playwright.screenshots.config.ts intro`. Writes to ../.agents/tasks/landing-intro/screenshots/.
const OUT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../.agents/tasks/landing-intro/screenshots",
);
const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;
const FRAMES = [
  ["1-closed", 0.05],
  ["2-half-open", 0.3],
  ["3-open-prompt", 0.6],
  ["4-push-in", 0.8],
  ["5-final", 1],
] as const;

for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(`intro frames ${size}`, () => {
    test.use({ viewport });
    for (const [name, p] of FRAMES) {
      test(`${size} ${name}`, async ({ page }) => {
        await page.goto(`/?scenario=signed-out&introFrame=${p}`);
        await page.locator("h1").first().waitFor();
        await page.waitForTimeout(300);
        await page.screenshot({ path: `${OUT}/${size}-${name}.png` });
      });
    }
  });
}
