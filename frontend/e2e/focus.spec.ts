import { expect, test, type Page } from "@playwright/test";
import { expectAccessible, openApp } from "./helpers";

// Choose your focus and Change focus against the MSW mock, with axe in every state, at both widths.

const SIZES = {
  desktop: { width: 1440, height: 900 },
  phone: { width: 390, height: 844 },
} as const;

const picker = (page: Page) =>
  page.getByRole("region", { name: "Choose your focus" });

async function openChangeFocus(page: Page, name: RegExp) {
  await page.getByRole("button", { name: /^Session/ }).click();
  await page.getByRole("button", { name }).click();
  await page.getByRole("menuitem", { name: "Change focus" }).click();
  await expect(page.getByRole("dialog", { name: "Change focus" })).toBeVisible();
}

for (const [size, viewport] of Object.entries(SIZES)) {
  test.describe(size, () => {
    test.use({ viewport });

    test(`the picker works from the keyboard and starts the build (${size})`, async ({ page }) => {
      await openApp(page, "focus");
      await expect(picker(page)).toBeVisible();
      await expect(page.getByText("Building now. It needs no focus.")).toBeVisible();
      await expectAccessible(page);

      const technical = page.getByRole("group", { name: "Technical" });
      const kafka = technical.getByRole("checkbox", { name: /Event streaming with Kafka/ });
      // Critical gaps come first and carry a tag.
      await expect(technical.getByRole("checkbox").first()).toHaveAccessibleName(/Kafka/);
      await expect(technical.getByText("Critical gap").first()).toBeVisible();
      await kafka.focus();
      await page.keyboard.press("Space");
      await expect(kafka).toBeChecked();
      await expectAccessible(page);

      const count = page.getByRole("spinbutton", { name: "Technical cards" });
      await count.focus();
      await page.keyboard.press("End");
      await expect(count).toHaveValue("24");
      await page.keyboard.press("ArrowUp");
      await expect(count).toHaveValue("24");
      await expect(
        page.getByText("That is a lot of cards for 1 topic. Questions may start to repeat."),
      ).toBeVisible();
      await expectAccessible(page);
      await page.keyboard.press("Home");
      await expect(count).toHaveValue("4");
      await expect(page.getByText(/That is a lot of cards/)).toHaveCount(0);

      // The three waiting tabs say so in the nav.
      if (size === "phone") await page.getByRole("button", { name: "Menu" }).click();
      const nav = page.getByRole("tablist", { name: "Interview areas" });
      for (const tab of ["Technical", "Behavioral", "Experience"])
        await expect(nav.getByRole("tab", { name: new RegExp(`^${tab}.*choose focus`) })).toBeVisible();
      await expect(nav.getByRole("tab", { name: /^Company.*building/ })).toBeVisible();
      await expectAccessible(page);
      if (size === "phone") await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Start" }).click();
      await expect(picker(page)).toHaveCount(0);
      expect(await page.evaluate(() => window.__mock!.focusOf("s-focus"))).toMatchObject({
        technical: { topic_ids: ["t-kafka"], count: 4 },
        behavioral: { topic_ids: [], count: 10 },
      });
      await expect(page.locator("#card-prompt")).toBeVisible();
    });

    test(`Change focus says which tabs rebuild (${size})`, async ({ page }) => {
      await openApp(page);
      await page.locator("#card-prompt").waitFor();
      await openChangeFocus(page, /^Actions for Senior Backend Engineer at Acme/);
      const dialog = page.getByRole("dialog", { name: "Change focus" });
      await expect(dialog.getByText("Nothing has changed yet.")).toBeVisible();
      await expectAccessible(page);
      await dialog.getByRole("button", { name: "More Experience cards" }).click();
      await dialog.getByRole("checkbox", { name: "Handling disagreement" }).check();
      await expect(dialog.getByText(/This rebuilds Behavioral and Experience\./)).toBeVisible();
      await expectAccessible(page);
      await dialog.getByRole("button", { name: "Rebuild 2 tabs" }).click();
      await expect(dialog).toHaveCount(0);
      await expect(page.getByText("Rebuilding your Behavioral and Experience tabs. Answered cards stay.")).toBeVisible();
    });
  });
}

test("the picker waits for focus_ready while the topics are loading", async ({ page }) => {
  await openApp(page, "focus-pending");
  await expect(page.getByText("Your topics are almost ready…")).toBeVisible();
  await page.evaluate(() => window.__mock!.focusReady("s-focus"));
  await expect(page.getByRole("button", { name: "Start" })).toBeVisible();
  await page.getByRole("button", { name: "Use defaults" }).click();
  await expect(picker(page)).toHaveCount(0);
  expect(await page.evaluate(() => window.__mock!.focusOf("s-focus"))).toMatchObject({
    technical: { topic_ids: [], count: 10 },
  });
});

test("Change focus is not offered while the first build waits, and Escape closes the dialog", async ({ page }) => {
  await openApp(page, "focus");
  await expect(picker(page)).toBeVisible();
  await page.getByRole("button", { name: /^Session/ }).click();
  await page.getByRole("button", { name: /^Actions for Staff Platform Engineer at Umbrella/ }).click();
  await expect(page.getByRole("menuitem", { name: "Rename" })).toBeFocused();
  await expect(page.getByRole("menuitem", { name: "Change focus" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  await page.goto("/?scenario=ready");
  await page.locator("#card-prompt").waitFor();
  await openChangeFocus(page, /^Actions for Senior Backend Engineer at Acme/);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Change focus" })).toHaveCount(0);
});
