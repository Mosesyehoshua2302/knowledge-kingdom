import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Screenshots of the session picker's overflow menu, the rename form and the delete dialog.
// Run with `SHOTS_DIR=session-manage npm run e2e:shots`; the normal e2e run skips this file.
const TASKS = resolve(dirname(fileURLToPath(import.meta.url)), "../../.agents/tasks");
const OUT = resolve(TASKS, process.env.SHOTS_DIR ?? "session-manage", "screenshots");

const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;

async function shot(page: Page, size: string, name: string) {
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${OUT}/${size}-${name}.png`, fullPage: false });
}

for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(`sessions ${size}`, () => {
    test.use({ viewport });
    test.beforeEach(async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
    });

    test(`capture session menu, rename and delete ${size}`, async ({ page }) => {
      await page.goto("/?scenario=ready");
      await page.locator("h1").first().waitFor();
      // One session already has a name, so the picker shows both kinds of row.
      await page.getByRole("button", { name: /^Session/ }).click();
      await page.getByRole("button", { name: /^Actions for Data Engineer at Globex/ }).click();
      await page.getByRole("menuitem", { name: "Rename" }).click();
      await page.getByRole("textbox", { name: "Session name" }).fill("Globex final round");
      await page.keyboard.press("Enter");
      await page.getByRole("textbox").waitFor({ state: "detached" });

      await page.getByRole("button", { name: /^Actions for Senior Backend Engineer at Acme/ }).click();
      await shot(page, size, "picker-menu-open");

      await page.getByRole("menuitem", { name: "Rename" }).click();
      const input = page.getByRole("textbox", { name: "Session name" });
      await input.fill("Acme loop, round 2");
      await shot(page, size, "rename");
      await input.fill("x".repeat(84));
      await shot(page, size, "rename-too-long");
      await input.press("Escape");

      await page.getByRole("button", { name: /^Actions for Globex final round/ }).click();
      await page.getByRole("menuitem", { name: "Delete" }).click();
      await page.getByRole("dialog").waitFor();
      await shot(page, size, "delete-confirm");

      await page.evaluate(() => window.__mock!.slowDeletes(4000));
      await page.getByRole("button", { name: "Delete session" }).click();
      await page.getByRole("button", { name: "Deleting…" }).waitFor();
      await shot(page, size, "delete-pending");
    });
  });
}
