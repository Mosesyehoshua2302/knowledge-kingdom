import { expect, test } from "@playwright/test";
import {
  SECRET,
  chooseSession,
  expectAccessible,
  openApp,
  recordAnswer,
} from "./helpers";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("onboarding: upload a resume, paste a JD, then a tab becomes ready", async ({
  page,
}) => {
  await openApp(page, "empty");
  await expect(
    page.getByRole("heading", { name: "Start a practice session" }),
  ).toBeVisible();
  await expectAccessible(page);

  await page.getByLabel("Resume file").setInputFiles({
    name: "resume.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Ten years of Go."),
  });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await expect(
    page.getByText("Resume uploaded. We are indexing it now."),
  ).toBeVisible();

  await page
    .getByLabel("Paste the job description")
    .fill("Senior Go engineer. Kafka, Postgres.");
  await page.getByLabel("Job title (optional)").fill("Go Engineer");
  await page.getByRole("button", { name: "Start session" }).click();

  await expect(page.getByRole("tab", { name: /Technical/ })).toBeVisible();
  await expect(page.getByText("Building your Technical tab")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText(
    "Go Engineer",
  );

  await page.evaluate(() => {
    const mock = window.__mock!;
    mock.markReady(mock.newestSessionId()!, "technical");
  });
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Your Technical tab is ready." }),
  ).toBeVisible();
  await expect(page.locator("#card-prompt")).toHaveText(
    "How would you make a payment API safe to retry?",
  );
});

test("onboarding: a JD can be uploaded as a file", async ({ page }) => {
  await openApp(page, "empty");
  await page.getByLabel("Resume file").setInputFiles({
    name: "resume.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("cv"),
  });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await page.getByLabel("Or upload it as a file").setInputFiles({
    name: "jd.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Data role"),
  });
  await page.getByRole("button", { name: "Start session" }).click();
  await expect(page.getByText("Building your Technical tab")).toBeVisible();
});

test("tab states: ready, provisioning, failed with an enabled retry, and a tab_failed event", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Platform Engineer");
  await expect(page.locator("#card-prompt")).toBeVisible();

  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(page.getByText("Building your Behavioral tab")).toBeVisible();

  await page.getByRole("tab", { name: /Experience/ }).click();
  await expect(
    page.getByText("The Experience tab could not be built"),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry this tab" }),
  ).toBeEnabled();
  await expectAccessible(page);

  await page.evaluate(() => window.__mock!.markFailed("s-mixed", "company"));
  await expect(
    page
      .getByRole("alert")
      .filter({ hasText: "Your Company tab could not be built." }),
  ).toBeVisible();
  await page.getByRole("tab", { name: /Company/ }).click();
  await expect(
    page.getByText("The Company tab could not be built"),
  ).toBeVisible();

  await page.evaluate(() => window.__mock!.markReady("s-mixed", "behavioral"));
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Your Behavioral tab is ready." }),
  ).toBeVisible();
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(page.locator("#card-prompt")).toHaveText(
    "Tell me about a time you disagreed with your lead.",
  );
});

test("retry: a failed tab shows the building state, then its cards when tab_ready arrives", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Platform Engineer");
  await page.getByRole("tab", { name: /Experience/ }).click();
  await expect(
    page.getByText("The Experience tab could not be built"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Retry this tab" }).click();
  await expect(page.getByText("Building your Experience tab")).toBeVisible();
  await expectAccessible(page);
  await expect(page.locator("#card-prompt")).toBeVisible();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Your Experience tab is ready." }),
  ).toBeVisible();
  // The other tabs were not touched.
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(page.getByText("Building your Behavioral tab")).toBeVisible();
});

test("retry: a 409 says the tab is not failed any more, an error leaves the button usable", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Platform Engineer");
  await page.getByRole("tab", { name: /Experience/ }).click();
  await page.evaluate(() => window.__mock!.setNextRetry("error"));
  await page.getByRole("button", { name: "Retry this tab" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "internal error" }),
  ).toBeVisible();
  await expectAccessible(page);
  await page.evaluate(() => window.__mock!.setNextRetry("conflict"));
  await page.getByRole("button", { name: "Retry this tab" }).click();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "That tab is not failed any more." }),
  ).toBeVisible();
  await expect(page.locator("#card-prompt")).toBeVisible();
});

test("Learning mode: hint, answer, feedback, and no criteria for an uncleared card", async ({
  page,
}) => {
  await openApp(page);
  await expect(page.getByRole("radio", { name: /Learning/ })).toBeChecked();
  const prompt = page.locator("#card-prompt");
  await expect(prompt).toHaveText(
    "How would you make a payment API safe to retry?",
  );
  await expect(
    page.getByRole("button", { name: "Play the question" }),
  ).toBeEnabled();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Show a hint" }).click();
  await expect(
    page.getByText("Think about what the client can send with each request."),
  ).toBeVisible();
  await expect(page.getByText("You used a hint on this card.")).toBeVisible();

  await page.evaluate(() => window.__mock!.setNextOutcome("failed"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  const feedback = page.getByRole("region", { name: "Feedback" });
  await expect(feedback).toContainText("Not cleared");
  await expect(feedback).toContainText(
    "You touched on the topic but left out the main ideas.",
  );
  await expect(page.getByText(SECRET)).toHaveCount(0);

  await page.getByRole("button", { name: "Next card" }).click();
  await expect(prompt).toHaveText(
    "What happens to a Kafka consumer group when one consumer dies?",
  );
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(feedback).toContainText("Cleared");
  await expect(page.getByRole("progressbar")).toHaveAttribute(
    "aria-valuetext",
    "2 of 3 cards done",
  );
  await expectAccessible(page);
});

test("Learning mode: a follow-up card comes next", async ({ page }) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.setNextOutcome("follow_up"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await page.getByRole("button", { name: "Go to the follow-up" }).click();
  await expect(page.locator("#card-prompt")).toHaveText(
    "What would you do when the stored key is missing?",
  );
});

test("Learning mode: a failed evaluation shows its message and allows another try", async ({
  page,
}) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.setNextOutcome("error"));
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText(
    "We could not evaluate that answer. Please try again.",
  );
  await expect(
    page.getByRole("button", { name: "Start recording" }),
  ).toBeEnabled();
});

test("Grill mode: no hint, no feedback, a neutral recorded state, then the next card", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Data Engineer");
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();
  const prompt = page.locator("#card-prompt");
  await expect(prompt).toHaveText(
    "How would you make a payment API safe to retry?",
  );
  await expect(page.getByRole("button", { name: /hint/i })).toHaveCount(0);
  await expectAccessible(page);

  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(
    page.getByText("Answer recorded. Here is your next card."),
  ).toBeVisible();
  await expect(prompt).toHaveText(
    "What happens to a Kafka consumer group when one consumer dies?",
  );
  await page.waitForTimeout(400); // the mock sends its neutral `received` event after 150 ms
  await expect(page.getByText(/Score \d+/)).toHaveCount(0);
  await expect(
    page.getByText("Clear and well structured.", { exact: false }),
  ).toHaveCount(0);
  await expect(page.getByText(SECRET)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Feedback" })).toContainText(
    "held until you submit this tab",
  );
});

test("switching mode from Learning to Grill hides the hint", async ({
  page,
}) => {
  await openApp(page);
  await expect(page.getByRole("button", { name: "Show a hint" })).toBeVisible();
  // The radio is controlled: it turns on once the PATCH succeeds, so click and then wait.
  await page.getByRole("radio", { name: /Grill/ }).click();
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();
  await expect(page.getByRole("button", { name: /hint/i })).toHaveCount(0);
});

test("recorder: a blocked microphone explains how to allow it", async ({
  page,
}) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = () =>
      Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
  });
  await openApp(page);
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Microphone access is blocked" }),
  ).toContainText("set Microphone to Allow");
  await expect(page.getByRole("button", { name: "Try again" })).toBeEnabled();
});

test("session switching keeps each session's own cards and mode", async ({
  page,
}) => {
  await openApp(page);
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText(
    "Senior Backend Engineer at Acme",
  );
  await page.getByRole("button", { name: /^Session/ }).click();
  const list = page.getByRole("list", { name: "Your sessions" });
  // Three session rows, each with its ⋮ menu button, and the new-session row.
  await expect(list.getByRole("button")).toHaveCount(7);
  await expect(
    list.getByRole("button", { name: /New job description/ }),
  ).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(list).toBeHidden();

  await chooseSession(page, "Data Engineer");
  await expect(page.getByRole("button", { name: /^Session/ })).toContainText(
    "Data Engineer at Globex",
  );
  await expect(page.getByRole("radio", { name: /Grill/ })).toBeChecked();

  await chooseSession(page, "Senior Backend Engineer");
  await expect(page.getByRole("radio", { name: /Learning/ })).toBeChecked();
  await expect(page.getByRole("button", { name: "Show a hint" })).toBeVisible();

  await page.getByRole("button", { name: /^Session/ }).click();
  await page.getByRole("button", { name: /New job description/ }).click();
  await expect(
    page.getByRole("heading", { name: "Start a practice session" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator("#card-prompt")).toBeVisible();
});

test("keyboard: tabs move with the arrow keys and End reaches Results", async ({
  page,
}) => {
  await openApp(page);
  await page.getByRole("tab", { name: /Technical/ }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /Behavioral/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /Behavioral/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Results" })).toBeFocused();
  await expect(
    page.getByRole("button", { name: "Get my readiness score" }),
  ).toBeVisible();
  await expectAccessible(page);
});

test("Results: grade a Learning session, read the result and jump to a card to retry", async ({
  page,
}) => {
  await openApp(page);
  await page.getByRole("tab", { name: "Results" }).click();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Get my readiness score" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Grading your session" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Your results are ready." })
      .first(),
  ).toBeVisible();

  await expect(page.locator(".dial-number")).toHaveText("72");
  const areas = page.getByRole("region", { name: "By area" });
  await expect(areas).toContainText("Technical");
  await expect(areas).toContainText("78 out of 100");
  await expect(areas).toContainText("55 out of 100");
  const plan = page.getByRole("region", { name: "Improvement plan" });
  await expect(plan).toContainText("Stories stop before the result");
  await expect(page.getByText("This is your first grade.")).toBeVisible();
  const trend = page.getByRole("region", { name: "Readiness over time" });
  await expect(trend).toContainText("One grade so far");
  await expect(
    page.getByRole("region", { name: "Deferred feedback" }),
  ).toHaveCount(0);
  await expectAccessible(page);

  // Grading again adds a second point and a comparison.
  await page.getByRole("button", { name: "Grade again" }).click();
  await expect(trend).toContainText("Your last 2 grades");
  await expect(page.getByText("The same as your last grade.")).toBeVisible();

  await plan
    .getByRole("button", {
      name: "Retry card: What happens to a Kafka consumer group when one consumer dies?",
    })
    .click();
  await expect(page.getByRole("tab", { name: /Technical/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.locator("#card-prompt")).toHaveText(
    "What happens to a Kafka consumer group when one consumer dies?",
  );
  await expect(page.locator('[data-card-id="tech-0002"]')).toBeFocused();

  // A reload reads the stored grade back from the grades route.
  await page.reload();
  await page.getByRole("tab", { name: "Results" }).click();
  await expect(page.locator(".dial-number")).toHaveText("72");
});

test("Results: Grill feedback is held for Results and a failed run says so plainly", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Data Engineer");
  await recordAnswer(page);
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(
    page.getByText("Answer recorded. Here is your next card."),
  ).toBeVisible();
  const held = "You named retries but not how a repeat is recognised.";
  await expect(page.getByText(held, { exact: false })).toHaveCount(0);

  await page.getByRole("tab", { name: "Results" }).click();
  await page.getByRole("button", { name: "Get my readiness score" }).click();
  const deferred = page.getByRole("region", { name: "Deferred feedback" });
  await expect(deferred).toContainText(held);
  await expect(deferred).toContainText(
    "How would you make a payment API safe to retry?",
  );
  await expect(page.locator(".dial-number")).toHaveText("58");
  await expectAccessible(page);

  for (const tab of ["Technical", "Behavioral"]) {
    await page.getByRole("tab", { name: new RegExp(tab) }).click();
    await expect(page.locator("#card-prompt")).toBeVisible();
    await expect(page.getByText(held, { exact: false })).toHaveCount(0);
  }

  await page.getByRole("tab", { name: "Results" }).click();
  await page.evaluate(() => window.__mock!.failNextGrade());
  await page.getByRole("button", { name: "Grade again" }).click();
  const alert = page.locator(".results").getByRole("alert");
  await expect(alert).toHaveText(
    "We could not build your grade this time. Please try again.",
  );
  await expect(page.locator(".dial-number")).toHaveText("58");
  await expectAccessible(page);
});

test("Results: a grade whose event never came shows after a reload, with shortened feedback marked", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Data Engineer");
  await page.getByRole("tab", { name: "Results" }).click();
  await page.evaluate(() => window.__mock!.dropNextGradeEvent());
  await page.getByRole("button", { name: "Get my readiness score" }).click();
  await expect(page.getByRole("button", { name: "Grading…" })).toBeDisabled();
  await page.waitForFunction(() => window.__mock!.storedGrades() === 1);
  await expect(page.getByRole("button", { name: "Grading…" })).toBeDisabled();

  await page.reload();
  await chooseSession(page, "Data Engineer");
  await page.getByRole("tab", { name: "Results" }).click();
  await expect(page.locator(".dial-number")).toHaveText("58");
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Your results are ready." })
      .first(),
  ).toBeVisible();
  const deferred = page.getByRole("region", { name: "Deferred feedback" });
  await expect(deferred.getByText("Shortened")).toHaveCount(1);
  await expect(deferred).toContainText("You described the happy path well");
  await expect(deferred).not.toContainText("before a customer does");
  await expectAccessible(page);
});

test("Results: a session with nothing answered reads as words, not a zero", async ({
  page,
}) => {
  await openApp(page, "empty");
  await page.getByLabel("Resume file").setInputFiles({
    name: "resume.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("cv"),
  });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await page.getByLabel("Paste the job description").fill("Go engineer.");
  await page.getByRole("button", { name: "Start session" }).click();
  await page.getByRole("tab", { name: "Results" }).click();
  await page.getByRole("button", { name: "Get my readiness score" }).click();
  await expect(
    page.getByText(/No score yet\. You have not answered any cards/),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "By area" }).getByText("Not answered yet"),
  ).toHaveCount(4);
  await expect(page.locator(".dial-number")).toHaveCount(0);
  await expectAccessible(page);
});

test("every card shows its question as text next to the audio button", async ({
  page,
}) => {
  await openApp(page);
  for (const tab of ["Technical", "Behavioral", "Experience", "Company"]) {
    await page.getByRole("tab", { name: new RegExp(tab) }).click();
    await expect(page.locator("#card-prompt")).not.toBeEmpty();
    await expect(
      page.getByRole("button", { name: "Play the question" }),
    ).toBeVisible();
  }
});

test("index refresh: offered live and on the next open, Escape declines and accept keeps the cards", async ({
  page,
}) => {
  await openApp(page);
  await expect(page.locator("#card-prompt")).toBeVisible();

  // Online: reindex_ready opens the dialog in the open session.
  await page.evaluate(() => window.__mock!.resumeIndexed(true));
  const dialog = page.getByRole("dialog", { name: "Use your updated resume?" });
  await expect(dialog).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Use updated resume" }),
  ).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  // Offline: the next session opened offers the refresh from pending_index_version.
  await page.evaluate(() => window.__mock!.resumeIndexed(false));
  await chooseSession(page, "Data Engineer");
  await expect(dialog).toBeVisible();
  const prompt = await page.locator("#card-prompt").textContent();
  await page.getByRole("button", { name: "Use updated resume" }).click();
  await expect(dialog).toBeHidden();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "This session now uses your latest resume." }),
  ).toBeVisible();
  await expect(page.locator("#card-prompt")).toHaveText(prompt ?? "");
  expect(
    await page.evaluate(() => window.__mock!.indexVersion("s-grill")),
  ).toBe(3);
});

test("settings: delete my data needs the typed word, shows progress and done, then signs out", async ({
  page,
}) => {
  await openApp(page);
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(
    page.getByRole("heading", { name: "Settings", level: 2 }),
  ).toBeVisible();
  await expect(
    page.getByText("Your sign-in account stays", { exact: false }),
  ).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Delete my data" }).click();
  const field = page.getByLabel("Type DELETE to confirm");
  await expect(field).toBeFocused();
  const confirm = page.getByRole("button", { name: "Delete everything" });
  await expect(confirm).toBeDisabled();
  await field.fill("delete");
  await expect(confirm).toBeEnabled();
  await expectAccessible(page);
  await confirm.click();
  const done = page.getByRole("heading", {
    name: "Your data is being deleted",
  });
  await expect(done).toBeFocused();
  expect(await page.evaluate(() => window.__mock!.profileDeleted())).toBe(true);
  await expectAccessible(page);
  // The mock sign-out reloads the page, which drops the mock's state.
  await page.getByRole("button", { name: "Sign out now" }).click();
  await expect(
    page.getByRole("heading", { name: "Interview Coach", level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Settings" })).toBeVisible();
});

test("building: the bar shows real progress from events and from the cards route", async ({
  page,
}) => {
  await openApp(page);
  await chooseSession(page, "Platform Engineer");
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  const bar = page.getByRole("progressbar", {
    name: "Building the Behavioral tab",
  });
  await expect(bar).toHaveAttribute("aria-valuenow", "20");
  await expect(bar).toHaveAttribute("aria-valuemin", "0");
  await expect(bar).toHaveAttribute("aria-valuemax", "100");
  await expect(
    page.getByText("Planning your questions", { exact: true }),
  ).toBeVisible();
  await page.evaluate(() =>
    window.__mock!.advance(
      "s-mixed",
      "behavioral",
      45,
      "Writing your questions",
    ),
  );
  await expect(bar).toHaveAttribute("aria-valuenow", "45");
  await expect(bar).toHaveAttribute(
    "aria-valuetext",
    "45%, Writing your questions",
  );
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "Behavioral tab: Writing your questions, 45%." }),
  ).toBeAttached();
  await expectAccessible(page);
  // Offline: the event is missed. Opening the session again reads the progress from the cards route.
  await page.evaluate(() =>
    window.__mock!.advance(
      "s-mixed",
      "behavioral",
      85,
      "Checking your questions",
      true,
    ),
  );
  await expect(bar).toHaveAttribute("aria-valuenow", "45");
  await chooseSession(page, "Senior Backend Engineer");
  await chooseSession(page, "Platform Engineer");
  await page.getByRole("tab", { name: /Behavioral/ }).click();
  await expect(bar).toHaveAttribute("aria-valuenow", "85");
  await expect(
    page.getByText("Checking your questions", { exact: true }),
  ).toBeVisible();
  await page.evaluate(() => window.__mock!.markReady("s-mixed", "behavioral"));
  await expect(page.locator("#card-prompt")).toBeVisible();
});

test("building: a new session's tabs move on their own after the JD is added", async ({
  page,
}) => {
  await openApp(page, "empty");
  await page.getByLabel("Resume file").setInputFiles({
    name: "resume.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("cv"),
  });
  await page.getByRole("button", { name: "Upload resume" }).click();
  await page
    .getByLabel("Paste the job description")
    .fill("Senior Go engineer.");
  await page.getByRole("button", { name: "Start session" }).click();
  const bar = page.getByRole("progressbar", {
    name: "Building the Technical tab",
  });
  await expect(bar).toHaveAttribute("aria-valuenow", "45");
  await expect(
    page.getByText("Writing your questions", { exact: true }),
  ).toBeVisible();
});

test("building: a stalled tab says it is taking longer and Retry rebuilds it", async ({
  page,
}) => {
  await openApp(page);
  await page.evaluate(() => window.__mock!.stall("s-mixed", "company"));
  await chooseSession(page, "Platform Engineer");
  await page.getByRole("tab", { name: /Company/ }).click();
  await expect(
    page.getByText("Taking longer than usual", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("progressbar", { name: "Building the Company tab" }),
  ).toHaveAttribute("aria-valuenow", "20");
  const retry = page.getByRole("button", { name: "Retry this tab" });
  await expect(retry).toBeEnabled();
  await expectAccessible(page);
  await retry.click();
  await expect(
    page.getByText("Taking longer than usual", { exact: true }),
  ).toBeHidden();
  await expect(page.locator("#card-prompt")).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "Your Company tab is ready." }),
  ).toBeVisible();
});
