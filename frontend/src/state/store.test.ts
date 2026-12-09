import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Tab } from "../api/types";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { STALL_MS, createAppStore, isStalled } from "./store";

const recording = {
  blob: new Blob(["x"], { type: "audio/webm" }),
  durationSeconds: 12.4,
  contentType: "audio/webm" as const,
};

async function opened(api = fakeApi()) {
  const store = createAppStore(api);
  await store.getState().loadSessions();
  await store.getState().selectSession("s1");
  return { api, store };
}

describe("app store", () => {
  it("loads sessions newest first and loads every tab with audio", async () => {
    const api = fakeApi();
    api.listSessions.mockResolvedValue([
      {
        session_id: "old",
        job_title: "A",
        company: "",
        last_active_at: "2026-01-01T00:00:00Z",
      },
      {
        session_id: "new",
        job_title: "B",
        company: "",
        last_active_at: "2026-02-01T00:00:00Z",
      },
    ]);
    const store = createAppStore(api);
    await store.getState().loadSessions();
    expect(store.getState().sessions.map((s) => s.session_id)).toEqual([
      "new",
      "old",
    ]);
    await store.getState().selectSession("new");
    expect(api.listCards).toHaveBeenCalledTimes(4);
    expect(api.listCards).toHaveBeenCalledWith("new", "technical", {
      includeAudio: true,
    });
    expect(store.getState().tabs.technical.cards).toHaveLength(2);
  });

  it("tab_ready for the open session shows a toast and refetches only that tab", async () => {
    const { api, store } = await opened();
    api.listCards.mockClear();
    store
      .getState()
      .handleEvent({ type: "tab_ready", session_id: "s1", tab: "behavioral" });
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Your Behavioral tab is ready.",
    );
    expect(api.listCards).toHaveBeenCalledWith("s1", "behavioral", {
      includeAudio: true,
    });
    expect(api.listCards).toHaveBeenCalledTimes(1);
  });

  it("tab_ready for another session names it and does not refetch", async () => {
    const { api, store } = await opened();
    store.setState({
      sessions: [
        ...store.getState().sessions,
        {
          session_id: "s9",
          job_title: "SRE",
          company: "Initech",
          last_active_at: "",
        },
      ],
    });
    api.listCards.mockClear();
    store
      .getState()
      .handleEvent({ type: "tab_ready", session_id: "s9", tab: "company" });
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Your Company tab for SRE at Initech is ready.",
    );
    expect(api.listCards).not.toHaveBeenCalled();
  });

  it("Learning submit: asks for a form, uploads, then keeps the card on screen until the result", async () => {
    const { api, store } = await opened();
    const card = store.getState().tabs.technical.cards[0]!;
    await store.getState().submitAnswer(card, recording);
    expect(api.startAnswer).toHaveBeenCalledWith("s1", "c1", {
      content_type: "audio/webm",
      size_bytes: 1,
      duration_seconds: 12,
    });
    expect(api.uploadRecording).toHaveBeenCalled();
    expect(store.getState().pending).toEqual({ c1: "a1" });
    expect(store.getState().recorded.technical).toBe(false);

    store.getState().handleEvent({
      type: "evaluation_ready",
      session_id: "s1",
      card_id: "c1",
      attempt_id: "a1",
      status: "evaluated",
      outcome: "cleared",
      score: 80,
      feedback: "Good",
      criteria_met: ["x"],
      criteria_missed: [],
      follow_up_card: null,
    });
    expect(store.getState().pending).toEqual({});
    expect(store.getState().results.c1?.status).toBe("evaluated");
  });

  it("Grill submit: shows the neutral recorded state and moves on", async () => {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id, tab) =>
          cardsResponse(
            tab,
            tab === "technical"
              ? [makeCard("c1", { hint_available: false })]
              : [],
            "grill",
          ),
        ),
    });
    const { store } = await opened(api);
    expect(store.getState().mode).toBe("grill");
    store.setState({
      viewing: { ...store.getState().viewing, technical: "c1" },
    });
    await store
      .getState()
      .submitAnswer(store.getState().tabs.technical.cards[0]!, recording);
    expect(store.getState().recorded.technical).toBe(true);
    expect(store.getState().viewing.technical).toBeNull();
    store.getState().handleEvent({
      type: "evaluation_ready",
      session_id: "s1",
      card_id: "c1",
      attempt_id: "a1",
      status: "received",
    });
    expect(
      store.getState().toasts.some((t) => t.text.includes("feedback")),
    ).toBe(false);
  });

  it("a failed upload reuses the attempt id on the next try", async () => {
    const api = fakeApi({
      uploadRecording: vi
        .fn()
        .mockRejectedValueOnce(new ApiError(403, "nope"))
        .mockResolvedValue(undefined),
    });
    const { store } = await opened(api);
    const card = store.getState().tabs.technical.cards[0]!;
    await store.getState().submitAnswer(card, recording);
    expect(store.getState().failures.c1).toBe("nope");
    expect(store.getState().pending).toEqual({});
    await store.getState().submitAnswer(card, recording);
    expect(api.startAnswer).toHaveBeenLastCalledWith(
      "s1",
      "c1",
      expect.objectContaining({ attempt_id: "a1" }),
    );
    expect(store.getState().failures.c1).toBeUndefined();
  });

  it("evaluation_failed records the message and clears pending", async () => {
    const { store } = await opened();
    await store
      .getState()
      .submitAnswer(store.getState().tabs.technical.cards[0]!, recording);
    store.getState().handleEvent({
      type: "evaluation_failed",
      session_id: "s1",
      card_id: "c1",
      attempt_id: "a1",
      reason: "empty_transcript",
      message: "We could not hear anything.",
    });
    expect(store.getState().failures.c1).toBe("We could not hear anything.");
    expect(store.getState().pending).toEqual({});
  });

  it("ignores evaluation events for another session", async () => {
    const { store } = await opened();
    store.getState().handleEvent({
      type: "evaluation_failed",
      session_id: "other",
      card_id: "c1",
      attempt_id: "a1",
      reason: "x",
      message: "m",
    });
    expect(store.getState().failures).toEqual({});
  });

  it("hint stores the text and refetches the tab", async () => {
    const { api, store } = await opened();
    api.listCards.mockClear();
    await store
      .getState()
      .requestHint(store.getState().tabs.technical.cards[0]!);
    expect(store.getState().hints.c1).toBe("Think about keys.");
    expect(api.listCards).toHaveBeenCalledWith("s1", "technical", {
      includeAudio: true,
    });
  });

  it("changing the mode patches the session and refetches", async () => {
    const { api, store } = await opened();
    api.listCards.mockClear();
    api.listCards.mockImplementation(async (_id: string, tab: Tab) =>
      cardsResponse(tab, [], "grill"),
    );
    await store.getState().changeMode("grill");
    expect(api.listCards).toHaveBeenCalledTimes(4);
    expect(api.setMode).toHaveBeenCalledWith("s1", "grill");
    expect(store.getState().mode).toBe("grill");
  });

  it("retryTab moves only the started tabs to provisioning", async () => {
    const api = fakeApi();
    api.retryTab.mockResolvedValue({
      session_id: "s1",
      tabs: ["company", "behavioral"],
      status: "provisioning",
    });
    const { store } = await opened(api);
    await store.getState().retryTab("company");
    const { tabs, retrying, retryError } = store.getState();
    expect(api.retryTab).toHaveBeenCalledWith("s1", "company");
    expect(tabs.company.status).toBe("provisioning");
    expect(tabs.behavioral.status).toBe("provisioning");
    expect(tabs.technical.status).toBe("ready");
    expect(retrying.company).toBe(false);
    expect(retryError.company).toBeNull();
  });

  it("retryTab on a 409 says so and reloads that tab", async () => {
    const api = fakeApi();
    api.retryTab.mockRejectedValue(
      new ApiError(409, "only a failed tab can be retried"),
    );
    const { store } = await opened(api);
    api.listCards.mockClear();
    await store.getState().retryTab("technical");
    expect(api.listCards).toHaveBeenCalledWith("s1", "technical", {
      includeAudio: true,
    });
    expect(store.getState().toasts.at(-1)?.text).toMatch(/not failed any more/);
    expect(store.getState().retryError.technical).toBeNull();
    expect(store.getState().retrying.technical).toBe(false);
  });

  it("reads a building tab's progress from the cards route, so a reload shows it", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: Tab) => ({
      ...cardsResponse(tab, [], "learning", "provisioning"),
      progress: {
        percent: 45,
        step: "Writing your questions",
        updated_at: "2026-03-02T00:00:00Z",
      },
    }));
    const { store } = await opened(api);
    expect(store.getState().tabs.behavioral.progress).toEqual({
      percent: 45,
      step: "Writing your questions",
      updated_at: "2026-03-02T00:00:00Z",
    });
  });

  it("drops progress once a tab is ready", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: Tab) => ({
      ...cardsResponse(tab, [makeCard("c1")]),
      progress: { percent: 85, step: "x", updated_at: null },
    }));
    const { store } = await opened(api);
    expect(store.getState().tabs.technical.progress).toBeNull();
  });

  it("tab_progress moves the open session's bar forward only", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: Tab) =>
      cardsResponse(tab, [], "learning", "provisioning"),
    );
    const { store } = await opened(api);
    const send = (percent: number, session_id = "s1") =>
      store.getState().handleEvent({
        type: "tab_progress",
        session_id,
        tab: "company",
        percent,
        step: `step ${percent}`,
      });
    send(45);
    expect(store.getState().tabs.company.progress?.percent).toBe(45);
    expect(store.getState().tabs.company.progress?.updated_at).toBeTruthy();
    send(20);
    expect(store.getState().tabs.company.progress?.step).toBe("step 45");
    send(85, "other");
    expect(store.getState().tabs.company.progress?.percent).toBe(45);
    expect(store.getState().toasts).toHaveLength(0);
  });

  it("tab_progress for a ready tab is ignored", async () => {
    const { store } = await opened();
    store.getState().handleEvent({
      type: "tab_progress",
      session_id: "s1",
      tab: "technical",
      percent: 85,
      step: "Checking your questions",
    });
    expect(store.getState().tabs.technical.progress).toBeNull();
  });

  it("a building tab is stalled only after STALL_MS without movement", () => {
    const base = {
      status: "provisioning" as const,
      difficulty: null,
      streak: 0,
      cards: [],
      loaded: true,
      error: null,
    };
    const at = Date.parse("2026-03-02T00:00:00Z");
    const data = {
      ...base,
      progress: { percent: 20, step: "x", updated_at: "2026-03-02T00:00:00Z" },
    };
    expect(isStalled(data, at + STALL_MS - 1)).toBe(false);
    expect(isStalled(data, at + STALL_MS)).toBe(true);
    expect(isStalled({ ...data, status: "ready" }, at + STALL_MS)).toBe(false);
    expect(isStalled({ ...data, status: "failed" }, at + STALL_MS)).toBe(false);
    expect(isStalled({ ...base, progress: null }, at + STALL_MS)).toBe(false);
    expect(isStalled({ ...data, status: null }, at + STALL_MS)).toBe(true);
  });

  it("retrying a stalled tab restarts its bar, and a 409 says it is still being built", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation(async (_id: string, tab: Tab) =>
      cardsResponse(tab, [], "learning", "provisioning"),
    );
    api.retryTab.mockResolvedValueOnce({
      session_id: "s1",
      tabs: ["technical"],
      status: "provisioning",
    });
    const { store } = await opened(api);
    await store.getState().retryTab("technical");
    expect(store.getState().tabs.technical.progress).toMatchObject({
      percent: 0,
      step: "Getting started",
    });
    api.retryTab.mockRejectedValueOnce(
      new ApiError(409, "only a failed or stalled tab can be retried"),
    );
    await store.getState().retryTab("experience");
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "That tab is still being built. Here is its current state.",
    );
  });

  it("retryTab keeps the error and frees the button on other failures", async () => {
    const api = fakeApi();
    api.retryTab.mockRejectedValue(new ApiError(500, "internal error"));
    const { store } = await opened(api);
    await store.getState().retryTab("technical");
    expect(store.getState().retryError.technical).toBe("internal error");
    expect(store.getState().retrying.technical).toBe(false);
    await store.getState().retryTab("technical");
    expect(api.retryTab).toHaveBeenCalledTimes(2);
  });

  it("switching sessions drops the old session's results", async () => {
    const api = fakeApi();
    const { store } = await opened(api);
    store.setState({
      results: {
        c1: {
          session_id: "s1",
          card_id: "c1",
          attempt_id: "a",
          status: "received",
        },
      },
      hints: { c1: "h" },
    });
    await store.getState().selectSession("s2");
    expect(store.getState().sessionId).toBe("s2");
    expect(api.listCards).toHaveBeenCalledWith("s2", "technical", {
      includeAudio: true,
    });
    expect(store.getState().results).toEqual({});
    expect(store.getState().hints).toEqual({});
  });

  it("reloads a past session's mode, status, level and streak from the cards route", async () => {
    const api = fakeApi();
    api.listCards.mockImplementation((_id: string, tab: Tab) =>
      Promise.resolve({
        ...cardsResponse(tab, [makeCard("c1")], "grill", "in_progress"),
        difficulty: "advanced",
        streak: 1,
      }),
    );
    const { store } = await opened(api);
    const state = store.getState();
    expect(state.mode).toBe("grill");
    expect(state.tabs.technical).toMatchObject({
      status: "in_progress",
      difficulty: "advanced",
      streak: 1,
      loaded: true,
    });
    expect(state.tabs.technical.cards).toHaveLength(1);
  });
});
describe("rename and delete a session", () => {
  const two = [
    {
      session_id: "s1",
      job_title: "Backend Engineer",
      company: "Acme",
      last_active_at: "2026-03-02T00:00:00Z",
    },
    {
      session_id: "s0",
      job_title: "Data Engineer",
      company: "Globex",
      last_active_at: "2026-03-01T00:00:00Z",
    },
  ];
  it("rename sets the title, moves the row to the top and leaves the open session open", async () => {
    const api = fakeApi();
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    await store.getState().renameSession("s0", "  Globex loop ");
    expect(api.renameSession).toHaveBeenCalledWith("s0", "  Globex loop ");
    const [first, second] = store.getState().sessions;
    expect(first).toMatchObject({ session_id: "s0", title: "Globex loop" });
    expect(second!.session_id).toBe("s1");
    expect(store.getState().sessionId).toBe("s1");
  });
  it("rename passes the server's refusal on and changes nothing", async () => {
    const api = fakeApi({
      renameSession: vi
        .fn()
        .mockRejectedValue(
          new ApiError(400, "title can be at most 80 characters"),
        ),
    });
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    await expect(store.getState().renameSession("s0", "x")).rejects.toThrow(
      "title can be at most 80 characters",
    );
    expect(store.getState().sessions.every((s) => !s.title)).toBe(true);
  });
  it("deleting another session removes its row, keeps the open one and confirms with a toast", async () => {
    const api = fakeApi();
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    api.listCards.mockClear();
    await store.getState().deleteSession("s0");
    expect(api.deleteSession).toHaveBeenCalledWith("s0");
    expect(store.getState().sessions.map((s) => s.session_id)).toEqual(["s1"]);
    expect(store.getState().sessionId).toBe("s1");
    expect(api.listCards).not.toHaveBeenCalled();
    expect(store.getState().toasts.at(-1)?.text).toBe(
      "Deleted Data Engineer at Globex.",
    );
  });
  it("deleting the open session opens the next most recent one", async () => {
    const api = fakeApi();
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    await store.getState().deleteSession("s1");
    expect(store.getState().sessions.map((s) => s.session_id)).toEqual(["s0"]);
    expect(store.getState().sessionId).toBe("s0");
    expect(api.listCards).toHaveBeenCalledWith("s0", "technical", {
      includeAudio: true,
    });
  });
  it("deleting the only session leaves none open", async () => {
    const { store } = await opened();
    await store.getState().deleteSession("s1");
    expect(store.getState().sessions).toEqual([]);
    expect(store.getState().sessionId).toBeNull();
    expect(store.getState().sessionsLoaded).toBe(true);
  });
  it("a failed delete changes nothing and lets the caller show the reason", async () => {
    const api = fakeApi({
      deleteSession: vi
        .fn()
        .mockRejectedValue(new ApiError(500, "internal error")),
    });
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    await expect(store.getState().deleteSession("s1")).rejects.toThrow(
      "internal error",
    );
    expect(store.getState().sessions).toHaveLength(2);
    expect(store.getState().sessionId).toBe("s1");
    expect(store.getState().toasts).toEqual([]);
  });
  it("a 404 on delete means it is already gone, so the row goes", async () => {
    const api = fakeApi({
      deleteSession: vi
        .fn()
        .mockRejectedValue(new ApiError(404, "session not found")),
    });
    api.listSessions.mockResolvedValue(two);
    const { store } = await opened(api);
    await store.getState().deleteSession("s0");
    expect(store.getState().sessions.map((s) => s.session_id)).toEqual(["s1"]);
  });
});
