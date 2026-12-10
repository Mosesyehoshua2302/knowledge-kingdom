import { expect, test, type Page } from "@playwright/test";
import {
  SECRET,
  chooseSession,
  expectAccessible,
  openApp,
  recordAnswer,
} from "./helpers";

async function answerCurrent(page: Page) {
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
}

async function submitTab(page: Page, label: string) {
  await page.getByRole("button", { name: `Submit ${label}` }).click();
  const dialog = page.getByRole("dialog", { name: `Submit the ${label} tab?` });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: `Submit ${label}` }).click();
  await expect(
    page.getByText(/answered · \d+ skipped · Submitted/),
  ).toBeVisible();
}

test("the left panel lists the tabs with status markers and the open card is raised", async ({
  page,
}) => {
  await openApp(page);
  const nav = page.getByRole("complementary", { name: "Session navigation" });
  const list = nav.getByRole("tablist", { name: "Interview areas" });
  await expect(list).toHaveAttribute("aria-orientation", "vertical");
  await expect(
    list.getByRole("tab", { name: /Technical.*ready/ }),
  ).toHaveAttribute("aria-selected", "true");
  await expect(nav.getByRole("button", { name: "Sign out" })).toBeVisible();
  const card = page.locator("article.card");
  await expect(card).toHaveCSS("background-color", "rgb(255, 255, 255)");
  expect(await card.evaluate((el) => getComputedStyle(el).boxShadow)).not.toBe(
    "none",
  );
  await page.getByRole("tab", { name: /Technical/ }).focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("tab", { name: /Behavioral/ })).toBeFocused();
  await expectAccessible(page);
});

test("Learning mode: record again on a cleared card, then submit the tab", async ({
  page,
}) => {
  await openApp(page);
  const feedback = page.getByRole("region", { name: "Feedback" });
  await page.evaluate(() => window.__mock!.setNextOutcome("failed"));
  await answerCurrent(page);
  await expect(feedback).toContainText("Not cleared");
  await expect(
    page.getByRole("button", { name: "Submit Technical" }),
  ).toBeEnabled();
  // Answer the same card again. The newest result replaces the old one.
  await page.getByRole("button", { name: "Record again" }).click();
  await answerCurrent(page);
  await expect(feedback).toContainText("Cleared. Score 85");
  const list = page.getByRole("region", { name: "All cards in this tab" });
  await expect(list).toContainText("Answered 2 times");
  await expect(
    page.getByRole("tab", { name: /Technical.*in progress, 1 of 3 answered/ }),
  ).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Submit Technical" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Submit the Technical tab?",
  });
  await expect(dialog).toContainText("You answered 1 card and skipped 2 cards");
  await expect(dialog).toContainText("cannot reopen this tab");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Submit Technical" }).click();
  await expect(
    page.getByText("1 answered · 2 skipped · Submitted"),
  ).toBeVisible();
  await expect(
    page.getByRole("tab", { name: /Technical.*submitted/ }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Record again" })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("button", { name: "Start recording" }),
  ).toHaveCount(0);
  await expect(page.getByRole("button", { name: /hint/i })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Submit Technical" }),
  ).toHaveCount(0);
  await expectAccessible(page);
});

test("Grill mode: held feedback shows only for the submitted tab", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Data Engineer");
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();
  await answerCurrent(page);
  await expect(
    page.getByText("Answer recorded. Here is your next card."),
  ).toBeVisible();
  await page.waitForTimeout(400); // the neutral `received` event
  await expect(page.getByText(/Score \d+/)).toHaveCount(0);
  await submitTab(page, "Technical");
  await expect(
    page.getByRole("heading", { name: "Your held feedback" }),
  ).toBeVisible();
  // The card on screen shows its revealed feedback too, not "did not answer".
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText(
    "Score 85 out of 100",
  );
  // Held feedback is revealed, the answer key is not.
  await expect(page.getByText(SECRET)).toHaveCount(0);
  await expect(
    page.getByText("Clear and well structured.", { exact: false }).first(),
  ).toBeVisible();
  await expectAccessible(page);
  // Another tab stays private.
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await answerCurrent(page);
  await page.waitForTimeout(400);
  await expect(
    page.getByText("Clear and well structured.", { exact: false }),
  ).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText(
    "held until you submit this tab",
  );
});

test("after all four tabs are submitted the readiness report is offered", async ({
  page,
}) => {
  await openApp(page);
  for (const [tab, label] of [
    ["technical", "Technical"],
    ["behavioral", "Behavioral"],
    ["experience", "Experience"],
    ["company", "Company"],
  ] as const) {
    if (tab !== "technical")
      await page.getByRole("tab", { name: new RegExp(label) }).click();
    await answerCurrent(page);
    await expect(page.getByRole("region", { name: "Feedback" })).toContainText(
      "Score",
    );
    await submitTab(page, label);
  }
  await page.getByRole("button", { name: "Get your readiness report" }).click();
  await expect(page.getByRole("tab", { name: "Results" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the panel is a drawer behind a menu button, with no sideways scroll", async ({
    page,
  }) => {
    await page.goto("/?scenario=ready");
    await expect(
      page.getByRole("heading", { name: "Interview Coach", level: 1 }),
    ).toBeVisible();
    const menu = page.getByRole("button", { name: "Menu" });
    await expect(page.locator("#card-prompt")).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await expectAccessible(page);
    await menu.click();
    const drawer = page.getByRole("dialog", { name: "Session navigation" });
    await expect(drawer).toBeVisible();
    for (let i = 0; i < 14; i++) await page.keyboard.press("Tab");
    expect(
      await drawer.evaluate((el) => el.contains(document.activeElement)),
    ).toBe(true);
    await expectAccessible(page);
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(menu).toBeFocused();
    await menu.click();
    await page.getByRole("tab", { name: /Company/ }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: "Company", level: 2 }),
    ).toBeVisible();
  });
});
