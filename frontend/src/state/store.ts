// App state. The server is the source of truth: events and submits trigger a refetch of the
// tab's cards, and the store only keeps what the cards route cannot give back (the feedback
// the user just received, hint text, answers on their way).
import { createStore, type StoreApi } from "zustand/vanilla";
import { ApiError, type Api, type JdInput } from "../api/client";
import {
  TAB_LABELS,
  TABS,
  type CardView,
  type Difficulty,
  type EvaluationEvent,
  type Grade,
  type GradingCompleteEvent,
  type Mode,
  type ServerEvent,
  type SessionSummary,
  type Tab,
  type TabStatus,
  type TrendPoint,
} from "../api/types";

export interface TabData {
  status: TabStatus | null;
  difficulty: Difficulty | null;
  streak: number;
  cards: CardView[];
  loaded: boolean;
  error: string | null;
}

export interface Toast {
  id: number;
  kind: "info" | "error";
  text: string;
}

export interface Recording {
  blob: Blob;
  durationSeconds: number;
  contentType: "audio/webm" | "audio/wav";
}

export type ActiveTab = Tab | "results";

export type GradingStatus = "idle" | "grading" | "complete" | "failed";

export interface GradingState {
  status: GradingStatus;
  /** The run the screen is waiting for, or the one it shows. */
  gradedAt: string | null;
  grade: Grade | null;
  trend: TrendPoint[];
  message: string | null;
}

const idleGrading = (): GradingState => ({
  status: "idle",
  gradedAt: null,
  grade: null,
  trend: [],
  message: null,
});

// The last complete grade per session lives in sessionStorage. The REST API has no route
// to read grades back, so without it a reload would lose the result. sessionStorage (not
// localStorage) because a grade holds feedback about the user's own answers: it should end
// with the browser tab and never be left behind on a shared computer.
const gradeKey = (sessionId: string) => `ic.grade.${sessionId}`;

interface SavedGrade {
  graded_at: string;
  grade: Grade;
  trend: TrendPoint[];
}

function saveGrade(sessionId: string, saved: SavedGrade) {
  try {
    sessionStorage.setItem(gradeKey(sessionId), JSON.stringify(saved));
  } catch {
    // Storage full or blocked: the grade still shows until the page is reloaded.
  }
}

function loadGrade(sessionId: string): GradingState {
  try {
    const raw = sessionStorage.getItem(gradeKey(sessionId));
    if (!raw) return idleGrading();
    const saved = JSON.parse(raw) as SavedGrade;
    if (!saved?.grade || typeof saved.graded_at !== "string")
      return idleGrading();
    return {
      status: "complete",
      gradedAt: saved.graded_at,
      grade: saved.grade,
      trend: Array.isArray(saved.trend) ? saved.trend : [],
      message: null,
    };
  } catch {
    return idleGrading();
  }
}

export interface AppState {
  sessions: SessionSummary[];
  sessionsLoaded: boolean;
  sessionId: string | null;
  mode: Mode;
  activeTab: ActiveTab;
  tabs: Record<Tab, TabData>;
  /** The card the user is on, per tab. Null means "the first open card". */
  viewing: Record<Tab, string | null>;
  /** card_id -> attempt_id for answers that were sent and not settled yet. */
  pending: Record<string, string>;
  /** card_id -> what came back for the last answer (Learning mode shows it, Grill only acknowledges). */
  results: Record<string, EvaluationEvent>;
  /** card_id -> message from an `evaluation_failed` event or a failed upload. */
  failures: Record<string, string>;
  hints: Record<string, string>;
  /** Grill mode: the neutral "answer recorded" message, per tab. */
  recorded: Record<Tab, boolean>;
  toasts: Toast[];
  /** True while the onboarding page is wanted even though sessions exist. */
  onboarding: boolean;
  error: string | null;
  grading: GradingState;
  /** A card to move keyboard focus to once its tab shows it (Results retry links). */
  focusCard: string | null;
  /** Tabs whose retry request is in flight. */
  retrying: Record<Tab, boolean>;
  /** Why the last retry did not start, per tab. Cleared on the next try. */
  retryError: Record<Tab, string | null>;
}

export interface AppActions {
  loadSessions(): Promise<void>;
  selectSession(id: string): Promise<void>;
  startOnboarding(): void;
  /** Called after a session is created: reload the list and open it. */
  openCreated(sessionId: string): Promise<void>;
  setActiveTab(tab: ActiveTab): void;
  refreshTab(tab: Tab): Promise<void>;
  refreshAll(): Promise<void>;
  changeMode(mode: Mode): Promise<void>;
  requestHint(card: CardView): Promise<void>;
  submitAnswer(card: CardView, recording: Recording): Promise<void>;
  nextCard(tab: Tab, to?: string | null): void;
  startGrading(): Promise<void>;
  /** Rebuild a failed tab. The tab_ready or tab_failed event finishes it. */
  retryTab(tab: Tab): Promise<void>;
  /** Open the tab that holds this card and put the card on screen. */
  retryCard(cardId: string, domain: Tab): void;
  clearFocus(): void;
  handleEvent(event: ServerEvent): void;
  pushToast(kind: Toast["kind"], text: string): void;
  dismissToast(id: number): void;
  createSession(
    jd: JdInput,
    extra?: { jobTitle?: string; company?: string },
  ): Promise<void>;
}

export type AppStore = StoreApi<AppState & AppActions>;

const perTab = <T>(make: () => T): Record<Tab, T> =>
  Object.fromEntries(TABS.map((t) => [t, make()])) as Record<Tab, T>;
const emptyTab = (): TabData => ({
  status: null,
  difficulty: null,
  streak: 0,
  cards: [],
  loaded: false,
  error: null,
});

function initial(): AppState {
  return {
    sessions: [],
    sessionsLoaded: false,
    sessionId: null,
    mode: "learning",
    activeTab: "technical",
    tabs: perTab(emptyTab),
    viewing: perTab(() => null),
    pending: {},
    results: {},
    failures: {},
    hints: {},
    recorded: perTab(() => false),
    toasts: [],
    onboarding: false,
    error: null,
    grading: idleGrading(),
    focusCard: null,
    retrying: perTab(() => false),
    retryError: perTab(() => null),
  };
}

export function messageOf(
  error: unknown,
  fallback = "Something went wrong. Please try again.",
): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function createAppStore(api: Api): AppStore {
  let toastId = 0;
  /** An attempt whose upload failed can be tried again under the same id. */
  const retryAttempt = new Map<string, string>();

  return createStore<AppState & AppActions>()((set, get) => {
    const sessionIs = (id: string | null) => get().sessionId === id;
    const findTab = (cardId: string): Tab | null =>
      TABS.find((t) => get().tabs[t].cards.some((c) => c.card_id === cardId)) ??
      null;
    const onGradingComplete = (event: GradingCompleteEvent) => {
      if (event.status === "complete") {
        saveGrade(event.session_id, {
          graded_at: event.graded_at,
          grade: event.grade,
          trend: event.trend,
        });
      }
      if (!sessionIs(event.session_id)) {
        const found = get().sessions.find(
          (s) => s.session_id === event.session_id,
        );
        const name = found
          ? `${found.job_title}${found.company ? ` at ${found.company}` : ""}`
          : "another session";
        if (event.status === "complete")
          get().pushToast("info", `Your results for ${name} are ready.`);
        return;
      }
      // An older run finishing late must not replace a newer one.
      const current = get().grading.gradedAt;
      if (current && event.graded_at < current) return;
      if (event.status === "complete") {
        set({
          grading: {
            status: "complete",
            gradedAt: event.graded_at,
            grade: event.grade,
            trend: event.trend,
            message: null,
          },
        });
        get().pushToast("info", "Your results are ready.");
      } else {
        set((s) => ({
          grading: {
            ...s.grading,
            status: "failed",
            gradedAt: event.graded_at,
            message: event.message,
          },
        }));
        get().pushToast("error", event.message);
      }
    };
    const dropPending = (cardId: string) =>
      set((s) => {
        const { [cardId]: _gone, ...rest } = s.pending;
        return { pending: rest };
      });

    return {
      ...initial(),

      async loadSessions() {
        try {
          const list = [...(await api.listSessions())].sort((a, b) =>
            b.last_active_at.localeCompare(a.last_active_at),
          );
          set({ sessions: list, sessionsLoaded: true });
        } catch (e) {
          set({
            sessionsLoaded: true,
            error: messageOf(e, "Your sessions could not be loaded."),
          });
        }
      },

      async selectSession(id) {
        set({
          ...initial(),
          sessions: get().sessions,
          sessionsLoaded: true,
          toasts: get().toasts,
          sessionId: id,
          grading: loadGrade(id),
        });
        await get().refreshAll();
      },

      startOnboarding() {
        set({ onboarding: true });
      },

      async openCreated(sessionId) {
        await get().loadSessions();
        set({ onboarding: false });
        await get().selectSession(sessionId);
      },

      async createSession(jd, extra) {
        const created = await api.createSession(jd, extra);
        await get().openCreated(created.session_id);
      },

      setActiveTab(tab) {
        set({ activeTab: tab });
      },

      async refreshTab(tab) {
        const id = get().sessionId;
        if (!id) return;
        try {
          const data = await api.listCards(id, tab, { includeAudio: true });
          if (!sessionIs(id)) return;
          set((s) => ({
            mode: data.mode,
            tabs: {
              ...s.tabs,
              [tab]: {
                status: data.tab_status,
                difficulty: data.difficulty ?? null,
                streak: data.streak ?? 0,
                cards: data.cards,
                loaded: true,
                error: null,
              },
            },
          }));
        } catch (e) {
          if (!sessionIs(id)) return;
          set((s) => ({
            tabs: {
              ...s.tabs,
              [tab]: {
                ...s.tabs[tab],
                loaded: true,
                error: messageOf(e, "This tab could not be loaded."),
              },
            },
          }));
        }
      },

      async refreshAll() {
        await Promise.all(TABS.map((t) => get().refreshTab(t)));
      },

      async changeMode(mode) {
        const id = get().sessionId;
        if (!id || mode === get().mode) return;
        try {
          await api.setMode(id, mode);
          set({ mode, recorded: perTab(() => false) });
          await get().refreshAll();
        } catch (e) {
          get().pushToast(
            "error",
            messageOf(e, "The mode could not be changed."),
          );
        }
      },

      async requestHint(card) {
        const id = get().sessionId;
        if (!id) return;
        try {
          const hint = await api.requestHint(id, card.card_id);
          set((s) => ({ hints: { ...s.hints, [card.card_id]: hint.hint } }));
          await get().refreshTab(card.tab);
        } catch (e) {
          get().pushToast(
            "error",
            messageOf(e, "A hint is not available right now."),
          );
          await get().refreshTab(card.tab);
        }
      },

      async submitAnswer(card, recording) {
        const id = get().sessionId;
        if (!id) return;
        const clearFailure = () =>
          set((s) => {
            const { [card.card_id]: _gone, ...rest } = s.failures;
            return {
              failures: rest,
              recorded: { ...s.recorded, [card.tab]: false },
            };
          });
        clearFailure();
        // Keep this card on screen while it is evaluated, even if a refetch reorders what is open.
        set((s) => ({ viewing: { ...s.viewing, [card.tab]: card.card_id } }));
        const fail = (text: string) =>
          set((s) => ({ failures: { ...s.failures, [card.card_id]: text } }));
        let ticket;
        try {
          ticket = await api.startAnswer(id, card.card_id, {
            content_type: recording.contentType,
            size_bytes: recording.blob.size,
            duration_seconds: Math.max(
              1,
              Math.round(recording.durationSeconds),
            ),
            ...(retryAttempt.has(card.card_id)
              ? { attempt_id: retryAttempt.get(card.card_id) }
              : {}),
          });
        } catch (e) {
          retryAttempt.delete(card.card_id);
          fail(messageOf(e, "Your answer could not be sent."));
          if (e instanceof ApiError && e.status === 409)
            await get().refreshTab(card.tab);
          return;
        }
        set((s) => ({
          pending: { ...s.pending, [card.card_id]: ticket.attempt_id },
        }));
        try {
          await api.uploadRecording(ticket, recording.blob);
        } catch (e) {
          retryAttempt.set(card.card_id, ticket.attempt_id);
          dropPending(card.card_id);
          fail(
            messageOf(
              e,
              "The recording could not be uploaded. Please try again.",
            ),
          );
          return;
        }
        retryAttempt.delete(card.card_id);
        if (get().mode === "grill") {
          // Nothing comes back about the answer. Say it was recorded and move on.
          set((s) => ({
            viewing: { ...s.viewing, [card.tab]: null },
            recorded: { ...s.recorded, [card.tab]: true },
          }));
        }
      },

      nextCard(tab, to = null) {
        set((s) => ({
          viewing: { ...s.viewing, [tab]: to },
          recorded: { ...s.recorded, [tab]: false },
        }));
      },

      async startGrading() {
        const id = get().sessionId;
        if (!id || get().grading.status === "grading") return;
        const previous = get().grading;
        set({ grading: { ...previous, status: "grading", message: null } });
        try {
          const started = await api.grade(id);
          if (!sessionIs(id)) return;
          set((s) => ({
            grading: { ...s.grading, gradedAt: started.graded_at },
          }));
        } catch (e) {
          if (!sessionIs(id)) return;
          set({
            grading: {
              ...previous,
              status: "failed",
              message: messageOf(
                e,
                "Grading could not be started. Please try again.",
              ),
            },
          });
        }
      },

      async retryTab(tab) {
        const id = get().sessionId;
        if (!id || get().retrying[tab]) return;
        const flag = (busy: boolean, error: string | null = null) =>
          set((s) => ({
            retrying: { ...s.retrying, [tab]: busy },
            retryError: { ...s.retryError, [tab]: error },
          }));
        flag(true);
        try {
          const started = await api.retryTab(id, tab);
          if (!sessionIs(id)) return;
          flag(false);
          // Behavioral is rebuilt with Company when it failed too, so show every tab the server started.
          const rebuilt = started.tabs.length > 0 ? started.tabs : [tab];
          set((s) => ({
            tabs: {
              ...s.tabs,
              ...Object.fromEntries(
                rebuilt.map((t) => [
                  t,
                  {
                    ...s.tabs[t],
                    status: "provisioning" as const,
                    error: null,
                  },
                ]),
              ),
            },
          }));
        } catch (e) {
          if (!sessionIs(id)) return;
          if (e instanceof ApiError && e.status === 409) {
            flag(false);
            get().pushToast(
              "info",
              "That tab is not failed any more. Here is its current state.",
            );
            await get().refreshTab(tab);
            return;
          }
          flag(
            false,
            messageOf(e, "The tab could not be retried. Please try again."),
          );
        }
      },

      retryCard(cardId, domain) {
        const tab = findTab(cardId);
        if (!tab) {
          // The card is not in the loaded tab data, so open its tab and let the user pick.
          set({ activeTab: domain, focusCard: null });
          return;
        }
        set((s) => ({
          activeTab: tab,
          viewing: { ...s.viewing, [tab]: cardId },
          recorded: { ...s.recorded, [tab]: false },
          focusCard: cardId,
        }));
      },

      clearFocus() {
        set({ focusCard: null });
      },

      handleEvent(event) {
        const state = get();
        const sessionTitle = (id: string) => {
          const found = state.sessions.find((s) => s.session_id === id);
          return found
            ? `${found.job_title}${found.company ? ` at ${found.company}` : ""}`
            : "another session";
        };
        switch (event.type) {
          case "tab_ready": {
            const label = TAB_LABELS[event.tab];
            if (sessionIs(event.session_id)) {
              get().pushToast("info", `Your ${label} tab is ready.`);
              void get().refreshTab(event.tab);
            } else {
              get().pushToast(
                "info",
                `Your ${label} tab for ${sessionTitle(event.session_id)} is ready.`,
              );
            }
            return;
          }
          case "tab_failed": {
            const label = TAB_LABELS[event.tab];
            get().pushToast("error", `Your ${label} tab could not be built.`);
            if (sessionIs(event.session_id)) void get().refreshTab(event.tab);
            return;
          }
          case "evaluation_ready": {
            if (!sessionIs(event.session_id)) return;
            const tab = findTab(event.card_id);
            dropPending(event.card_id);
            set((s) => ({
              results: {
                ...s.results,
                [event.card_id]: event as EvaluationEvent,
              },
            }));
            if (event.status === "evaluated")
              get().pushToast("info", "Your feedback is ready.");
            if (tab) void get().refreshTab(tab);
            return;
          }
          case "evaluation_failed": {
            if (!sessionIs(event.session_id)) return;
            const tab = findTab(event.card_id);
            dropPending(event.card_id);
            set((s) => ({
              failures: { ...s.failures, [event.card_id]: event.message },
            }));
            get().pushToast("error", event.message);
            if (tab) void get().refreshTab(tab);
            return;
          }
          case "index_failed": {
            get().pushToast(
              "error",
              event.source_type === "resume"
                ? "We could not index your resume. Please upload it again."
                : "We could not index that job description. Please add it again.",
            );
            return;
          }
          case "grading_complete": {
            onGradingComplete(event);
            return;
          }
          case "reindex_ready":
            return; // The refresh prompt belongs to the session history spec.
        }
      },

      pushToast(kind, text) {
        toastId += 1;
        const toast = { id: toastId, kind, text };
        set((s) => ({ toasts: [...s.toasts, toast].slice(-4) }));
      },

      dismissToast(id) {
        set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
      },
    };
  });
}
