// App state. The server is the source of truth: events and submits trigger a refetch of the
// tab's cards, and the store only keeps what the cards route cannot give back (the feedback
// the user just received, hint text, answers on their way).
import { createStore, type StoreApi } from "zustand/vanilla";
import { ApiError, type Api, type JdInput } from "../api/client";
import { sessionLabel } from "./sessionLabel";
import {
  TAB_LABELS,
  TABS,
  type CardView,
  type Difficulty,
  type EvaluationEvent,
  type GradePayload,
  type GradesResponse,
  type GradingCompleteEvent,
  type Mode,
  type ServerEvent,
  type SessionSummary,
  type SubmitTabResponse,
  type Tab,
  type TabProgress,
  type TabStatus,
  type TrendPoint,
} from "../api/types";

export interface TabData {
  status: TabStatus | null;
  /** While the tab is being built. From the cards route and `tab_progress` events. */
  progress: TabProgress | null;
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

/** `stalled`: the run started but no grade arrived by event or poll in time. It may still come. */
export type GradingStatus =
  "idle" | "grading" | "complete" | "failed" | "stalled";

export interface GradingState {
  status: GradingStatus;
  /** The run the screen is waiting for, or the one it shows. */
  gradedAt: string | null;
  grade: GradePayload | null;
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

export const STALLED_MESSAGE =
  "Your grade is taking longer than usual. It may still be on its way. Check again in a minute.";

/** How long to wait for the grading_complete event before polling the grades route, and how often to poll. */
export interface GradeTiming {
  waitMs: number;
  pollMs: number;
  maxPolls: number;
}

// A grade usually lands in under a minute. After 90 seconds without the event, poll every
// 10 seconds for another minute, then stop and let the user check again.
export const DEFAULT_GRADE_TIMING: GradeTiming = {
  waitMs: 90_000,
  pollMs: 10_000,
  maxPolls: 6,
};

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
  /** A newer resume index the open session can switch to. Opens the refresh dialog. */
  refreshOffer: number | null;
  refreshBusy: boolean;
  refreshError: string | null;
  /** The score and feedback of each submitted tab, from POST .../submit. */
  submitted: Record<Tab, SubmitTabResponse | null>;
  /** Tabs whose submit request is in flight. */
  submitting: Record<Tab, boolean>;
  /** Why the last submit did not go through, per tab. */
  submitError: Record<Tab, string | null>;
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
  /** Names a session. Throws the server's message when the title is refused, so the dialog can show it. */
  renameSession(id: string, title: string): Promise<void>;
  /**
   * Deletes a session. Resolves when the server has accepted it (202). If it was the open one, the next
   * most recent session opens, or the onboarding page shows when none is left.
   */
  deleteSession(id: string): Promise<void>;
  requestHint(card: CardView): Promise<void>;
  submitAnswer(card: CardView, recording: Recording): Promise<void>;
  nextCard(tab: Tab, to?: string | null): void;
  startGrading(): Promise<void>;
  /** Read the session's stored grades. Shows the newest unless a newer run is still on its way. */
  loadGrades(): Promise<void>;
  /** Rebuild a failed tab. The tab_ready or tab_failed event finishes it. */
  retryTab(tab: Tab): Promise<void>;
  /** Lock a tab and show its score. It cannot be reopened. */
  submitTab(tab: Tab): Promise<void>;
  /** Open the tab that holds this card and put the card on screen. */
  retryCard(cardId: string, domain: Tab): void;
  clearFocus(): void;
  /** Switch the open session to the newest resume index. Cards already made stay as they are. */
  acceptRefresh(): Promise<void>;
  /** Keep the current index. The offer comes back the next time the session opens. */
  declineRefresh(): void;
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
  progress: null,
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
    refreshOffer: null,
    refreshBusy: false,
    refreshError: null,
    submitted: perTab(() => null),
    submitting: perTab(() => false),
    submitError: perTab(() => null),
  };
}

/** A tab the user can practise in: built, and not submitted. */
export const isPractising = (status: TabStatus | null) =>
  status === "ready" || status === "in_progress" || status === "complete";

/** A card has an answer once the server has settled one (cleared, failed, or answered in Grill). */
export const isAnswered = (card: CardView) =>
  card.status === "cleared" ||
  card.status === "failed" ||
  card.status === "answered" ||
  (card.answers ?? 0) > 0;

/**
 * A tab whose progress has not moved for this long is stalled: the page says so and offers
 * Retry. Matches STALL_SECONDS in services/provisioning/retry.py.
 */
export const STALL_MS = 360_000;

export const isBuilding = (status: TabStatus | null) =>
  status === null || status === "provisioning";

/** True when a tab is being built and its progress has not moved for STALL_MS. */
export function isStalled(data: TabData, now: number = Date.now()): boolean {
  if (!data.loaded || !isBuilding(data.status) || !data.progress) return false;
  const since = Date.parse(data.progress.updated_at ?? "");
  if (Number.isNaN(since)) return false;
  return now - since >= STALL_MS;
}

export function messageOf(
  error: unknown,
  fallback = "Something went wrong. Please try again.",
): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function createAppStore(
  api: Api,
  timing: GradeTiming = DEFAULT_GRADE_TIMING,
): AppStore {
  let toastId = 0;
  let gradeTimer: ReturnType<typeof setTimeout> | null = null;
  const stopWatching = () => {
    if (gradeTimer) clearTimeout(gradeTimer);
    gradeTimer = null;
  };
  /** An attempt whose upload failed can be tried again under the same id. */
  const retryAttempt = new Map<string, string>();
  /** session_id -> the index version the user said no to while the session is open. */
  const declined = new Map<string, number>();

  return createStore<AppState & AppActions>()((set, get) => {
    const sessionIs = (id: string | null) => get().sessionId === id;
    const findTab = (cardId: string): Tab | null =>
      TABS.find((t) => get().tabs[t].cards.some((c) => c.card_id === cardId)) ??
      null;
    const applyGrades = (data: GradesResponse) =>
      set((s) => {
        const g = s.grading;
        const latest = data.grades[0];
        if (!latest) return {};
        const waitingForNewer =
          (g.status === "grading" && !g.gradedAt) ||
          (!!g.gradedAt && latest.graded_at < g.gradedAt);
        if (waitingForNewer) {
          // A newer run is on its way, or it failed. Keep that status and show the last stored grade.
          if (g.status === "complete") return {};
          return { grading: { ...g, grade: latest, trend: data.trend } };
        }
        return {
          grading: {
            status: "complete",
            gradedAt: latest.graded_at,
            grade: latest,
            trend: data.trend,
            message: null,
          },
        };
      });
    // After the wait, poll the grades route in case the event was missed. Stops when the
    // run lands, the session changes or another run starts.
    const watchGrade = (id: string, gradedAt: string) => {
      stopWatching();
      let polls = 0;
      const stillWaiting = () =>
        sessionIs(id) &&
        get().grading.status === "grading" &&
        get().grading.gradedAt === gradedAt;
      const tick = async () => {
        gradeTimer = null;
        if (!stillWaiting()) return;
        await get().loadGrades();
        if (!stillWaiting()) return;
        polls += 1;
        if (polls >= timing.maxPolls) {
          set((s) => ({
            grading: {
              ...s.grading,
              status: "stalled",
              message: STALLED_MESSAGE,
            },
          }));
          return;
        }
        gradeTimer = setTimeout(() => void tick(), timing.pollMs);
      };
      gradeTimer = setTimeout(() => void tick(), timing.waitMs);
    };
    const onGradingComplete = (event: GradingCompleteEvent) => {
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
        stopWatching();
        // The event is a notification. The stored grades are the source of truth.
        void get().loadGrades();
      } else {
        stopWatching();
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
    const offerRefresh = (version: number | null | undefined) => {
      const id = get().sessionId;
      if (!id || !version) return;
      if ((declined.get(id) ?? 0) >= version) return;
      if ((get().refreshOffer ?? 0) >= version) return;
      set({ refreshOffer: version, refreshError: null });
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
        });
        stopWatching();
        // Each open asks again about a refresh the user said no to before (spec 09 Req 5).
        declined.delete(id);
        offerRefresh(
          get().sessions.find((s) => s.session_id === id)
            ?.pending_index_version,
        );
        await Promise.all([get().refreshAll(), get().loadGrades()]);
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
        if (tab === "results") void get().loadGrades();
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
                progress: isBuilding(data.tab_status)
                  ? (data.progress ?? null)
                  : null,
                difficulty: data.difficulty ?? null,
                streak: data.streak ?? 0,
                cards: data.cards,
                loaded: true,
                error: null,
              },
            },
          }));
          offerRefresh(data.pending_index_version);
          // A submitted tab shows its score. Submit is safe to repeat, so a reload reads it from there.
          if (data.tab_status === "submitted" && !get().submitted[tab]) {
            try {
              const out = await api.submitTab(id, tab);
              if (sessionIs(id))
                set((s) => ({ submitted: { ...s.submitted, [tab]: out } }));
            } catch {
              // The cards still show their feedback. The score comes back on the next load.
            }
          }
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

      async renameSession(id, title) {
        const out = await api.renameSession(id, title);
        const stamp = new Date().toISOString();
        set((s) => ({
          sessions: s.sessions
            .map((row) =>
              row.session_id === id
                ? { ...row, title: out.title, last_active_at: stamp }
                : row,
            )
            .sort((a, b) => b.last_active_at.localeCompare(a.last_active_at)),
        }));
      },
      async deleteSession(id) {
        const gone = get().sessions.find((s) => s.session_id === id);
        try {
          await api.deleteSession(id);
        } catch (e) {
          // 404: it is already gone, which is what was asked for.
          if (!(e instanceof ApiError && e.status === 404)) throw e;
        }
        const left = get().sessions.filter((s) => s.session_id !== id);
        if (get().sessionId === id) {
          // Close only the deleted session's view. Everything else the user has stays.
          stopWatching();
          set({
            ...initial(),
            sessions: left,
            sessionsLoaded: true,
            toasts: get().toasts,
          });
          const next = left[0];
          if (next) await get().selectSession(next.session_id);
        } else {
          set({ sessions: left });
        }
        get().pushToast(
          "info",
          `Deleted ${gone ? sessionLabel(gone) : "the session"}.`,
        );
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
        // A new answer replaces the shown outcome. The newest evaluated attempt is the one that counts.
        set((s) => {
          const { [card.card_id]: _old, ...rest } = s.results;
          return { results: rest };
        });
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
          watchGrade(id, started.graded_at);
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

      async loadGrades() {
        const id = get().sessionId;
        if (!id) return;
        try {
          const data = await api.getGrades(id);
          if (!sessionIs(id)) return;
          applyGrades(data);
        } catch {
          // Offline or a server error: keep what is on screen. The poll or the next open tries again.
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
        const wasBuilding = isBuilding(get().tabs[tab].status);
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
                    progress: {
                      percent: 0,
                      step: "Getting started",
                      updated_at: new Date().toISOString(),
                    },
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
              wasBuilding
                ? "That tab is still being built. Here is its current state."
                : "That tab is not failed any more. Here is its current state.",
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

      async submitTab(tab) {
        const id = get().sessionId;
        if (!id || get().submitting[tab]) return;
        set((s) => ({
          submitting: { ...s.submitting, [tab]: true },
          submitError: { ...s.submitError, [tab]: null },
        }));
        try {
          const out = await api.submitTab(id, tab);
          if (!sessionIs(id)) return;
          set((s) => ({
            submitted: { ...s.submitted, [tab]: out },
            submitting: { ...s.submitting, [tab]: false },
            viewing: { ...s.viewing, [tab]: null },
            recorded: { ...s.recorded, [tab]: false },
          }));
          get().pushToast("info", `Your ${TAB_LABELS[tab]} tab is submitted.`);
          await get().refreshTab(tab);
        } catch (e) {
          if (!sessionIs(id)) return;
          set((s) => ({
            submitting: { ...s.submitting, [tab]: false },
            submitError: {
              ...s.submitError,
              [tab]: messageOf(e, "The tab could not be submitted. Please try again."),
            },
          }));
          if (e instanceof ApiError && e.status === 409) await get().refreshTab(tab);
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
      async acceptRefresh() {
        const id = get().sessionId;
        if (!id || get().refreshBusy) return;
        set({ refreshBusy: true, refreshError: null });
        const done = () =>
          set((s) => ({
            refreshOffer: null,
            refreshBusy: false,
            sessions: s.sessions.map((row) => {
              if (row.session_id !== id) return row;
              const { pending_index_version: _gone, ...rest } = row;
              return rest;
            }),
          }));
        try {
          await api.refreshIndex(id);
          if (!sessionIs(id)) return;
          done();
          get().pushToast(
            "info",
            "This session now uses your latest resume. Your cards are unchanged.",
          );
        } catch (e) {
          if (!sessionIs(id)) return;
          if (e instanceof ApiError && e.status === 409) {
            done();
            get().pushToast(
              "info",
              messageOf(e, "This session is already up to date."),
            );
            return;
          }
          set({
            refreshBusy: false,
            refreshError: messageOf(
              e,
              "The session could not be switched. Please try again.",
            ),
          });
        }
      },
      declineRefresh() {
        const id = get().sessionId;
        const version = get().refreshOffer;
        if (id && version) declined.set(id, version);
        set({ refreshOffer: null, refreshBusy: false, refreshError: null });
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
          case "tab_progress": {
            if (!sessionIs(event.session_id)) return;
            set((s) => {
              const data = s.tabs[event.tab];
              const known = data.progress?.percent ?? -1;
              // Ignore a late event for a finished tab, and anything that would move the bar back.
              if (!isBuilding(data.status) || event.percent <= known) return {};
              return {
                tabs: {
                  ...s.tabs,
                  [event.tab]: {
                    ...data,
                    progress: {
                      percent: event.percent,
                      step: event.step,
                      updated_at: new Date().toISOString(),
                    },
                  },
                },
              };
            });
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
            // Ask in the open session. Other sessions keep their index until the user switches them.
            offerRefresh(event.version);
            return;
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
