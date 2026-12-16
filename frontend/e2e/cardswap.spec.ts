import { expect, test, type Page } from "@playwright/test";
import { expectAccessible, openApp } from "./helpers";
// The question list beside the card, and the swap when another card is picked from it.
const list = (page: Page) =>
  page.getByRole("region", { name: "Questions in this tab" });
const rowButton = (page: Page, n: number) =>
  list(page).getByRole("listitem").nth(n).getByRole("button");
const ghosts = (page: Page) => page.locator(".card-ghost");
const realCards = (page: Page) => page.locator("article.card[data-card-id]");
async function open(page: Page, width = 1280, height = 900) {
  await page.setViewportSize({ width, height });
  await openApp(page, "ready");
  await page.locator("#card-prompt").waitFor();
}
/** The prompt of the card that row `n` stands for. */
async function rowPrompt(page: Page, n: number) {
  return (await list(page)
    .getByRole("listitem")
    .nth(n)
    .locator(".row-primary")
    .textContent())!;
}
test("the list counts answered questions and the card says N of M answered", async ({
  page,
}) => {
  await open(page);
  await expect(list(page)).toContainText("0 of 3 answered");
  await expect(page.locator(".progress-text")).toHaveText("0 of 3 answered");
  await expect(page.getByRole("progressbar")).toHaveAttribute(
    "aria-valuetext",
    "0 of 3 answered",
  );
});
test("the list's frame lines up with the card's frame", async ({ page }) => {
  for (const motion of ["no-preference", "reduce"] as const) {
    await page.emulateMedia({ reducedMotion: motion });
    for (const width of [1024, 1280, 1600]) {
      await open(page, width);
      // Let the card's lift-in finish.
      await page.waitForTimeout(500);
      const card = (await page.locator("article.card").boundingBox())!;
      const rows = (await list(page).locator(".card-list-rows").boundingBox())!;
      expect(Math.abs(rows.y - card.y)).toBeLessThanOrEqual(1.5);
    }
  }
});
test("the list scrolls on its own and stays in view while the page scrolls", async ({
  page,
}) => {
  await open(page, 1280, 520);
  const rows = list(page).locator(".card-list-rows");
  const sizes = await rows.evaluate((el) => ({
    scroll: el.scrollHeight,
    client: el.clientHeight,
  }));
  expect(sizes.scroll).toBeGreaterThan(sizes.client);
  // Wheel over the list: the list scrolls, the page does not.
  const box = (await rows.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 40);
  await page.mouse.wheel(0, 120);
  await expect
    .poll(() => rows.evaluate((el) => el.scrollTop))
    .toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  // Scroll the page: the list sticks near the top of the view and keeps its count visible.
  await page.evaluate(() => window.scrollTo(0, 400));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  const head = (await list(page).locator(".card-list-head").boundingBox())!;
  expect(head.y).toBeGreaterThanOrEqual(0);
  expect(head.y).toBeLessThan(60);
  const after = (await rows.boundingBox())!;
  expect(after.y + after.height).toBeLessThanOrEqual(520);
});
test("clicking a row swaps the card, marks the row current at once and moves focus", async ({
  page,
}) => {
  await open(page);
  const target = await rowPrompt(page, 1);
  await rowButton(page, 1).click();
  const item = list(page).getByRole("listitem").nth(1);
  await expect(item.locator('[aria-current="true"]')).toHaveCount(1);
  await expect(page.locator("#card-prompt")).toHaveText(target);
  await expect(page.locator("#card-prompt")).toBeFocused();
  // While it runs there is one outgoing copy at most, hidden from assistive tech.
  expect(await ghosts(page).count()).toBeLessThanOrEqual(1);
  await expect(ghosts(page)).toHaveCount(0, { timeout: 2000 });
  await expect(realCards(page)).toHaveCount(1);
  // will-change is cleared once the swap ends.
  expect(
    await realCards(page).evaluate((el) => (el as HTMLElement).style.willChange),
  ).toBe("");
});
test("the swap animates with transform and opacity", async ({ page }) => {
  await open(page);
  await rowButton(page, 1).click();
  const props = await realCards(page).evaluate((el) =>
    el
      .getAnimations()
      .filter((a) => !(a instanceof CSSAnimation))
      .flatMap((a) =>
        (a.effect as KeyframeEffect)
          .getKeyframes()
          .flatMap((k) =>
            Object.keys(k).filter(
              (p) => !["offset", "easing", "composite", "computedOffset"].includes(p),
            ),
          ),
      ),
  );
  expect(props.length).toBeGreaterThan(0);
  expect(new Set(props)).toEqual(new Set(["transform", "opacity"]));
  await expect(ghosts(page)).toHaveCount(1);
});
for (const key of ["Enter", " "]) {
  test(`${key === " " ? "Space" : key} on a row swaps the card and focuses its question`, async ({
    page,
  }) => {
    await open(page);
    const target = await rowPrompt(page, 2);
    await rowButton(page, 2).focus();
    await page.keyboard.press(key);
    await expect(page.locator("#card-prompt")).toHaveText(target);
    await expect(page.locator("#card-prompt")).toBeFocused();
    await expect(ghosts(page)).toHaveCount(0, { timeout: 2000 });
    await expect(
      list(page).getByRole("listitem").nth(2).locator('[aria-current="true"]'),
    ).toHaveCount(1);
  });
}
test("with reduced motion the swap is an instant switch", async ({ page }) => {
  await open(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const target = await rowPrompt(page, 1);
  await rowButton(page, 1).click();
  await expect(page.locator("#card-prompt")).toHaveText(target);
  await expect(page.locator("#card-prompt")).toBeFocused();
  expect(await ghosts(page).count()).toBe(0);
  expect(
    await realCards(page).evaluate((el) => el.getAnimations().length),
  ).toBe(0);
});
test("rapid picks never stack swaps or show two cards", async ({ page }) => {
  await open(page);
  // Three picks in one go, faster than a swap: each one cancels the one before.
  const counts = await page.evaluate(() => {
    const seen: number[] = [];
    for (let i = 0; i < 6; i++) {
      const button = document.querySelector<HTMLButtonElement>(
        ".card-list-rows button",
      );
      button?.click();
      seen.push(document.querySelectorAll(".card-ghost").length);
      seen.push(document.querySelectorAll("article.card[data-card-id]").length);
    }
    return seen;
  });
  for (let i = 0; i < counts.length; i += 2) {
    expect(counts[i]).toBeLessThanOrEqual(1);
    expect(counts[i + 1]).toBe(1);
  }
  await expect(ghosts(page)).toHaveCount(0, { timeout: 2000 });
  await expect(realCards(page)).toHaveCount(1);
  await expect(page.locator("#card-prompt")).toBeFocused();
});
test("a recording in progress or not yet sent blocks opening another card", async ({
  page,
}) => {
  await open(page);
  const prompt = page.locator("#card-prompt");
  const before = await prompt.textContent();
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect(page.getByRole("button", { name: "Stop recording" })).toBeVisible();
  await rowButton(page, 1).click();
  await expect(list(page).getByRole("alert")).toContainText(
    "You are recording an answer",
  );
  await expect(prompt).toHaveText(before!);
  await expect(page.getByRole("button", { name: "Stop recording" })).toBeVisible();
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "Stop recording" }).click();
  await rowButton(page, 1).click();
  await expect(list(page).getByRole("alert")).toContainText(
    "Your recording has not been sent",
  );
  await expect(prompt).toHaveText(before!);
  await expect(page.getByRole("button", { name: "Submit answer" })).toBeVisible();
  // Discarding is the way out; then the pick works and the message goes.
  await page.getByRole("button", { name: "Discard recording" }).click();
  await expect(list(page).getByRole("alert")).toHaveCount(0);
  await rowButton(page, 1).click();
  await expect(prompt).not.toHaveText(before!);
});
test("the two-column tab view passes axe at 1024px", async ({ page }) => {
  await open(page, 1024, 800);
  await expectAccessible(page);
});
