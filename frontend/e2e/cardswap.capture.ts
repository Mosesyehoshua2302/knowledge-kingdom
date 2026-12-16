import { test, type Page } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { openApp } from "./helpers";
// The tab view with its question list at four widths, and three frames of a card swap at 1280px.
// Run with `npm run e2e:shots`. They go to .agents/tasks/card-list-swap/screenshots (gitignored).
const OUT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../.agents/tasks/card-list-swap/screenshots",
);
const SIZES = [
  ["1024", { width: 1024, height: 800 }],
  ["1280", { width: 1280, height: 900 }],
  ["1600", { width: 1600, height: 1000 }],
  ["390", { width: 390, height: 844 }],
] as const;
for (const [name, viewport] of SIZES) {
  test(`tab view with the question list at ${name}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await openApp(page, "ready");
    await page.locator("#card-prompt").waitFor();
    await settle(page);
    await page.screenshot({ path: `${OUT}/list-${name}.png` });
    await page.screenshot({ path: `${OUT}/list-${name}-full.png`, fullPage: true });
  });
}
// `swapFrame` freezes the swap (mock builds only), so each shot is one exact moment of it.
for (const [name, frame] of [
  ["start", 0],
  ["middle", 0.5],
  ["end", 1],
] as const) {
  test(`card swap at 1280, ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(`/?scenario=ready&swapFrame=${frame}`);
    await page.locator("#card-prompt").waitFor();
    await settle(page);
    // Pick the third question, so the card travels from lower in the list.
    await page
      .getByRole("region", { name: "Questions in this tab" })
      .getByRole("listitem")
      .nth(2)
      .getByRole("button")
      .click();
    // The card's own parts rise in with a stagger; let that finish so only the swap is frozen.
    await page.waitForTimeout(1200);
    await page.screenshot({ path: `${OUT}/swap-1280-${name}.png` });
  });
}
async function settle(page: Page) {
  await page.waitForTimeout(300);
  const buttons = page.getByRole("button", { name: "Dismiss" });
  while ((await buttons.count()) > 0) await buttons.first().click();
  await page.mouse.move(0, 0);
  await page.waitForTimeout(600);
}
