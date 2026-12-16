import { expect, test } from "@playwright/test";
import { expectAccessible, openApp } from "./helpers";

// The tab view splits into card and question list from 64rem (1024px at default font size).

async function boxes(page: import("@playwright/test").Page) {
  const card = await page.locator("article.card").boundingBox();
  const list = await page
    .getByRole("region", { name: "Questions in this tab" })
    .boundingBox();
  expect(card).not.toBeNull();
  expect(list).not.toBeNull();
  return { card: card!, list: list! };
}

for (const [width, wide] of [
  [1600, true],
  [1280, true],
  [1024, true],
  [1023, false],
  [768, false],
  [390, false],
] as const) {
  test(`question list is ${wide ? "beside" : "below"} the card at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await openApp(page, "ready");
    await page.locator("#card-prompt").waitFor();
    const { card, list } = await boxes(page);
    if (wide) {
      expect(list.x).toBeGreaterThanOrEqual(card.x + card.width);
      expect(Math.abs(list.y - card.y)).toBeLessThan(80);
      // No wide gutter: the list starts one gap after the card.
      expect(list.x - (card.x + card.width)).toBeLessThanOrEqual(40);
      // The card keeps a readable width; the list never drops under 20rem.
      expect(card.width).toBeGreaterThanOrEqual(380);
      expect(list.width).toBeGreaterThanOrEqual(319);
    } else {
      expect(list.y).toBeGreaterThanOrEqual(card.y + card.height);
    }
    // Nothing scrolls sideways.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

test("the focus strip shows picked topics, Edit focus opens Change focus, and the page passes axe", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openApp(page, "focus");
  await page.getByRole("checkbox", { name: /Kafka/ }).check();
  await page.getByRole("button", { name: "Start" }).click();
  const strip = page.getByRole("group", { name: "Focus for Technical" });
  await expect(strip).toContainText("Kafka");
  await expectAccessible(page);
  await strip.getByRole("button", { name: "Edit focus" }).click();
  await expect(page.getByRole("dialog", { name: "Change focus" })).toBeVisible();
});

test("a session with no topics picked says Whole job description", async ({
  page,
}) => {
  await openApp(page, "focus");
  await page.getByRole("button", { name: "Use defaults" }).click();
  await expect(
    page.getByRole("group", { name: "Focus for Technical" }),
  ).toContainText("Whole job description");
  await expectAccessible(page);
});

test("a ready session reads its focus from the API on open", async ({ page }) => {
  await openApp(page, "ready");
  await page.locator("#card-prompt").waitFor();
  await expect(
    page.getByRole("group", { name: "Focus for Technical" }),
  ).toBeVisible();
});
