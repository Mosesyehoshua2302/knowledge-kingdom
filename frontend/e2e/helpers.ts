import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/** Open the mock build and wait for the app shell. */
export async function openApp(page: Page, scenario = "ready") {
  await page.goto(`/?scenario=${scenario}`);
  await expect(
    page.getByRole("heading", { name: "Interview Coach", level: 1 }),
  ).toBeVisible();
}

/** Switch session through the picker in the header. */
export async function chooseSession(page: Page, jobTitle: string) {
  await page.getByRole("button", { name: /^Session/ }).click();
  // Anchored: each row also has an "Actions for ..." menu button that mentions the same name.
  await page
    .getByRole("list", { name: "Your sessions" })
    .getByRole("button", { name: new RegExp(`^${jobTitle}`) })
    .click();
}

export async function recordAnswer(page: Page) {
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect(
    page.getByRole("button", { name: "Stop recording" }),
  ).toBeVisible();
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "Stop recording" }).click();
  await expect(
    page.getByRole("button", { name: "Record again" }),
  ).toBeVisible();
}

/** WCAG 2.1 A and AA rules. Animations are off so colour checks see the final state. */
export async function expectAccessible(page: Page) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    results.violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`,
    ),
  ).toEqual([]);
}

export const SECRET = "SECRET-CRITERION";
