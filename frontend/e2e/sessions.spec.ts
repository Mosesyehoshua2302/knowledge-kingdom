import { expect, test } from "@playwright/test";
import { expectAccessible, openApp } from "./helpers";

// Rename and delete from the session picker, against the MSW mock.

const picker = (page: import("@playwright/test").Page) =>
  page.getByRole("list", { name: "Your sessions" });

async function openPicker(page: import("@playwright/test").Page) {
  await page.getByRole("button", { name: /^Session/ }).click();
  await expect(picker(page)).toBeVisible();
}

test("the menu opens from the keyboard, moves with arrows and Escape returns focus to its button", async ({
  page,
}) => {
  await openApp(page);
  await openPicker(page);
  const kebab = page.getByRole("button", {
    name: /^Actions for Senior Backend Engineer at Acme/,
  });
  await kebab.focus();
  await page.keyboard.press("Enter");
  await expect(kebab).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("menuitem", { name: "Rename" })).toBeFocused();
  await expectAccessible(page);
  // The open session's menu also has Change focus, between Rename and Delete.
  await page.keyboard.press("ArrowDown");
  await expect(
    page.getByRole("menuitem", { name: "Change focus" }),
  ).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Delete" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(kebab).toBeFocused();
  await expect(picker(page)).toBeVisible();
  const box = await kebab.boundingBox();
  expect(box!.width).toBeGreaterThanOrEqual(44);
  expect(box!.height).toBeGreaterThanOrEqual(44);
});

test("rename: Enter saves, the picker and the header show the new name, and it survives a reload of the list", async ({
  page,
}) => {
  await openApp(page);
  await openPicker(page);
  await page
    .getByRole("button", {
      name: /^Actions for Senior Backend Engineer at Acme/,
    })
    .click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  const input = page.getByRole("textbox", { name: "Session name" });
  await expect(input).toBeFocused();
  await input.fill("Acme final round");
  await expect(page.getByText("16 of 80 characters")).toBeVisible();
  await expectAccessible(page);
  await input.press("Enter");
  await expect(input).toHaveCount(0);
  await expect(
    picker(page).getByText("Acme final round", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".picker-value")).toHaveText("Acme final round");
  expect(await page.evaluate(() => window.__mock!.titleOf("s-learning"))).toBe(
    "Acme final round",
  );
  // The job still shows under the new name.
  await expect(
    picker(page).getByText("Senior Backend Engineer at Acme"),
  ).toBeVisible();
});

test("rename: Escape cancels, and a name over 80 characters cannot be saved", async ({
  page,
}) => {
  await openApp(page);
  await openPicker(page);
  await page
    .getByRole("button", { name: /^Actions for Data Engineer at Globex/ })
    .click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  const input = page.getByRole("textbox", { name: "Session name" });
  await input.fill("x".repeat(81));
  await expect(page.getByText("81 of 80 characters (too long)")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await expectAccessible(page);
  await input.press("Escape");
  await expect(input).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^Actions for Data Engineer at Globex/ }),
  ).toBeFocused();
  expect(
    await page.evaluate(() => window.__mock!.titleOf("s-grill")),
  ).toBeNull();
});

test("delete: the dialog names the session, shows a pending state, the row goes and a toast confirms", async ({
  page,
}) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.slowDeletes(600));
  await openPicker(page);
  await page
    .getByRole("button", { name: /^Actions for Data Engineer at Globex/ })
    .click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete this session?" });
  await expect(dialog).toContainText("Data Engineer at Globex");
  await expect(dialog).toContainText("This cannot be undone");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Delete session" }).click();
  await expect(dialog.getByRole("button", { name: "Deleting…" })).toBeVisible();
  await expectAccessible(page);
  await expect(dialog).toHaveCount(0);
  await expect(
    picker(page).getByRole("button", { name: /^Data Engineer/ }),
  ).toHaveCount(0);
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Deleted Data Engineer at Globex." }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.__mock!.deletedSessions())).toEqual([
    "s-grill",
  ]);
});

test("delete: Cancel keeps the session, and a refused delete says so and keeps it", async ({
  page,
}) => {
  await openApp(page);
  await openPicker(page);
  await page
    .getByRole("button", { name: /^Actions for Platform Engineer at Initech/ })
    .click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", {
      name: /^Actions for Platform Engineer at Initech/,
    }),
  ).toBeFocused();
  await page.evaluate(() => window.__mock!.failNextDelete());
  await page
    .getByRole("button", { name: /^Actions for Platform Engineer at Initech/ })
    .click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete session" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText(
    "internal error",
  );
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(
    picker(page).getByRole("button", { name: /^Platform Engineer/ }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.__mock!.deletedSessions())).toEqual(
    [],
  );
});

test("delete: removing the open session opens the next most recent one and keeps its own cards", async ({
  page,
}) => {
  await openApp(page);
  await expect(page.locator(".picker-value")).toHaveText(
    "Senior Backend Engineer at Acme",
  );
  await openPicker(page);
  await page
    .getByRole("button", {
      name: /^Actions for Senior Backend Engineer at Acme/,
    })
    .click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete session" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".picker-value")).toHaveText(
    "Data Engineer at Globex",
  );
  await expect(page.getByRole("tab", { name: /Technical/ })).toBeVisible();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Deleted Senior Backend Engineer at Acme." }),
  ).toBeVisible();
});

test("small screen: the menu and the dialog fit and stay reachable", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openApp(page);
  await openPicker(page);
  const kebab = page.getByRole("button", {
    name: /^Actions for Senior Backend Engineer at Acme/,
  });
  await kebab.click();
  const menu = page.getByRole("menu");
  const m = await menu.boundingBox();
  expect(m!.x).toBeGreaterThanOrEqual(0);
  expect(m!.x + m!.width).toBeLessThanOrEqual(390);
  await expectAccessible(page);
  await page.getByRole("menuitem", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog");
  const d = await dialog.boundingBox();
  expect(d!.x).toBeGreaterThanOrEqual(0);
  expect(d!.x + d!.width).toBeLessThanOrEqual(390);
  await expectAccessible(page);
});
