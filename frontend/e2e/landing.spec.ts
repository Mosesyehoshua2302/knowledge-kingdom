import { expect, test, type Page } from "@playwright/test";
import { expectAccessible } from "./helpers";

// The signed-out landing page and its laptop intro. Motion is allowed here unless a test says otherwise.
const HEADLINE = "Practice the interview you will actually get.";

async function openLanding(page: Page, query = "") {
  await page.goto(`/?scenario=signed-out${query}`);
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeAttached();
}

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
});

test("landing: the final state has no axe violations", async ({ page }) => {
  await openLanding(page, "&introFrame=1");
  await expect(page.getByRole("button", { name: "Skip intro" })).toHaveCount(0);
  await expectAccessible(page);
});

test("landing: Skip intro is first in the tab order and ends the intro", async ({ page }) => {
  await openLanding(page);
  const skip = page.getByRole("button", { name: "Skip intro" });
  await expect(skip).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(skip).toHaveCount(0);
  await expect(page.locator(".intro-overlay")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Continue to sign in/ })).toBeFocused();
});

test("landing: Escape ends the intro, and it does not play again in the same session", async ({ page }) => {
  await openLanding(page);
  await expect(page.getByRole("button", { name: "Skip intro" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Skip intro" })).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeVisible();
  await expect(page.getByRole("button", { name: "Skip intro" })).toHaveCount(0);
});

test("landing: with reduced motion there is no intro and the page shows at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openLanding(page);
  await expect(page.locator(".intro-overlay")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Skip intro" })).toHaveCount(0);
  const heading = page.getByRole("heading", { level: 1, name: HEADLINE });
  await expect(heading).toBeVisible();
  expect(await heading.evaluate((el) => getComputedStyle(el).opacity)).toBe("1");
});

test("landing: sign in works while the intro is running", async ({ page }) => {
  await openLanding(page, "&introFrame=0.3");
  await page.evaluate(() => {
    (window as unknown as { __signInClicks: number }).__signInClicks = 0;
    document
      .querySelector(".signin .row")
      ?.addEventListener("click", () => (window as unknown as { __signInClicks: number }).__signInClicks++);
  });
  // The overlay ignores the pointer, so a click at the button's position reaches the real button.
  await page.getByRole("button", { name: /Continue to sign in/ }).click({ force: true });
  expect(await page.evaluate(() => (window as unknown as { __signInClicks: number }).__signInClicks)).toBe(1);
  const hit = await page.evaluate(() => {
    const b = document.querySelector(".signin .row")!.getBoundingClientRect();
    const el = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
    return !!el?.closest(".signin .row");
  });
  expect(hit).toBe(true);
});

test("landing: no horizontal overflow at 390px, during the intro or after it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const frame of ["0.05", "0.6", "0.8", "1"]) {
    await openLanding(page, `&introFrame=${frame}`);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `frame ${frame}`).toBeLessThanOrEqual(0);
  }
});
