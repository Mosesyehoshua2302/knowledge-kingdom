import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { createAppStore } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { RefreshDialog } from "./RefreshDialog";

function renderDialog(over: Partial<Parameters<typeof RefreshDialog>[0]> = {}) {
  const props = {
    busy: false,
    error: null,
    onAccept: vi.fn(),
    onDecline: vi.fn(),
    ...over,
  };
  render(
    <>
      <button type="button">Behind</button>
      <RefreshDialog {...props} />
    </>,
  );
  return props;
}

describe("RefreshDialog", () => {
  it("is a labelled modal dialog with focus on the main action", () => {
    renderDialog();
    const dialog = screen.getByRole("dialog", {
      name: "Use your updated resume?",
    });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(
      screen.getByRole("button", { name: "Use updated resume" }),
    ).toHaveFocus();
    expect(
      screen.getByText("Cards you already have stay as they are."),
    ).toBeInTheDocument();
  });

  it("keeps Tab and Shift+Tab inside the dialog", async () => {
    const user = userEvent.setup();
    renderDialog();
    const accept = screen.getByRole("button", { name: "Use updated resume" });
    const later = screen.getByRole("button", { name: "Not now" });
    await user.tab();
    expect(later).toHaveFocus();
    await user.tab();
    expect(accept).toHaveFocus();
    await user.tab({ shift: true });
    expect(later).toHaveFocus();
  });

  it("Escape and Not now decline, the main button accepts", async () => {
    const user = userEvent.setup();
    const props = renderDialog();
    await user.keyboard("{Escape}");
    expect(props.onDecline).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Not now" }));
    expect(props.onDecline).toHaveBeenCalledTimes(2);
    await user.click(
      screen.getByRole("button", { name: "Use updated resume" }),
    );
    expect(props.onAccept).toHaveBeenCalledTimes(1);
  });

  it("shows an error as an alert", () => {
    renderDialog({
      error: "The session could not be switched. Please try again.",
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "could not be switched",
    );
  });
});

async function opened(api = fakeApi()) {
  const store = createAppStore(api);
  await store.getState().loadSessions();
  await store.getState().selectSession("s1");
  return { api, store };
}

describe("refresh offer in the store", () => {
  it("offers on reindex_ready for the open session and accept calls the route", async () => {
    const { api, store } = await opened();
    expect(store.getState().refreshOffer).toBeNull();
    store.getState().handleEvent({ type: "reindex_ready", version: 2 });
    expect(store.getState().refreshOffer).toBe(2);
    await store.getState().acceptRefresh();
    expect(api.refreshIndex).toHaveBeenCalledWith("s1");
    expect(store.getState().refreshOffer).toBeNull();
    expect(store.getState().toasts.at(-1)?.text).toMatch(/latest resume/);
    // Cards on screen are the same ones.
    expect(store.getState().tabs.technical.cards.map((c) => c.card_id)).toEqual(
      ["c1", "c2"],
    );
  });

  it("offers on open when the session list says a refresh is pending", async () => {
    const api = fakeApi();
    api.listSessions.mockResolvedValue([
      {
        session_id: "s1",
        job_title: "A",
        company: "",
        last_active_at: "2026-01-01T00:00:00Z",
        pending_index_version: 3,
      },
    ]);
    const { store } = await opened(api);
    expect(store.getState().refreshOffer).toBe(3);
  });

  it("offers on open when the cards route says a refresh is pending", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: "technical") => ({
      ...cardsResponse(tab, [makeCard("c1")]),
      pending_index_version: 2,
    }));
    const { store } = await opened(api);
    expect(store.getState().refreshOffer).toBe(2);
  });

  it("decline closes without a call and does not ask again for that version", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: "technical") => ({
      ...cardsResponse(tab, []),
      pending_index_version: 2,
    }));
    const { store } = await opened(api);
    store.getState().declineRefresh();
    expect(store.getState().refreshOffer).toBeNull();
    expect(api.refreshIndex).not.toHaveBeenCalled();
    await store.getState().refreshAll();
    expect(store.getState().refreshOffer).toBeNull();
    // Opening the session again asks again.
    await store.getState().selectSession("s1");
    expect(store.getState().refreshOffer).toBe(2);
    store.getState().declineRefresh();
    store.getState().handleEvent({ type: "reindex_ready", version: 3 });
    expect(store.getState().refreshOffer).toBe(3);
  });

  it("a 409 closes the dialog with the plain message", async () => {
    const api = fakeApi({
      refreshIndex: vi
        .fn()
        .mockRejectedValue(
          new ApiError(409, "There's no newer resume index to switch to yet."),
        ),
    });
    const { store } = await opened(api);
    store.getState().handleEvent({ type: "reindex_ready", version: 2 });
    await store.getState().acceptRefresh();
    expect(store.getState().refreshOffer).toBeNull();
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "There's no newer resume index to switch to yet.",
    );
  });

  it("another error keeps the dialog open with the reason", async () => {
    const api = fakeApi({
      refreshIndex: vi
        .fn()
        .mockRejectedValue(new ApiError(500, "internal error")),
    });
    const { store } = await opened(api);
    store.getState().handleEvent({ type: "reindex_ready", version: 2 });
    await store.getState().acceptRefresh();
    expect(store.getState().refreshOffer).toBe(2);
    expect(store.getState().refreshError).toBe("internal error");
  });

  it("no session open means no offer", () => {
    const store = createAppStore(fakeApi());
    store.getState().handleEvent({ type: "reindex_ready", version: 2 });
    expect(store.getState().refreshOffer).toBeNull();
  });
});
