// WebSocket client for /notifications. The Cognito token goes in the `token` query
// parameter, which is what the $connect authorizer reads. The socket reconnects with
// backoff, and each reconnect tells the app so it can refetch what it missed.
import { isTab, type ServerEvent } from "../api/types";

export type ConnectionState = "connecting" | "open" | "closed";

export interface NotifierOptions {
  url: string;
  getToken: () => Promise<string>;
  onEvent: (event: ServerEvent) => void;
  onState?: (state: ConnectionState) => void;
  /** Called when the socket opens again after a drop. */
  onReconnect?: () => void;
  WebSocketImpl?: typeof WebSocket;
  /** Delay in ms before reconnect attempt n (1-based). */
  backoff?: (attempt: number) => number;
}

export interface Notifier {
  start(): void;
  stop(): void;
}

const KNOWN = new Set([
  "tab_ready",
  "tab_failed",
  "tab_progress",
  "focus_ready",
  "evaluation_ready",
  "evaluation_failed",
  "reindex_ready",
  "index_failed",
  "grading_complete",
]);

function isGradingComplete(event: Record<string, unknown>): boolean {
  if (
    typeof event.session_id !== "string" ||
    typeof event.graded_at !== "string"
  )
    return false;
  if (event.status === "failed") return typeof event.message === "string";
  if (event.status !== "complete") return false;
  const grade = event.grade as Record<string, unknown> | null | undefined;
  return (
    !!grade &&
    typeof grade === "object" &&
    typeof grade.domain_scores === "object" &&
    grade.domain_scores !== null &&
    typeof grade.improvement_plan === "object" &&
    grade.improvement_plan !== null &&
    Array.isArray(grade.deferred_feedback) &&
    Array.isArray(event.trend)
  );
}

/** Accepts a raw message and returns an event the app knows how to handle, or null. */
export function parseEvent(data: unknown): ServerEvent | null {
  if (typeof data !== "string") return null;
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    return null;
  }
  if (!value || typeof value !== "object") return null;
  const event = value as {
    type?: unknown;
    tab?: unknown;
    session_id?: unknown;
    card_id?: unknown;
  };
  if (typeof event.type !== "string" || !KNOWN.has(event.type)) return null;
  if (
    event.type === "grading_complete" &&
    !isGradingComplete(value as Record<string, unknown>)
  )
    return null;
  if (
    (event.type === "tab_ready" || event.type === "tab_failed") &&
    (!isTab(event.tab) || typeof event.session_id !== "string")
  )
    return null;
  if (event.type === "tab_progress") {
    const { percent, step } = value as { percent?: unknown; step?: unknown };
    if (
      !isTab(event.tab) ||
      typeof event.session_id !== "string" ||
      typeof percent !== "number" ||
      !Number.isFinite(percent) ||
      percent < 0 ||
      percent > 100 ||
      typeof step !== "string"
    )
      return null;
  }
  if (
    (event.type === "evaluation_ready" || event.type === "evaluation_failed") &&
    (typeof event.session_id !== "string" || typeof event.card_id !== "string")
  ) {
    return null;
  }
  if (event.type === "focus_ready" && typeof event.session_id !== "string")
    return null;
  if (
    event.type === "reindex_ready" &&
    typeof (value as { version?: unknown }).version !== "number"
  )
    return null;
  return value as ServerEvent;
}

export function createNotifier(opts: NotifierOptions): Notifier {
  const Impl = opts.WebSocketImpl ?? WebSocket;
  const backoff =
    opts.backoff ?? ((n: number) => Math.min(30_000, 1000 * 2 ** (n - 1)));
  let socket: WebSocket | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let attempts = 0;
  let stopped = true;
  let hadOpen = false;

  async function connect() {
    if (stopped) return;
    opts.onState?.("connecting");
    let token: string;
    try {
      token = await opts.getToken();
    } catch {
      schedule();
      return;
    }
    if (stopped) return;
    const ws = new Impl(`${opts.url}?token=${encodeURIComponent(token)}`);
    socket = ws;
    ws.onopen = () => {
      attempts = 0;
      opts.onState?.("open");
      if (hadOpen) opts.onReconnect?.();
      hadOpen = true;
    };
    ws.onmessage = (message) => {
      const event = parseEvent(message.data);
      if (event) opts.onEvent(event);
    };
    ws.onclose = () => {
      if (socket === ws) socket = null;
      opts.onState?.("closed");
      schedule();
    };
    ws.onerror = () => ws.close();
  }

  function schedule() {
    if (stopped) return;
    attempts += 1;
    timer = setTimeout(() => void connect(), backoff(attempts));
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      void connect();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
      const ws = socket;
      socket = null;
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    },
  };
}
