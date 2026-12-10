import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chooseSession, recordAnswer } from "./helpers";

// Screenshots of the session page layout, Record again and tab submit. Run with `npm run e2e:shots`.
// They go to .agents/tasks/session-layout-submit/screenshots (gitignored), or SHOTS_DIR.
const TASKS = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../.agents/tasks",
);
const OUT = resolve(
  TASKS,
  process.env.SHOTS_DIR ?? "session-layout-submit",
  "screenshots",
);

const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;

async function shot(page: Page, size: string, name: string, fullPage = false) {
  // A full-page capture from a scrolled page draws the sticky panel part-way down, so start at the top.
  if (fullPage) await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(350);
  await page.screenshot({ path: `${OUT}/${size}-${name}.png`, fullPage });
}

async function answer(page: Page) {
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
}

async function openNav(page: Page, size: string) {
  if (size === "phone")
    await page.getByRole("button", { name: "Menu" }).click();
}

for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport });
    // Several recordings per test; the default 30 seconds is tight on a busy machine.
    test.setTimeout(120_000);

    test(`session layout ${size}`, async ({ page }) => {
      await page.goto("/?scenario=ready");
      await page.locator("#card-prompt").waitFor();
      await shot(page, size, "01-ready-tab");
      await shot(page, size, "01-ready-tab-full", true);
      if (size === "phone") {
        await openNav(page, size);
        await page
          .getByRole("dialog", { name: "Session navigation" })
          .waitFor();
        await shot(page, size, "02-drawer-open");
        await page.keyboard.press("Escape");
      }
      // Answer, then answer the same card again.
      await page.evaluate(() => window.__mock!.setNextOutcome("failed"));
      await answer(page);
      await page.getByText("Not cleared").first().waitFor();
      await page.getByRole("button", { name: "Record again" }).click();
      await answer(page);
      await page.getByText("Answered 2 times").first().waitFor();
      await page.locator("article.card").scrollIntoViewIfNeeded();
      await shot(page, size, "03-after-record-again", true);
      // Hover preview on a row in the card list (desktop pointer only).
      if (size === "desktop") {
        await page
          .getByRole("region", { name: "All cards in this tab" })
          .getByRole("button")
          .first()
          .hover();
        await shot(page, size, "04-row-hover-preview");
      }
      await page.getByRole("button", { name: "Submit Technical" }).click();
      await page
        .getByRole("dialog", { name: "Submit the Technical tab?" })
        .waitFor();
      await shot(page, size, "05-submit-confirmation");
    });

    test(`grill submitted ${size}`, async ({ page }) => {
      await page.goto("/?scenario=ready");
      await page.locator("#card-prompt").waitFor();
      await chooseSession(page, "Data Engineer");
      // The mode toggle is in the drawer on a phone, so wait for the Grill tag on the card.
      await page.locator('article.card[data-mode="grill"]').waitFor();
      await answer(page);
      await page.getByText("Answer recorded.").waitFor();
      await page.waitForTimeout(400);
      await answer(page);
      await page.waitForTimeout(400);
      await page.getByRole("button", { name: "Submit Technical" }).click();
      const dialog = page.getByRole("dialog", {
        name: "Submit the Technical tab?",
      });
      await dialog.getByRole("button", { name: "Submit Technical" }).click();
      await page.getByText("Your held feedback").waitFor();
      await shot(page, size, "06-grill-submitted");
      await shot(page, size, "06-grill-submitted-full", true);
      if (size === "phone") {
        await openNav(page, size);
        await page
          .getByRole("dialog", { name: "Session navigation" })
          .waitFor();
        await shot(page, size, "07-drawer-with-submitted-tab");
      }
    });
  });
}
