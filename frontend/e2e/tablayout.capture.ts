import { test } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { openApp } from "./helpers";

// Screenshots of the tab view with its focus strip at four widths, and one with no topics picked.
// Run with `npm run e2e:shots`. They go to .agents/tasks/tab-layout/screenshots (gitignored).
const OUT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../.agents/tasks/tab-layout/screenshots",
);

const SIZES = [
  ["1600", { width: 1600, height: 1000 }],
  ["1280", { width: 1280, height: 900 }],
  ["1024", { width: 1024, height: 800 }],
  ["390", { width: 390, height: 844 }],
] as const;

for (const [name, viewport] of SIZES) {
  test(`technical tab with a focus at ${name}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await openApp(page, "focus");
    // Pick two topics and start, so the saved focus has topics.
    await page.getByRole("checkbox", { name: /Kafka/ }).check();
    await page.getByRole("button", { name: "Start" }).click();
    await page.getByRole("group", { name: /Focus for Technical/ }).waitFor();
    await page.locator("#card-prompt").waitFor();
    await dismissToasts(page);
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${OUT}/focus-${name}.png` });
    await page.screenshot({ path: `${OUT}/focus-${name}-full.png`, fullPage: true });
  });
}

test("technical tab with no topics picked", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openApp(page, "focus");
  await page.getByRole("button", { name: "Use defaults" }).click();
  await page.getByText("Whole job description").waitFor();
  await page.locator("#card-prompt").waitFor();
  await dismissToasts(page);
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${OUT}/no-topics-1440.png` });
});

// The "tab is ready" toasts sit over the top right of the page, so clear them for a clean shot.
async function dismissToasts(page: import("@playwright/test").Page) {
  await page.waitForTimeout(300);
  const buttons = page.getByRole("button", { name: "Dismiss" });
  while ((await buttons.count()) > 0) await buttons.first().click();
}
