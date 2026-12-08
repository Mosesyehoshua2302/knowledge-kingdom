import { expect, test } from "@playwright/test";
import { SECRET, chooseSession, expectAccessible, openApp, recordAnswer } from "./helpers";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("onboarding: upload a resume, paste a JD, then a tab becomes ready", async ({ page }) => {
  await openApp(page, "empty");
  await expect(page.getByRole("heading", { name: "Start a practice session" })).toBeVisible();
  await expectAccessible(page);

  await page.getByLabel("Resume file").setInputFiles({ name: "resume.txt", mimeType: "text/plain", buffer: Buffer.from("Ten years of Go.") });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await expect(page.getByText("Resume uploaded. We are indexing it now.")).toBeVisible();

  await page.getByLabel("Paste the job description").fill("Senior Go engineer. Kafka, Postgres.");
  await page.getByLabel("Job title (optional)").fill("Go Engineer");
  await page.getByRole("button", { name: "Start session" }).click();

  await expect(page.getByRole("tab", { name: /Technical/ })).toBeVisible();
  await expect(page.getByText("Building your Technical tab")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText("Go Engineer");

  await page.evaluate(() => {
    const mock = window.__mock!;
    mock.markReady(mock.newestSessionId()!, "technical");
  });
  await expect(page.getByRole("status").filter({ hasText: "Your Technical tab is ready." })).toBeVisible();
  await expect(page.locator("#card-prompt")).toHaveText("How would you make a payment API safe to retry?");
});

test("onboarding: a JD can be uploaded as a file", async ({ page }) => {
  await openApp(page, "empty");
  await page.getByLabel("Resume file").setInputFiles({ name: "resume.txt", mimeType: "text/plain", buffer: Buffer.from("cv") });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await page.getByLabel("Or upload it as a file").setInputFiles({ name: "jd.txt", mimeType: "text/plain", buffer: Buffer.from("Data role") });
  await page.getByRole("button", { name: "Start session" }).click();
  await expect(page.getByText("Building your Technical tab")).toBeVisible();
});

test("tab states: ready, provisioning, failed with a disabled retry, and a tab_failed event", async ({ page }) => {
  await openApp(page);
  await chooseSession(page, "Platform Engineer");
  await expect(page.locator("#card-prompt")).toBeVisible();

  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(page.getByText("Building your Behavioral tab")).toBeVisible();

  await page.getByRole("tab", { name: /Experience/ }).click();
  await expect(page.getByText("The Experience tab could not be built")).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry this tab" })).toBeDisabled();
  await expectAccessible(page);

  await page.evaluate(() => window.__mock!.markFailed("s-mixed", "company"));
  await expect(page.getByRole("alert").filter({ hasText: "Your Company tab could not be built." })).toBeVisible();
  await page.getByRole("tab", { name: /Company/ }).click();
  await expect(page.getByText("The Company tab could not be built")).toBeVisible();

  await page.evaluate(() => window.__mock!.markReady("s-mixed", "behavioral"));
  await expect(page.getByRole("status").filter({ hasText: "Your Behavioral tab is ready." })).toBeVisible();
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(page.locator("#card-prompt")).toHaveText("Tell me about a time you disagreed with your lead.");
});

test("Learning mode: hint, answer, feedback, and no criteria for an uncleared card", async ({ page }) => {
  await openApp(page);
  await expect(page.getByRole("radio", { name: /Learning/ })).toBeChecked();
  const prompt = page.locator("#card-prompt");
  await expect(prompt).toHaveText("How would you make a payment API safe to retry?");
  await expect(page.getByRole("button", { name: "Play the question" })).toBeEnabled();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Show a hint" }).click();
  await expect(page.getByText("Think about what the client can send with each request.")).toBeVisible();
  await expect(page.getByText("You used a hint on this card.")).toBeVisible();

  await page.evaluate(() => window.__mock!.setNextOutcome("failed"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  const feedback = page.getByRole("region", { name: "Feedback" });
  await expect(feedback).toContainText("Not cleared");
  await expect(feedback).toContainText("You touched on the topic but left out the main ideas.");
  await expect(page.getByText(SECRET)).toHaveCount(0);

  await page.getByRole("button", { name: "Next card" }).click();
  await expect(prompt).toHaveText("What happens to a Kafka consumer group when one consumer dies?");
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(feedback).toContainText("Cleared");
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "2 of 3 cards done");
  await expectAccessible(page);
});

test("Learning mode: a follow-up card comes next", async ({ page }) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.setNextOutcome("follow_up"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await page.getByRole("button", { name: "Go to the follow-up" }).click();
  await expect(page.locator("#card-prompt")).toHaveText("What would you do when the stored key is missing?");
});

test("Learning mode: a failed evaluation shows its message and allows another try", async ({ page }) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.setNextOutcome("error"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText("We could not evaluate that answer. Please try again.");
  await expect(page.getByRole("button", { name: "Start recording" })).toBeEnabled();
});

test("Grill mode: no hint, no feedback, a neutral recorded state, then the next card", async ({ page }) => {
  await openApp(page);
  await chooseSession(page, "Data Engineer");
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();
  const prompt = page.locator("#card-prompt");
  await expect(prompt).toHaveText("How would you make a payment API safe to retry?");
  await expect(page.getByRole("button", { name: /hint/i })).toHaveCount(0);
  await expectAccessible(page);

  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByText("Answer recorded. Here is your next card.")).toBeVisible();
  await expect(prompt).toHaveText("What happens to a Kafka consumer group when one consumer dies?");
  await page.waitForTimeout(400); // the mock sends its neutral `received` event after 150 ms
  await expect(page.getByText(/Score \d+/)).toHaveCount(0);
  await expect(page.getByText("Clear and well structured.", { exact: false })).toHaveCount(0);
  await expect(page.getByText(SECRET)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText("held until the end");
});

test("switching mode from Learning to Grill hides the hint", async ({ page }) => {
  await openApp(page);
  await expect(page.getByRole("button", { name: "Show a hint" })).toBeVisible();
  // The radio is controlled: it turns on once the PATCH succeeds, so click and then wait.
  await page.getByRole("radio", { name: /Grill/ }).click();
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();
  await expect(page.getByRole("button", { name: /hint/i })).toHaveCount(0);
});

test("recorder: a blocked microphone explains how to allow it", async ({ page }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
  });
  await openApp(page);
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Microphone access is blocked" })).toContainText("set Microphone to Allow");
  await expect(page.getByRole("button", { name: "Try again" })).toBeEnabled();
});

test("session switching keeps each session's own cards and mode", async ({ page }) => {
  await openApp(page);
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText("Senior Backend Engineer at Acme");
  await page.getByRole("button", { name: /^Session/ }).click();
  const list = page.getByRole("list", { name: "Your sessions" });
  await expect(list.getByRole("button")).toHaveCount(4);
  await expect(list.getByRole("button", { name: /New job description/ })).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(list).toBeHidden();

  await chooseSession(page, "Data Engineer");
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText("Data Engineer at Globex");
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();

  await chooseSession(page, "Senior Backend Engineer");
  await expect(page.getByRole("radio", { name: /Learning/ })).toBeChecked();
  await expect(page.getByRole("button", { name: "Show a hint" })).toBeVisible();

  await page.getByRole("button", { name: /^Session/ }).click();
  await page.getByRole("button", { name: /New job description/ }).click();
  await expect(page.getByRole("heading", { name: "Start a practice session" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator("#card-prompt")).toBeVisible();
});

test("keyboard: tabs move with the arrow keys and the Results placeholder calls grade", async ({ page }) => {
  await openApp(page);
  await page.getByRole("tab", { name: /Technical/ }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /Behavioral/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /Behavioral/ })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Results" })).toBeFocused();
  await page.getByRole("button", { name: "Get my readiness score" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Grading is not available yet" })).toBeVisible();
  await expectAccessible(page);
});

test("every card shows its question as text next to the audio button", async ({ page }) => {
  await openApp(page);
  for (const tab of ["Technical", "Behavioral", "Experience", "Company"]) {
    await page.getByRole("tab", { name: new RegExp(tab) }).click();
    await expect(page.locator("#card-prompt")).not.toBeEmpty();
    await expect(page.getByRole("button", { name: "Play the question" })).toBeVisible();
  }
});
