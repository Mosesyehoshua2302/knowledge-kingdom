import { afterEach, describe, expect, it, vi } from "vitest";
import { createNotifier, parseEvent } from "./notifier";

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: unknown }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.closed = true;
    this.onclose?.();
  }
}

afterEach(() => {
  FakeSocket.all = [];
  vi.useRealTimers();
});

const flush = () => new Promise((r) => setTimeout(r, 0));

describe("parseEvent", () => {
  it("accepts focus_ready with a session id and drops it without one", () => {
    expect(
      parseEvent(JSON.stringify({ type: "focus_ready", session_id: "s" })),
    ).toEqual({ type: "focus_ready", session_id: "s" });
    expect(parseEvent(JSON.stringify({ type: "focus_ready" }))).toBeNull();
  });

  it("accepts known events", () => {
    expect(
      parseEvent(
        JSON.stringify({
          type: "tab_ready",
          session_id: "s",
          tab: "technical",
        }),
      ),
    ).toEqual({ type: "tab_ready", session_id: "s", tab: "technical" });
    expect(
      parseEvent(
        JSON.stringify({
          type: "evaluation_failed",
          session_id: "s",
          card_id: "c",
          attempt_id: "a",
          reason: "r",
          message: "m",
        }),
      ),
    ).not.toBeNull();
  });

  it("accepts tab_progress with a tab, a session, a percent and a step", () => {
    const ok = {
      type: "tab_progress",
      session_id: "s",
      tab: "company",
      percent: 45,
      step: "Writing your questions",
    };
    expect(parseEvent(JSON.stringify(ok))).toEqual(ok);
    for (const bad of [
      { ...ok, tab: "results" },
      { ...ok, session_id: undefined },
      { ...ok, percent: "45" },
      { ...ok, percent: 140 },
      { ...ok, percent: -1 },
      { ...ok, step: undefined },
    ])
      expect(parseEvent(JSON.stringify(bad))).toBeNull();
  });

  it("drops unknown or malformed messages", () => {
    expect(parseEvent("not json")).toBeNull();
    expect(parseEvent(JSON.stringify({ type: "something_else" }))).toBeNull();
    expect(
      parseEvent(
        JSON.stringify({ type: "tab_ready", session_id: "s", tab: "results" }),
      ),
    ).toBeNull();
    expect(
      parseEvent(JSON.stringify({ type: "evaluation_ready", card_id: "c" })),
    ).toBeNull();
    expect(parseEvent(42)).toBeNull();
    expect(
      parseEvent(JSON.stringify({ type: "reindex_ready", version: 2 })),
    ).toEqual({ type: "reindex_ready", version: 2 });
    expect(parseEvent(JSON.stringify({ type: "reindex_ready" }))).toBeNull();
  });
});

describe("createNotifier", () => {
  it("passes the token in the query string and forwards events", async () => {
    const onEvent = vi.fn();
    const n = createNotifier({
      url: "wss://x/notifications",
      getToken: async () => "a b",
      onEvent,
      WebSocketImpl: FakeSocket as never,
    });
    n.start();
    await flush();
    const socket = FakeSocket.all[0]!;
    expect(socket.url).toBe("wss://x/notifications?token=a%20b");
    socket.onopen?.();
    socket.onmessage?.({
      data: JSON.stringify({
        type: "tab_ready",
        session_id: "s",
        tab: "company",
      }),
    });
    expect(onEvent).toHaveBeenCalledWith({
      type: "tab_ready",
      session_id: "s",
      tab: "company",
    });
    n.stop();
  });

  it("reconnects after a drop and reports the reconnect", async () => {
    const onReconnect = vi.fn();
    const n = createNotifier({
      url: "wss://x",
      getToken: async () => "t",
      onEvent: vi.fn(),
      onReconnect,
      WebSocketImpl: FakeSocket as never,
      backoff: () => 1,
    });
    n.start();
    await flush();
    FakeSocket.all[0]!.onopen?.();
    expect(onReconnect).not.toHaveBeenCalled();
    FakeSocket.all[0]!.onclose?.();
    await new Promise((r) => setTimeout(r, 10));
    expect(FakeSocket.all).toHaveLength(2);
    FakeSocket.all[1]!.onopen?.();
    expect(onReconnect).toHaveBeenCalledTimes(1);
    n.stop();
  });

  it("stop closes the socket and does not reconnect", async () => {
    const n = createNotifier({
      url: "wss://x",
      getToken: async () => "t",
      onEvent: vi.fn(),
      WebSocketImpl: FakeSocket as never,
      backoff: () => 1,
    });
    n.start();
    await flush();
    n.stop();
    await new Promise((r) => setTimeout(r, 10));
    expect(FakeSocket.all).toHaveLength(1);
    expect(FakeSocket.all[0]!.closed).toBe(true);
  });
});
