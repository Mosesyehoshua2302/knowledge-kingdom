import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Grade, GradingCompleteEvent, TrendPoint } from "../api/types";
import { parseEvent } from "../state/notifier";
import { StoreProvider } from "../state/StoreContext";
import { createAppStore, type AppStore } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { Practice } from "./Practice";
import { Results } from "./Results";

const AT = "2026-03-01T10:00:00.000001Z";

function grade(over: Partial<Grade> = {}): Grade {
  return {
    session_id: "s1",
    mode: "learning",
    readiness_score: 72,
    domain_scores: {
      technical: 78,
      behavioral: 64,
      experience: 81,
      company: null,
    },
    rationale: "Clear technical answers.",
    improvement_plan: {
      weaknesses: [
        {
          domain: "technical",
          weakness: "Failure cases",
          practice: "Say what happens when a part dies.",
          retry_card_ids: ["c2", "gone-9"],
        },
      ],
    },
    comparison: {
      previous_count: 1,
      change: "improved",
      delta: 6,
      summary: "Better than last time.",
    },
    deferred_feedback: [],
    ...over,
  };
}

const point = (
  graded_at: string,
  readiness_score: number | null,
): TrendPoint => ({ graded_at, session_id: "s1", readiness_score });

function complete(
  g: Grade = grade(),
  trend: TrendPoint[] = [point("2026-02-01T00:00:00Z", 66), point(AT, 72)],
  graded_at = AT,
): GradingCompleteEvent {
  return {
    type: "grading_complete",
    session_id: "s1",
    graded_at,
    status: "complete",
    grade: g,
    trend,
  };
}

async function opened(api = fakeApi()) {
  const store = createAppStore(api);
  await store.getState().loadSessions();
  await store.getState().selectSession("s1");
  return { api, store };
}

function show(store: AppStore) {
  return render(
    <StoreProvider store={store}>
      <Results />
    </StoreProvider>,
  );
}

beforeEach(() => sessionStorage.clear());

describe("grading in the store", () => {
  it("goes idle, grading, complete from the 202 and the event", async () => {
    const api = fakeApi({
      grade: vi.fn().mockResolvedValue({
        session_id: "s1",
        status: "grading",
        graded_at: AT,
      }),
    });
    const { store } = await opened(api);
    expect(store.getState().grading.status).toBe("idle");
    const started = store.getState().startGrading();
    expect(store.getState().grading.status).toBe("grading");
    await started;
    expect(api.grade).toHaveBeenCalledWith("s1");
    expect(store.getState().grading.gradedAt).toBe(AT);
    store.getState().handleEvent(complete());
    expect(store.getState().grading).toMatchObject({
      status: "complete",
      grade: { readiness_score: 72 },
    });
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Your results are ready.",
    );
  });

  it("a failed run keeps the last grade and shows the plain message", async () => {
    const { store } = await opened();
    store.getState().handleEvent(complete());
    store.getState().handleEvent({
      type: "grading_complete",
      session_id: "s1",
      graded_at: "2026-03-02T00:00:00Z",
      status: "failed",
      message: "We could not build your grade this time.",
    });
    expect(store.getState().grading).toMatchObject({
      status: "failed",
      message: "We could not build your grade this time.",
      grade: { readiness_score: 72 },
    });
  });

  it("a start error is shown as failed", async () => {
    const { ApiError } = await import("../api/client");
    const { store } = await opened(
      fakeApi({
        grade: vi
          .fn()
          .mockRejectedValue(new ApiError(404, "session not found")),
      }),
    );
    await store.getState().startGrading();
    expect(store.getState().grading).toMatchObject({
      status: "failed",
      message: "session not found",
    });
  });

  it("an older run finishing late does not replace a newer grade", async () => {
    const { store } = await opened();
    store
      .getState()
      .handleEvent(
        complete(grade({ readiness_score: 80 }), [], "2026-03-05T00:00:00Z"),
      );
    store
      .getState()
      .handleEvent(
        complete(grade({ readiness_score: 10 }), [], "2026-03-01T00:00:00Z"),
      );
    expect(store.getState().grading.grade?.readiness_score).toBe(80);
  });

  it("keeps the last grade in sessionStorage, never localStorage, and reloads it with the session", async () => {
    const { store } = await opened();
    store.getState().handleEvent(complete());
    expect(sessionStorage.getItem("ic.grade.s1")).toContain(
      '"readiness_score":72',
    );
    expect(
      Object.keys(localStorage).filter((k) => k.startsWith("ic.grade")),
    ).toEqual([]);
    const again = await opened();
    expect(again.store.getState().grading).toMatchObject({
      status: "complete",
      grade: { readiness_score: 72 },
    });
  });

  it("a grade for another session is stored and announced but not shown", async () => {
    const { store } = await opened();
    store.getState().handleEvent({ ...complete(), session_id: "s9" });
    expect(store.getState().grading.status).toBe("idle");
    expect(sessionStorage.getItem("ic.grade.s9")).not.toBeNull();
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Your results for another session are ready.",
    );
  });

  it("a retry link opens the card's tab with the card on screen", async () => {
    const { store } = await opened();
    store.getState().setActiveTab("results");
    store.getState().retryCard("c2", "technical");
    expect(store.getState()).toMatchObject({
      activeTab: "technical",
      focusCard: "c2",
    });
    expect(store.getState().viewing.technical).toBe("c2");
    store.getState().setActiveTab("results");
    store.getState().retryCard("gone-9", "company");
    expect(store.getState()).toMatchObject({
      activeTab: "company",
      focusCard: null,
    });
  });
});

describe("parseEvent for grading_complete", () => {
  it("accepts complete and failed events", () => {
    expect(parseEvent(JSON.stringify(complete()))).not.toBeNull();
    expect(
      parseEvent(
        JSON.stringify({
          type: "grading_complete",
          session_id: "s1",
          graded_at: AT,
          status: "failed",
          message: "m",
        }),
      ),
    ).not.toBeNull();
  });

  it("drops malformed ones", () => {
    const { grade: _g, ...noGrade } = complete() as Extract<
      GradingCompleteEvent,
      { status: "complete" }
    >;
    expect(parseEvent(JSON.stringify(noGrade))).toBeNull();
    expect(
      parseEvent(JSON.stringify({ ...complete(), trend: null })),
    ).toBeNull();
    expect(
      parseEvent(
        JSON.stringify({
          type: "grading_complete",
          session_id: "s1",
          graded_at: AT,
          status: "failed",
        }),
      ),
    ).toBeNull();
    expect(
      parseEvent(JSON.stringify({ ...complete(), status: "weird" })),
    ).toBeNull();
    expect(
      parseEvent(JSON.stringify({ ...complete(), session_id: 5 })),
    ).toBeNull();
  });
});

describe("Results view", () => {
  it("starts grading and says so in a live region", async () => {
    const api = fakeApi({
      grade: vi.fn().mockReturnValue(new Promise(() => {})),
    });
    const { store } = await opened(api);
    show(store);
    await userEvent.click(
      screen.getByRole("button", { name: "Get my readiness score" }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Grading your session",
    );
    expect(screen.getByRole("button", { name: "Grading…" })).toBeDisabled();
  });

  it("shows the score, areas, plan, comparison and trend", async () => {
    const { store } = await opened();
    store.getState().handleEvent(complete());
    show(store);
    expect(
      screen.getByText("72", { selector: ".dial-number" }),
    ).toBeInTheDocument();
    expect(screen.getByText("out of 100")).toBeInTheDocument();
    expect(
      screen.getByText("Up 6 points from your last grade."),
    ).toBeInTheDocument();
    const areas = screen.getByRole("region", { name: "By area" });
    expect(within(areas).getByText("78 out of 100")).toBeInTheDocument();
    expect(within(areas).getByText("Not answered yet")).toBeInTheDocument();
    const plan = screen.getByRole("region", { name: "Improvement plan" });
    expect(within(plan).getByText("Failure cases")).toBeInTheDocument();
    expect(
      within(plan).getAllByRole("button", { name: /^Retry card/ }),
    ).toHaveLength(2);
    expect(
      within(plan).getByRole("button", { name: "Retry card: Question c2?" }),
    ).toBeInTheDocument();
    const trend = screen.getByRole("region", { name: "Readiness over time" });
    expect(within(trend).getAllByRole("row")).toHaveLength(3);
    expect(
      screen.queryByRole("region", { name: "Deferred feedback" }),
    ).toBeNull();
  });

  it("reads a null score as words and a single trend point still renders", async () => {
    const { store } = await opened();
    const empty = grade({
      readiness_score: null,
      domain_scores: {
        technical: null,
        behavioral: null,
        experience: null,
        company: null,
      },
      improvement_plan: { weaknesses: [] },
      comparison: {
        previous_count: 0,
        change: "first_grade",
        delta: null,
        summary: "Nothing yet.",
      },
    });
    store.getState().handleEvent(complete(empty, [point(AT, null)]));
    show(store);
    expect(
      screen.getByText(/No score yet\. You have not answered any cards/),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Not answered yet")).toHaveLength(4);
    expect(screen.getByText("This is your first grade.")).toBeInTheDocument();
    expect(screen.getByText(/One grade so far/)).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "No score" })).toBeInTheDocument();
  });

  it("shows Grill deferred feedback on Results only, never in a practice tab", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id, tab) =>
          cardsResponse(
            tab,
            tab === "technical" ? [makeCard("c1"), makeCard("c2")] : [],
            "grill",
          ),
        ),
    });
    const { store } = await opened(api);
    const held = "Name the idempotency key next time.";
    store.getState().handleEvent(
      complete(
        grade({
          mode: "grill",
          deferred_feedback: [
            { card_id: "c1", domain: "technical", feedback: held },
          ],
        }),
      ),
    );
    const { unmount } = show(store);
    const section = screen.getByRole("region", { name: "Deferred feedback" });
    expect(within(section).getByText(held)).toBeInTheDocument();
    expect(within(section).getByText("Question c1?")).toBeInTheDocument();
    unmount();
    render(
      <StoreProvider store={store}>
        <Practice tab="technical" />
      </StoreProvider>,
    );
    expect(screen.queryByText(held)).toBeNull();
  });

  it("a retry link moves focus to the card in its tab", async () => {
    const { store } = await opened();
    store.getState().handleEvent(complete());
    const { unmount } = show(store);
    await userEvent.click(
      screen.getByRole("button", { name: "Retry card: Question c2?" }),
    );
    unmount();
    expect(store.getState().activeTab).toBe("technical");
    await act(async () => {
      render(
        <StoreProvider store={store}>
          <Practice tab="technical" />
        </StoreProvider>,
      );
    });
    expect(
      screen.getByText("Question c2?", { selector: "#card-prompt" }),
    ).toBeInTheDocument();
    expect(document.activeElement).toBe(
      document.querySelector('[data-card-id="c2"]'),
    );
    expect(store.getState().focusCard).toBeNull();
  });

  it("shows a failed run's message as an alert", async () => {
    const { store } = await opened();
    store.getState().handleEvent({
      type: "grading_complete",
      session_id: "s1",
      graded_at: AT,
      status: "failed",
      message: "We could not build your grade this time.",
    });
    show(store);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "We could not build your grade this time.",
    );
  });
});
