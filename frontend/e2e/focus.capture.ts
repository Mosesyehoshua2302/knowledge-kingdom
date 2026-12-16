import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Screenshots of the focus picker and Change focus. Run with `npm run e2e:shots`.
// They go to .agents/tasks/focus-10/screenshots (gitignored), or SHOTS_DIR.
const TASKS = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../.agents/tasks",
);
const OUT = resolve(
  TASKS,
  process.env.FOCUS_SHOTS_DIR ?? "focus-10",
  "screenshots",
);

const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;

async function shot(page: Page, size: string, name: string, fullPage = true) {
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${OUT}/${size}-${name}.png`, fullPage });
}

for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport });
    test.setTimeout(90_000);

    test(`focus picker ${size}`, async ({ page }) => {
      await page.goto("/?scenario=focus");
      await page.getByRole("button", { name: "Start" }).waitFor();
      await shot(page, size, "default");

      await page
        .getByRole("checkbox", { name: /Event streaming with Kafka/ })
        .check();
      await page
        .getByRole("checkbox", { name: "Handling disagreement" })
        .check();
      await page.getByRole("checkbox", { name: /Billing migration/i }).check();
      await shot(page, size, "topics-checked");

      const count = page.getByRole("spinbutton", { name: "Technical cards" });
      await count.focus();
      await page.keyboard.press("End");
      await shot(page, size, "high-count-warning");

      if (size === "phone") {
        await page.getByRole("button", { name: "Menu" }).click();
        await page
          .getByRole("dialog", { name: "Session navigation" })
          .waitFor();
      }
      // The drawer is fixed to the viewport, so a full-page capture would cut it off.
      if (size === "phone") await page.evaluate(() => window.scrollTo(0, 0));
      await shot(page, size, "awaiting-nav", size !== "phone");
    });

    test(`change focus ${size}`, async ({ page }) => {
      await page.goto("/?scenario=ready");
      await page.locator("#card-prompt").waitFor();
      await page.getByRole("button", { name: /^Session/ }).click();
      await page
        .getByRole("button", {
          name: /^Actions for Senior Backend Engineer at Acme/,
        })
        .click();
      await page.getByRole("menuitem", { name: "Change focus" }).click();
      const dialog = page.getByRole("dialog", { name: "Change focus" });
      await dialog.waitFor();
      await dialog
        .getByRole("checkbox", { name: "Kubernetes operations" })
        .check();
      await dialog
        .getByRole("button", { name: "More Experience cards" })
        .click();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${OUT}/${size}-change-focus.png` });
    });
  });
}
