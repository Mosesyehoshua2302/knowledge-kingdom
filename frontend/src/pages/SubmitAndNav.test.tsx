import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { CardView, Mode, Tab, TabStatus } from "../api/types";
import { SideNav, tabMarker } from "../components/SideNav";
import { StoreProvider } from "../state/StoreContext";
import { createAppStore, type TabData } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { Practice } from "./Practice";

const evaluation = (cardId: string, score: number, outcome: "cleared" | "failed" = "cleared") => ({
  session_id: "s1",
  card_id: cardId,
  attempt_id: `att-${cardId}`,
  status: "evaluated" as const,
  outcome,
  score,
  feedback: `Feedback on ${cardId}.`,
  criteria_met: [],
  criteria_missed: [],
  follow_up_card: null,
});

async function renderPractice({
  cards,
  mode = "learning",
  status = "in_progress",
  over = {},
}: {
  cards: CardView[];
  mode?: Mode;
  status?: TabStatus;
  over?: Record<string, unknown>;
}) {
  let tabStatus: TabStatus = status;
  const api = fakeApi({
    listCards: vi.fn().mockImplementation(async (_id: string, tab: Tab) =>
      cardsResponse(tab, tab === "technical" ? cards : [], mode, tab === "technical" ? tabStatus : "ready"),
    ),
    ...over,
  });
  const store = createAppStore(api);
  await store.getState().selectSession("s1");
  render(
    <StoreProvider store={store}>
      <Practice tab="technical" />
    </StoreProvider>,
  );
  return { api, store, lock: () => (tabStatus = "submitted") };
}

describe("Record again", () => {
  it("is offered on an answered card and opens the recorder", async () => {
    const cleared = makeCard("c1", { status: "cleared", answers: 1, evaluation: evaluation("c1", 80) });
    await renderPractice({ cards: [cleared, makeCard("c2")] });
    await userEvent.click(screen.getByRole("button", { name: /Question c1/ }));
    expect(screen.getByRole("region", { name: "Feedback" })).toHaveTextContent("Score 80");
    await userEvent.click(screen.getByRole("button", { name: "Record again" }));
    expect(screen.getByRole("button", { name: "Start recording" })).toBeEnabled();
    expect(screen.getByText(/newest answer is the one that counts/)).toBeInTheDocument();
  });

  it("shows in the card list that a card was answered more than once", async () => {
    const twice = makeCard("c1", { status: "failed", answers: 2, evaluation: evaluation("c1", 30, "failed") });
    await renderPractice({ cards: [twice, makeCard("c2")] });
    const list = screen.getByRole("region", { name: "Questions in this tab" });
    expect(within(list).getByText(/Answered 2 times/)).toBeInTheDocument();
  });

  it("is not offered on a card whose follow-up is waiting", async () => {
    const parent = makeCard("c1", { status: "in_progress", answers: 1 });
    const follow = makeCard("c1-f1", { parent_card_id: "c1" });
    await renderPractice({ cards: [parent, follow] });
    await userEvent.click(screen.getByRole("button", { name: /Question c1\?/ }));
    expect(screen.queryByRole("button", { name: "Record again" })).toBeNull();
    expect(screen.getByText(/Answer the follow-up to carry on/)).toBeInTheDocument();
  });
});

describe("Submit a tab", () => {
  it("is disabled until a card is answered", async () => {
    await renderPractice({ cards: [makeCard("c1"), makeCard("c2")], status: "ready" });
    expect(screen.getByRole("button", { name: "Submit Technical" })).toBeDisabled();
    expect(screen.getByText("Answer at least one card to submit.")).toBeInTheDocument();
  });

  it("asks first, with the answered and skipped counts and that the tab cannot be reopened", async () => {
    const cards = [makeCard("c1", { status: "cleared", answers: 1 }), makeCard("c2"), makeCard("c3")];
    const { api } = await renderPractice({ cards });
    await userEvent.click(screen.getByRole("button", { name: "Submit Technical" }));
    const dialog = screen.getByRole("dialog", { name: "Submit the Technical tab?" });
    expect(dialog).toHaveTextContent("You answered 1 card and skipped 2 cards");
    expect(dialog).toHaveTextContent("cannot reopen this tab");
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.submitTab).not.toHaveBeenCalled();
  });

  it("locks the tab and shows its score after confirming", async () => {
    const cards = [makeCard("c1", { status: "cleared", answers: 1 }), makeCard("c2")];
    const { api, lock } = await renderPractice({ cards });
    api.submitTab.mockImplementation(async () => {
      lock();
      return { session_id: "s1", tab: "technical", score: 76, answered: 1, skipped: 1, feedback: [] };
    });
    await userEvent.click(screen.getByRole("button", { name: "Submit Technical" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Submit Technical" }));
    expect(api.submitTab).toHaveBeenCalledWith("s1", "technical");
    expect(await screen.findByText("76")).toBeInTheDocument();
    expect(screen.getByText(/1 answered · 1 skipped · Submitted/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit Technical" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Record again" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Start recording" })).toBeNull();
    expect(screen.queryByRole("button", { name: /hint/i })).toBeNull();
  });

  it("shows a 409 in the dialog and keeps the tab open", async () => {
    const cards = [makeCard("c1", { status: "cleared", answers: 1 })];
    const { api } = await renderPractice({
      cards,
      over: { submitTab: vi.fn().mockRejectedValue(new ApiError(409, "answer at least one card before you submit this tab")) },
    });
    await userEvent.click(screen.getByRole("button", { name: "Submit Technical" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Submit Technical" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("answer at least one card");
    expect(api.submitTab).toHaveBeenCalledTimes(1);
  });

  it("in Grill mode shows the held feedback only once the tab is submitted", async () => {
    const answered = makeCard("c1", { status: "answered", answers: 1, hint_available: false });
    const { api, lock } = await renderPractice({ cards: [answered, makeCard("c2")], mode: "grill" });
    expect(screen.queryByText("Feedback on c1.")).toBeNull();
    api.submitTab.mockImplementation(async () => {
      lock();
      return {
        session_id: "s1",
        tab: "technical",
        score: 85,
        answered: 1,
        skipped: 1,
        feedback: [
          {
            card_id: "c1",
            difficulty: "intermediate",
            hint_used: false,
            outcome: "cleared",
            score: 85,
            feedback: "Feedback on c1.",
            criteria_met: [],
            criteria_missed: [],
          },
        ],
      };
    });
    await userEvent.click(screen.getByRole("button", { name: "Submit Technical" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Submit Technical" }));
    expect(await screen.findByText("Your held feedback")).toBeInTheDocument();
    expect(screen.getByText("Feedback on c1.")).toBeInTheDocument();
  });

  it("reads the score of an already submitted tab back from the repeatable submit", async () => {
    const cards = [makeCard("c1", { status: "cleared", answers: 1, hint_available: false })];
    const { api } = await renderPractice({ cards, status: "submitted" });
    expect(api.submitTab).toHaveBeenCalledWith("s1", "technical");
    expect(await screen.findByText("70")).toBeInTheDocument();
  });

  it("offers the readiness report once all four tabs are submitted", async () => {
    const api = fakeApi({
      listCards: vi.fn().mockImplementation(async (_id: string, tab: Tab) =>
        cardsResponse(tab, [makeCard(`${tab}-1`, { tab, card_type: tab, status: "cleared", answers: 1 })], "learning", "submitted"),
      ),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    render(
      <StoreProvider store={store}>
        <Practice tab="technical" />
      </StoreProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Get your readiness report" }));
    expect(store.getState().activeTab).toBe("results");
    expect(api.grade).toHaveBeenCalledWith("s1");
  });
});

describe("tab status markers", () => {
  const data = (over: Partial<TabData>): TabData => ({
    status: "ready",
    progress: null,
    difficulty: null,
    streak: 0,
    cards: [],
    loaded: true,
    error: null,
    ...over,
  });
  it.each([
    [data({ status: "provisioning", progress: { percent: 45, step: "x", updated_at: null } }), "45%"],
    [data({ cards: [makeCard("a")] }), "Ready"],
    [data({ status: "in_progress", cards: [makeCard("a", { status: "cleared" }), makeCard("b")] }), "1/2 answered"],
    [data({ status: "submitted" }), "Submitted"],
    [data({ status: "failed" }), "Failed"],
  ])("shows the right marker", (tab, text) => {
    expect(tabMarker(tab).text).toBe(text);
  });
});

describe("SideNav", () => {
  const original = window.matchMedia;
  afterEach(() => {
    window.matchMedia = original;
  });
  function setPhone(phone: boolean) {
    window.matchMedia = ((query: string) => ({
      matches: phone,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    })) as never;
  }
  async function renderNav() {
    const store = createAppStore(fakeApi());
    await store.getState().selectSession("s1");
    const onTab = vi.fn();
    render(
      <StoreProvider store={store}>
        <SideNav
          email="me@example.com"
          mode="learning"
          hasSession
          view="practice"
          onMode={vi.fn()}
          onSettings={vi.fn()}
          onSignOut={vi.fn()}
          onTab={onTab}
        />
      </StoreProvider>,
    );
    return { store, onTab };
  }

  it("is a vertical tab list with the current tab selected and arrow keys to move", async () => {
    setPhone(false);
    const { store } = await renderNav();
    const list = screen.getByRole("tablist", { name: "Interview areas" });
    expect(list).toHaveAttribute("aria-orientation", "vertical");
    const tabs = within(list).getAllByRole("tab");
    expect(tabs.map((t) => t.textContent?.split(",")[0])).toEqual([
      expect.stringMatching(/^Technical/),
      expect.stringMatching(/^Behavioral/),
      expect.stringMatching(/^Experience/),
      expect.stringMatching(/^Company/),
      "Results",
    ]);
    const technical = screen.getByRole("tab", { name: /Technical/ });
    expect(technical).toHaveAttribute("aria-selected", "true");
    expect(technical).toHaveAttribute("tabindex", "0");
    technical.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("tab", { name: /Behavioral/ })).toHaveFocus();
    expect(store.getState().activeTab).toBe("behavioral");
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Results" })).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(technical).toHaveFocus();
    expect(screen.getByText("me@example.com")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Mode" })).toBeInTheDocument();
  });

  it("on a phone opens as a drawer that traps focus and closes on Escape", async () => {
    setPhone(true);
    const { onTab } = await renderNav();
    expect(screen.queryByRole("dialog")).toBeNull();
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(menu);
    const drawer = screen.getByRole("dialog", { name: "Session navigation" });
    expect(drawer).toHaveAttribute("aria-modal", "true");
    expect(drawer).toContainElement(document.activeElement as HTMLElement);
    // Tab past the last control comes back to the first.
    for (let i = 0; i < 12; i++) await userEvent.tab();
    expect(drawer).toContainElement(document.activeElement as HTMLElement);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(menu).toHaveFocus();
    // Picking a tab closes the drawer too.
    await userEvent.click(menu);
    await act(async () => {
      await userEvent.click(screen.getByRole("tab", { name: /Company/ }));
    });
    expect(onTab).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
