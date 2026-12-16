import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { FocusResponse, Tab } from "../api/types";
import { ChangeFocusDialog } from "../components/ChangeFocusDialog";
import { SideNav } from "../components/SideNav";
import { StoreProvider, useApp } from "../state/StoreContext";
import { createAppStore } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { Practice } from "./Practice";

const focus = (selected: FocusResponse["selected"]): FocusResponse => ({
  status: "chosen",
  topics: {
    technical: [
      { topic_id: "t1", label: "Kafka", kind: "gap", critical: true },
      { topic_id: "t2", label: "Lambda", kind: "gap", critical: false },
      { topic_id: "t3", label: "SQL tuning", kind: "gap", critical: false },
    ],
    behavioral: [],
    experience: [],
  },
  selected,
  counts: { technical: 10, behavioral: 10, experience: 10 },
  defaults: { count: 10, min: 4, max: 24 },
});

function Harness({ tab }: { tab: Tab }) {
  const open = useApp((s) => s.focus.open && s.focus.mode === "change");
  return (
    <>
      <Practice tab={tab} />
      {open ? <ChangeFocusDialog /> : null}
    </>
  );
}

async function renderTab(tab: Tab, selected: FocusResponse["selected"]) {
  const api = fakeApi({
    listCards: vi
      .fn()
      .mockImplementation(async (_id: string, t: Tab) =>
        cardsResponse(
          t,
          [makeCard("c1"), makeCard("c2"), makeCard("c3")],
          "learning",
          "ready",
        ),
      ),
    getFocus: vi.fn().mockResolvedValue(focus(selected)),
  });
  const store = createAppStore(api);
  await store.getState().selectSession("s1");
  render(
    <StoreProvider store={store}>
      <Harness tab={tab} />
    </StoreProvider>,
  );
  return { api, store };
}

describe("focus strip", () => {
  it("lists the picked topics as tags in a labelled group", async () => {
    await renderTab("technical", { technical: ["t1", "t2"] });
    const strip = screen.getByRole("group", { name: /Focus for Technical/ });
    const tags = within(strip).getAllByRole("listitem");
    expect(tags.map((t) => t.textContent)).toEqual(["Kafka", "Lambda"]);
    expect(tags[0]?.firstElementChild).toHaveClass("tag", "tag-technical");
    expect(
      within(strip).getByRole("button", { name: "Edit focus" }),
    ).toBeVisible();
  });

  it("says Whole job description when no topics were picked", async () => {
    await renderTab("technical", {});
    const strip = screen.getByRole("group", { name: /Focus for Technical/ });
    expect(within(strip).getByText("Whole job description")).toBeVisible();
    expect(within(strip).queryByRole("listitem")).toBeNull();
  });

  it("opens Change focus from Edit focus", async () => {
    await renderTab("technical", { technical: ["t1"] });
    await userEvent.click(screen.getByRole("button", { name: "Edit focus" }));
    expect(
      await screen.findByRole("dialog", { name: "Change focus" }),
    ).toBeVisible();
  });

  it("gives Company a quiet line and no Edit focus", async () => {
    await renderTab("company", {});
    expect(screen.getByText("This tab covers the company.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit focus" })).toBeNull();
  });

  it("shows nothing until the saved focus has been read", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id: string, t: Tab) =>
          cardsResponse(t, [makeCard("c1")], "learning", "ready"),
        ),
      getFocus: vi.fn().mockRejectedValue(new Error("down")),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    render(
      <StoreProvider store={store}>
        <Practice tab="technical" />
      </StoreProvider>,
    );
    expect(screen.queryByRole("group", { name: /Focus for/ })).toBeNull();
  });
});

describe("wording", () => {
  it("names the list Questions in this tab and shows the answered marker", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id: string, t: Tab) =>
          cardsResponse(
            t,
            [
              makeCard("c1", { status: "cleared", answers: 1 }),
              makeCard("c2"),
              makeCard("c3"),
            ],
            "learning",
            "in_progress",
          ),
        ),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    render(
      <StoreProvider store={store}>
        <SideNav
          email="a@b.c"
          mode="learning"
          hasSession
          view="practice"
          onMode={() => {}}
          onSettings={() => {}}
          onSignOut={() => {}}
          onTab={() => {}}
        />
        <Practice tab="technical" />
      </StoreProvider>,
    );
    expect(
      screen.getByRole("region", { name: "Questions in this tab" }),
    ).toBeVisible();
    const tab = screen.getByRole("tab", { name: /Technical/ });
    expect(tab).toHaveTextContent("1/3 answered");
    expect(tab).toHaveTextContent("in progress, 1 of 3 answered");
  });

  it("labels the stepper Questions in this tab and explains the spread", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id: string, t: Tab) =>
          cardsResponse(
            t,
            [],
            "learning",
            t === "company" ? "provisioning" : "awaiting_focus",
          ),
        ),
      getFocus: vi
        .fn()
        .mockResolvedValue({ ...focus({}), status: "awaiting_focus" }),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    render(
      <StoreProvider store={store}>
        <Practice tab="technical" />
      </StoreProvider>,
    );
    expect(await screen.findAllByText("Questions in this tab")).toHaveLength(3);
    expect(
      screen.getByText("Questions are spread across the topics you pick."),
    ).toBeVisible();
  });
});

describe("two-column layout", () => {
  it("puts the card before the question list in the source, so reading order is card then list", async () => {
    await renderTab("technical", {});
    const body = document.querySelector(".practice-body")!;
    const first = body.children[0]!;
    const second = body.children[1]!;
    expect(first).toHaveClass("stage");
    expect(first.querySelector("article.card")).not.toBeNull();
    expect(second.querySelector(".card-list")).not.toBeNull();
  });

  it("splits into two columns from 64rem and stays one column below it", () => {
    const css = readFileSync(resolve(__dirname, "../styles.css"), "utf8");
    const wide = css.match(/@media \(min-width: 64rem\) \{([\s\S]*?)\n\}\n/);
    expect(wide).not.toBeNull();
    const block = wide![1];
    expect(block).toMatch(/\.practice-body \{[^}]*display: grid/);
    // The card takes up to 46rem; the list gets the rest, between 20 and 34rem.
    expect(block).toMatch(
      /grid-template-columns:\s*minmax\(0, 46rem\)\s*clamp\(20rem, calc\(100% - 46rem - var\(--list-gap\)\), 34rem\)/,
    );
    expect(block).toMatch(/\.practice-body \.recede \{[^}]*position: sticky/);
    expect(block).toMatch(/\.practice-body \.card-list-rows \{[^}]*overflow-y: auto/);
    // Outside that media query the body is never a grid, so narrow screens stack.
    const outside = css.replace(wide![0], "");
    expect(outside).not.toMatch(/\.practice-body \{[^}]*display: grid/);
  });
});

describe("question list", () => {
  it("counts answered questions and the card says N of M answered", async () => {
    await renderTab("technical", {});
    const region = screen.getByRole("region", { name: "Questions in this tab" });
    expect(region).toHaveTextContent("0 of 3 answered");
    expect(screen.getByText("0 of 3 answered", { selector: ".progress-text" })).toBeVisible();
  });
  it("marks the picked card current and moves focus to its question", async () => {
    await renderTab("technical", {});
    const region = screen.getByRole("region", { name: "Questions in this tab" });
    const rows = within(region).getAllByRole("listitem");
    await userEvent.click(within(rows[1]!).getByRole("button"));
    expect(rows[1]!.querySelector('[aria-current="true"]')).not.toBeNull();
    expect(document.querySelector("#card-prompt")).toHaveTextContent("Question c2?");
    expect(document.activeElement).toBe(document.querySelector("#card-prompt"));
  });
});
describe("saved focus after the first pick", () => {
  it("holds the picked topics once Start releases the build", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id: string, t: Tab) =>
          cardsResponse(t, [], "learning", "awaiting_focus"),
        ),
      getFocus: vi
        .fn()
        .mockResolvedValue({ ...focus({}), status: "awaiting_focus" }),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    store.getState().toggleFocusTopic("technical", "t1");
    await store.getState().startFocus();
    expect(store.getState().focus.saved.technical.topic_ids).toEqual(["t1"]);
  });
});
