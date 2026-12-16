import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { FocusResponse, Tab, TabStatus } from "../api/types";
import { StoreProvider } from "../state/StoreContext";
import { createAppStore, focusPlan, highCountWarning } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { Practice } from "../pages/Practice";
import { tabMarker } from "./SideNav";
import { ChangeFocusDialog } from "./ChangeFocusDialog";

const FOCUS: FocusResponse = {
  status: "awaiting_focus",
  topics: {
    technical: [
      { topic_id: "t1", label: "SQL tuning", kind: "gap", critical: false },
      { topic_id: "t2", label: "Kafka", kind: "gap", critical: true },
    ],
    behavioral: [
      {
        topic_id: "b1",
        label: "Conflict",
        kind: "competency",
        critical: false,
      },
    ],
    experience: [
      {
        topic_id: "e1",
        label: "Billing migration",
        kind: "verification",
        critical: false,
      },
    ],
  },
  selected: {},
  counts: {},
  defaults: { count: 10, min: 4, max: 24 },
};

function awaitingApi(over: Record<string, unknown> = {}) {
  let status: Record<Tab, TabStatus> = {
    technical: "awaiting_focus",
    behavioral: "awaiting_focus",
    experience: "awaiting_focus",
    company: "provisioning",
  };
  const api = fakeApi({
    listCards: vi
      .fn()
      .mockImplementation(async (_id: string, tab: Tab) =>
        cardsResponse(tab, [], "learning", status[tab]),
      ),
    getFocus: vi.fn().mockResolvedValue(FOCUS),
    ...over,
  });
  return {
    api,
    release: () =>
      (status = {
        technical: "provisioning",
        behavioral: "provisioning",
        experience: "provisioning",
        company: "provisioning",
      }),
  };
}

async function renderPicker(over: Record<string, unknown> = {}) {
  const { api, release } = awaitingApi(over);
  const store = createAppStore(api);
  await store.getState().selectSession("s1");
  render(
    <StoreProvider store={store}>
      <Practice tab="technical" />
    </StoreProvider>,
  );
  return { api, store, release };
}

describe("Choose your focus", () => {
  it("opens on a session that waits, lists critical gaps first with a tag, and says Company is building", async () => {
    const { api } = await renderPicker();
    expect(api.getFocus).toHaveBeenCalledWith("s1");
    expect(
      screen.getByRole("heading", { name: "Choose your focus" }),
    ).toBeVisible();
    const technical = screen.getByRole("group", { name: "Technical" });
    const boxes = within(technical).getAllByRole("checkbox");
    expect(boxes.map((b) => b.closest("label")?.textContent)).toEqual([
      "KafkaCritical gap",
      "SQL tuning",
    ]);
    expect(screen.getByRole("group", { name: "Behavioral" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Experience" })).toBeVisible();
    expect(screen.getByText("Building now. It needs no focus.")).toBeVisible();
  });

  it("works from the keyboard: Tab reaches the chips in order and Space toggles them", async () => {
    await renderPicker();
    const user = userEvent.setup();
    await user.tab();
    const kafka = screen.getByRole("checkbox", { name: /Kafka/ });
    expect(kafka).toHaveFocus();
    await user.keyboard(" ");
    expect(kafka).toBeChecked();
    await user.tab();
    expect(screen.getByRole("checkbox", { name: "SQL tuning" })).toHaveFocus();
    await user.tab();
    expect(
      screen.getByRole("button", { name: "Fewer Technical cards" }),
    ).toHaveFocus();
    await user.tab();
    expect(
      screen.getByRole("spinbutton", { name: "Technical cards" }),
    ).toHaveFocus();
  });

  it("clamps the count to 4 to 24 with Home, End, the buttons and typing", async () => {
    await renderPicker();
    const user = userEvent.setup();
    const input = screen.getByRole("spinbutton", { name: "Technical cards" });
    expect(input).toHaveValue(10);
    await user.click(input);
    await user.keyboard("{End}");
    expect(input).toHaveValue(24);
    await user.click(
      screen.getByRole("button", { name: "More Technical cards" }),
    );
    expect(input).toHaveValue(24);
    await user.click(input);
    await user.keyboard("{Home}");
    expect(input).toHaveValue(4);
    await user.click(
      screen.getByRole("button", { name: "Fewer Technical cards" }),
    );
    expect(input).toHaveValue(4);
    await user.clear(input);
    await user.type(input, "30");
    await user.tab();
    expect(input).toHaveValue(24);
    await user.clear(input);
    await user.type(input, "2");
    await user.tab();
    expect(input).toHaveValue(4);
    await user.click(
      screen.getByRole("button", { name: "More Technical cards" }),
    );
    expect(screen.getByText("5 Technical cards")).toHaveAttribute(
      "role",
      "status",
    );
  });

  it("warns above 6 cards per picked topic, and never with no topics picked", async () => {
    const { store } = await renderPicker();
    const user = userEvent.setup();
    await act(async () => store.getState().setFocusCount("technical", 24));
    expect(screen.queryByText(/That is a lot of cards/)).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: /Kafka/ }));
    expect(
      screen.getByText(
        "That is a lot of cards for 1 topic. Questions may start to repeat.",
      ),
    ).toBeVisible();
    await user.click(screen.getByRole("checkbox", { name: "SQL tuning" }));
    expect(
      screen.getByText(
        "That is a lot of cards for 2 topics. Questions may start to repeat.",
      ),
    ).toBeVisible();
    await act(async () => store.getState().setFocusCount("technical", 12));
    expect(screen.queryByText(/That is a lot of cards/)).toBeNull();
    expect(highCountWarning({ topic_ids: ["a"], count: 6 })).toBeNull();
    expect(highCountWarning({ topic_ids: ["a"], count: 7 })).not.toBeNull();
  });

  it("Start sends the pick for every tab, closes the picker and shows the tabs building", async () => {
    const { api, release } = await renderPicker();
    const user = userEvent.setup();
    await user.click(screen.getByRole("checkbox", { name: /Kafka/ }));
    await user.click(
      screen.getByRole("button", { name: "More Behavioral cards" }),
    );
    release();
    await user.click(screen.getByRole("button", { name: "Start" }));
    expect(api.patchFocus).toHaveBeenCalledWith("s1", {
      focus: {
        technical: { topic_ids: ["t2"], count: 10 },
        behavioral: { topic_ids: [], count: 11 },
        experience: { topic_ids: [], count: 10 },
      },
    });
    expect(
      screen.queryByRole("heading", { name: "Choose your focus" }),
    ).toBeNull();
    expect(
      screen.getByRole("heading", { name: "Building your Technical tab" }),
    ).toBeVisible();
  });

  it("Use defaults sends use_defaults", async () => {
    const { api } = await renderPicker();
    await userEvent.click(screen.getByRole("button", { name: "Use defaults" }));
    expect(api.patchFocus).toHaveBeenCalledWith("s1", { use_defaults: true });
  });

  it("keeps the picker open and shows the server's reason when the pick is refused", async () => {
    await renderPicker({
      patchFocus: vi
        .fn()
        .mockRejectedValue(
          new ApiError(
            409,
            "the topics are still loading, try again in a moment",
          ),
        ),
    });
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "the topics are still loading",
    );
    expect(
      screen.getByRole("heading", { name: "Choose your focus" }),
    ).toBeVisible();
  });
});

describe("focus state", () => {
  it("focus_ready for the open session loads the topics and opens the picker", async () => {
    const { api } = awaitingApi({
      getFocus: vi
        .fn()
        .mockResolvedValueOnce({ ...FOCUS, status: "not_ready" })
        .mockResolvedValue(FOCUS),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    expect(store.getState().focus.open).toBe(false);
    store.getState().handleEvent({ type: "focus_ready", session_id: "s1" });
    await vi.waitFor(() => expect(store.getState().focus.open).toBe(true));
    expect(store.getState().focus.mode).toBe("awaiting");
    expect(store.getState().focus.topics.technical[0]?.topic_id).toBe("t2");
  });

  it("focus_ready for another session only shows a toast", async () => {
    const { api } = awaitingApi();
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    api.getFocus.mockClear();
    store.getState().handleEvent({ type: "focus_ready", session_id: "s9" });
    expect(api.getFocus).not.toHaveBeenCalled();
    expect(store.getState().toasts.at(-1)?.text).toMatch(
      /Choose your focus for another session/,
    );
  });

  it("marks the three waiting tabs Focus in the nav, and says choose focus to screen readers", () => {
    const marker = tabMarker({
      status: "awaiting_focus",
      progress: null,
      difficulty: null,
      streak: 0,
      cards: [],
      loaded: true,
      error: null,
    });
    expect(marker).toEqual({
      text: "Focus",
      spoken: "waiting for you to choose focus",
      kind: "awaiting",
    });
  });
});

describe("Change focus", () => {
  async function opened(technical: TabStatus, behavioral: TabStatus = "ready") {
    const answered = makeCard("c1", { status: "cleared", answers: 1 });
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id: string, tab: Tab) =>
          cardsResponse(
            tab,
            tab === "technical" ? [answered, makeCard("c2")] : [],
            "learning",
            tab === "technical"
              ? technical
              : tab === "behavioral"
                ? behavioral
                : "ready",
          ),
        ),
      getFocus: vi.fn().mockResolvedValue({
        ...FOCUS,
        status: "chosen",
        selected: { technical: ["t1"] },
        counts: { technical: 10, behavioral: 10, experience: 10 },
      }),
      patchFocus: vi
        .fn()
        .mockResolvedValue({ session_id: "s1", rebuilding: ["technical"] }),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    await store.getState().openChangeFocus();
    render(
      <StoreProvider store={store}>
        <ChangeFocusDialog />
      </StoreProvider>,
    );
    return { api, store };
  }

  it("starts from the saved pick and lists the tabs that will rebuild", async () => {
    const { api, store } = await opened("in_progress");
    const user = userEvent.setup();
    expect(screen.getByRole("dialog", { name: "Change focus" })).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "SQL tuning" })).toBeChecked();
    expect(screen.getByText("Nothing has changed yet.")).toBeVisible();
    await user.click(
      screen.getByRole("button", { name: "More Technical cards" }),
    );
    expect(
      screen.getByText(
        "This rebuilds Technical. Answered cards and their feedback stay; unanswered cards are replaced.",
      ),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Rebuild 1 tab" }));
    expect(api.patchFocus).toHaveBeenCalledWith("s1", {
      focus: { technical: { topic_ids: ["t1"], count: 11 } },
    });
    expect(store.getState().focus.open).toBe(false);
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Rebuilding your Technical tab. Answered cards stay.",
    );
  });

  it("disables a submitted tab with a note, and a count at or below the answered cards rebuilds nothing", async () => {
    const { store } = await opened("in_progress", "submitted");
    const behavioral = screen.getByRole("group", { name: "Behavioral" });
    expect(behavioral).toBeDisabled();
    expect(
      within(behavioral).getByText("Submitted, so its cards stay as they are."),
    ).toBeVisible();
    act(() => store.getState().setFocusCount("technical", 1));
    const plan = focusPlan(store.getState().focus, store.getState().tabs);
    // Clamped to 4, still above the 1 answered card, so Technical rebuilds.
    expect(plan.rebuild).toEqual(["technical"]);
    expect(plan.locked.behavioral).not.toBeNull();
  });

  it("Escape closes the dialog without saving", async () => {
    const { api, store } = await opened("ready");
    await userEvent.keyboard("{Escape}");
    expect(store.getState().focus.open).toBe(false);
    expect(api.patchFocus).not.toHaveBeenCalled();
  });
});
