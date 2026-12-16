// A small in-memory copy of the API in tech.md 2.4, shaped like services/voice/views.py.
// It never sends the answer key and it applies the Grill rules the way the real response builder does.
import { delay, http, HttpResponse, ws } from "msw";
import type {
  CardView,
  CardStatus,
  EvaluationEvent,
  Grade,
  GradePayload,
  Mode,
  ServerEvent,
  SubmitTabResponse,
  Tab,
  TabProgress,
  TabStatus,
  TrendPoint,
} from "../api/types";
import { FOCUS_TABS, TABS, isFocusTab, isTab } from "../api/types";
import type { FocusPick, FocusTab } from "../api/types";
import {
  FIXTURE_CARDS,
  FIXTURE_FOCUS_TOPICS,
  FIXTURE_GRADES,
  FIXTURE_SESSIONS,
  FOCUS_SESSION,
  FOLLOW_UP,
  NULL_GRADE,
  type FixtureCard,
  type FixtureSession,
} from "./fixtures";

export const API = "https://api.mock.local/v1";
export const SOCKET = "wss://ws.mock.local/notifications";
export const UPLOAD = "https://uploads.mock.local/audio";
export const AUDIO = "https://audio.mock.local";

type Outcome = "cleared" | "failed" | "follow_up" | "error";

interface StoredCard extends FixtureCard {
  tab: Tab;
  status: "not_started" | "in_progress" | "cleared" | "failed";
  hint_used: boolean;
}

/** An evaluated answer, like an applied attempt. The newest one per card counts. */
interface StoredEvaluation {
  attempt_id: string;
  outcome: "cleared" | "failed" | "follow_up";
  score: number;
  feedback: string;
  criteria_met: string[];
  criteria_missed: string[];
}

const WEIGHTS = { basic: 1, intermediate: 2, advanced: 3 } as const;

interface MockSession extends FixtureSession {
  /** Like SessionState.tab_progress: only for tabs being built. */
  progress: Partial<Record<Tab, TabProgress>>;
  cards: StoredCard[];
  attempts: Record<string, string>;
  /** card_id -> evaluated answers, oldest first. */
  evaluations: Record<string, StoredEvaluation[]>;
  index_version: number;
  pending_index_version?: number;
  /** Like SessionState.focus. Missing means the defaults. */
  focus?: Record<FocusTab, FocusPick>;
  focusChosen: boolean;
  /** Like focus_task_token being stored: the build waits and can be released. */
  focusToken: boolean;
}

const FOCUS_MIN = 4;
const FOCUS_MAX = 24;
const FOCUS_DEFAULT = 10;
const defaultFocus = (): Record<FocusTab, FocusPick> => ({
  technical: { topic_ids: [], count: FOCUS_DEFAULT },
  behavioral: { topic_ids: [], count: FOCUS_DEFAULT },
  experience: { topic_ids: [], count: FOCUS_DEFAULT },
});

const OPEN = ["not_started", "in_progress"];

function seedCards(status: Record<Tab, TabStatus | null>): StoredCard[] {
  return TABS.filter((t) => status[t] === "ready").flatMap((t) =>
    FIXTURE_CARDS[t].map((c) => ({
      ...c,
      tab: t,
      status: "not_started" as const,
      hint_used: false,
    })),
  );
}

// The stages ProvisionSession reports (services/provisioning/progress.py).
const STAGES: [number, string][] = [
  [20, "Planning your questions"],
  [45, "Writing your questions"],
  [85, "Checking your questions"],
];
/** Same as STALL_MS in the store and STALL_SECONDS on the server. */
const STALL_MS = 360_000;
const building = (status: TabStatus | null) =>
  status === null || status === "provisioning";
const nowIso = () => new Date().toISOString();

const FEEDBACK_CHARS = 300;
const GRADES_KEY = "ic.mock.grades";

type StoredGrade = GradePayload & { graded_at: string };

function readSavedGrades(): { stored: StoredGrade[]; trend: TrendPoint[] } {
  try {
    const raw = globalThis.sessionStorage?.getItem(GRADES_KEY);
    const data = raw ? JSON.parse(raw) : null;
    if (Array.isArray(data?.stored) && Array.isArray(data?.trend)) return data;
  } catch {
    // Bad or missing data: start empty.
  }
  return { stored: [], trend: [] };
}

export function createMockServer(scenario: string = "ready") {
  const sessions: MockSession[] =
    scenario === "empty"
      ? []
      : [
          ...(scenario.startsWith("focus") ? [FOCUS_SESSION] : []),
          ...FIXTURE_SESSIONS,
        ].map((s) => ({
          ...s,
          tab_status: { ...s.tab_status },
          // Tabs still being built start a little way in, and fresh, so they are not stalled.
          progress: Object.fromEntries(
            TABS.filter((t) => building(s.tab_status[t])).map((t) => [
              t,
              {
                percent: 20,
                step: "Planning your questions",
                updated_at: nowIso(),
              },
            ]),
          ),
          cards: seedCards(s.tab_status),
          attempts: {},
          evaluations: {},
          index_version: 1,
          focusChosen: s.session_id !== FOCUS_SESSION.session_id,
          // `focus-pending`: the topics are still loading until the test calls focusReady.
          focusToken:
            s.session_id === FOCUS_SESSION.session_id &&
            scenario !== "focus-pending",
        }));
  /** The newest ready resume index, like UserProfile.indexed_version. */
  let latestIndex = 1;
  let nextOutcome: Outcome = "cleared";
  let nextGrade: "ok" | "fail" = "ok";
  /** What the next retry request gets: started, "not failed any more" (409) or a server error. */
  let nextRetry: "ok" | "conflict" | "error" = "ok";
  /** What the next focus PATCH gets after validation. */
  let nextFocus: "ok" | "error" = "ok";
  /** When set, the next grade is stored but its event is never sent, like a dropped socket. */
  let dropGradeEvent = false;
  // The user's GradingHistory, oldest first. Kept in sessionStorage so it survives a page
  // reload in the mock build, the way the real table does.
  const saved = readSavedGrades();
  const stored: StoredGrade[] = saved.stored;
  /** Every grade this mock has given, oldest first, like the user's GradingHistory. */
  const trend: TrendPoint[] = saved.trend;
  const saveGrades = () => {
    try {
      sessionStorage.setItem(GRADES_KEY, JSON.stringify({ stored, trend }));
    } catch {
      // No storage (tests in Node): grades last as long as this mock does.
    }
  };
  /** Session ids the mock has deleted, oldest first. */
  const deletedSessions: string[] = [];
  /** Milliseconds a delete request waits before answering, to show the pending state. */
  let deleteDelayMs = 0;
  let nextDelete: "ok" | "error" = "ok";
  let counter = 0;
  let resumeUploaded = false;
  let profileDeleted = false;

  const link = ws.link(SOCKET);
  const emit = (event: ServerEvent) => link.broadcast(JSON.stringify(event));

  const find = (id: string | readonly string[] | undefined) =>
    sessions.find((s) => s.session_id === id);

  function cardView(
    card: StoredCard,
    mode: Mode,
    withAudio: boolean,
    session?: MockSession,
  ): CardView & { prompt_audio_url?: string } {
    const submitted = session?.tab_status[card.tab] === "submitted";
    let status: CardStatus = card.status;
    if (
      mode !== "learning" &&
      !submitted &&
      (status === "cleared" || status === "failed")
    )
      status = "answered";
    const view: CardView & { prompt_audio_url?: string } = {
      card_id: card.card_id,
      card_type: card.card_type,
      tab: card.tab,
      difficulty: card.difficulty,
      prompt_content: card.prompt_content,
      hint_used: card.hint_used,
      parent_card_id: card.parent_card_id,
      status,
      hint_available:
        mode === "learning" && OPEN.includes(card.status) && !submitted,
    };
    if (withAudio) view.prompt_audio_url = `${AUDIO}/${card.card_id}.wav`;
    if (session) {
      const answers = session.evaluations[card.card_id] ?? [];
      view.answers = answers.length;
      const newest = answers[answers.length - 1];
      // Like views.cards_view: Learning shows the newest result, Grill only once the tab is submitted.
      if (newest && (mode === "learning" || submitted))
        view.evaluation = {
          session_id: session.session_id,
          card_id: card.card_id,
          attempt_id: newest.attempt_id,
          status: "evaluated",
          outcome: newest.outcome,
          score: newest.score,
          feedback: newest.feedback,
          // Grill never sees the criteria, even once the tab is submitted.
          criteria_met: mode === "learning" ? newest.criteria_met : [],
          criteria_missed: mode === "learning" ? newest.criteria_missed : [],
          follow_up_card: null,
        };
    }
    return view;
  }

  /** POST .../submit: the tab's score with the grading weights, newest answer per card, skipped cards left out. */
  function submitView(session: MockSession, tab: Tab): SubmitTabResponse {
    const cards = session.cards.filter((c) => c.tab === tab);
    const feedback = cards.flatMap((c) => {
      const answers = session.evaluations[c.card_id] ?? [];
      const newest = answers[answers.length - 1];
      if (!newest) return [];
      return [
        {
          card_id: c.card_id,
          difficulty: c.difficulty,
          hint_used: c.hint_used,
          outcome: newest.outcome,
          score: newest.score,
          feedback: newest.feedback,
          criteria_met: session.mode === "learning" ? newest.criteria_met : [],
          criteria_missed:
            session.mode === "learning" ? newest.criteria_missed : [],
        },
      ];
    });
    let total = 0;
    let weight = 0;
    for (const f of feedback) {
      const w = WEIGHTS[f.difficulty];
      total += f.score * (f.hint_used ? 0.9 : 1) * w;
      weight += w;
    }
    return {
      session_id: session.session_id,
      tab,
      score: weight ? Math.round(total / weight) : null,
      answered: feedback.length,
      skipped: cards.length - feedback.length,
      feedback,
    };
  }

  function evaluate(session: MockSession, card: StoredCard, attemptId: string) {
    const base = {
      session_id: session.session_id,
      card_id: card.card_id,
      attempt_id: attemptId,
    };
    const outcome = nextOutcome;
    nextOutcome = "cleared";
    // Like ApplyResult: an answer that lands after the tab was submitted changes nothing.
    if (session.tab_status[card.tab] === "submitted") return;
    const reanswer = (session.evaluations[card.card_id] ?? []).length > 0;
    if (outcome === "error") {
      emit({
        type: "evaluation_failed",
        ...base,
        reason: "evaluation_failed",
        message: "We could not evaluate that answer. Please try again.",
      });
      return;
    }
    let followUp: StoredCard | null = null;
    if (outcome === "follow_up" && reanswer) {
      // A re-answer never adds a follow-up. It counts as not cleared.
      card.status = "failed";
    } else if (outcome === "follow_up") {
      followUp = {
        ...FOLLOW_UP,
        tab: card.tab,
        status: "not_started",
        hint_used: false,
        card_id: `${card.card_id}-f${++counter}`,
        parent_card_id: card.card_id,
      };
      session.cards.push(followUp);
      card.status = "in_progress";
    } else {
      card.status = outcome;
    }
    const met =
      outcome === "cleared"
        ? card.evaluation_criteria.slice(0, 2)
        : card.evaluation_criteria.slice(0, 1);
    const answer: StoredEvaluation = {
      attempt_id: attemptId,
      outcome,
      score: outcome === "cleared" ? 85 : 40,
      feedback:
        outcome === "cleared"
          ? "Clear and well structured. You covered the main points."
          : "You touched on the topic but left out the main ideas.",
      criteria_met: met,
      criteria_missed: card.evaluation_criteria.filter((c) => !met.includes(c)),
    };
    (session.evaluations[card.card_id] ??= []).push(answer);
    if (session.tab_status[card.tab] === "ready")
      session.tab_status[card.tab] = "in_progress";
    let event: EvaluationEvent;
    if (session.mode !== "learning") {
      event = { ...base, status: "received" };
    } else {
      event = {
        ...base,
        status: "evaluated",
        outcome,
        score: answer.score,
        feedback: answer.feedback,
        criteria_met: answer.criteria_met,
        criteria_missed: answer.criteria_missed,
        follow_up_card: followUp
          ? cardView(followUp, session.mode, true)
          : null,
      };
    }
    emit({ type: "evaluation_ready", ...event });
  }

  /** Record a stage for a tab being built and send `tab_progress`. Never moves backwards. */
  function setProgress(
    session: MockSession,
    tab: Tab,
    percent: number,
    step: string,
    quiet = false,
  ) {
    if (!building(session.tab_status[tab])) return;
    const known = session.progress[tab]?.percent ?? -1;
    if (percent <= known) return;
    session.progress[tab] = { percent, step, updated_at: nowIso() };
    if (quiet) return;
    emit({
      type: "tab_progress",
      session_id: session.session_id,
      tab,
      percent,
      step,
    });
  }
  function progressView(session: MockSession, tab: Tab): TabProgress | null {
    if (!building(session.tab_status[tab])) return null;
    return (
      session.progress[tab] ?? {
        percent: 0,
        step: "Waiting to start",
        updated_at: session.last_active_at,
      }
    );
  }
  function isStalled(session: MockSession, tab: Tab) {
    const p = progressView(session, tab);
    return !!p && Date.now() - Date.parse(p.updated_at ?? "") >= STALL_MS;
  }
  /** Put a tab's fixture cards in place and mark it ready. */
  function buildTab(session: MockSession, tab: Tab) {
    if (building(session.tab_status[tab]))
      emit({
        type: "tab_progress",
        session_id: session.session_id,
        tab,
        percent: 100,
        step: "Ready",
      });
    delete session.progress[tab];
    session.tab_status[tab] = "ready";
    session.cards = session.cards.filter((c) => c.tab !== tab);
    session.cards.push(
      ...FIXTURE_CARDS[tab].map((c) => ({
        ...c,
        tab,
        status: "not_started" as const,
        hint_used: false,
      })),
    );
  }
  function finishGrade(session: MockSession, gradedAt: string) {
    const base = {
      type: "grading_complete" as const,
      session_id: session.session_id,
      graded_at: gradedAt,
    };
    if (nextGrade === "fail") {
      nextGrade = "ok";
      emit({
        ...base,
        status: "failed",
        message: "We could not build your grade this time. Please try again.",
      });
      return;
    }
    const { summary, ...fixture } = FIXTURE_GRADES[session.session_id] ?? {
      ...NULL_GRADE,
      mode: session.mode,
    };
    const previous = [...trend]
      .reverse()
      .find((p) => p.readiness_score !== null);
    const delta =
      previous &&
      fixture.readiness_score !== null &&
      previous.readiness_score !== null
        ? fixture.readiness_score - previous.readiness_score
        : null;
    const grade: Grade = {
      ...fixture,
      session_id: session.session_id,
      mode: session.mode,
      comparison: {
        previous_count: Math.min(5, trend.length),
        change:
          delta === null
            ? "first_grade"
            : delta > 0
              ? "improved"
              : delta < 0
                ? "declined"
                : "unchanged",
        delta,
        summary,
      },
    };
    trend.push({
      graded_at: gradedAt,
      session_id: session.session_id,
      readiness_score: grade.readiness_score,
    });
    // Like _event_grade: long deferred feedback is cut to 300 characters and marked.
    const payload: GradePayload = {
      ...grade,
      deferred_feedback: grade.deferred_feedback.map((f) =>
        f.feedback.length > FEEDBACK_CHARS
          ? {
              ...f,
              feedback: f.feedback.slice(0, FEEDBACK_CHARS),
              truncated: true,
            }
          : f,
      ),
    };
    stored.push({ ...payload, graded_at: gradedAt });
    saveGrades();
    if (dropGradeEvent) {
      dropGradeEvent = false;
      return;
    }
    emit({
      ...base,
      status: "complete",
      grade: payload,
      trend: trend.slice(-10),
    });
  }

  /** Build a tab in the background like a ProvisionSession run: stages, then ready. */
  function buildLater(session: MockSession, tab: Tab, keepAnswered: boolean) {
    session.tab_status[tab] = "provisioning";
    session.progress[tab] = {
      percent: 0,
      step: "Getting started",
      updated_at: nowIso(),
    };
    STAGES.forEach(([percent, step], i) =>
      setTimeout(() => setProgress(session, tab, percent, step), 150 * (i + 1)),
    );
    setTimeout(() => {
      if (!keepAnswered) {
        buildTab(session, tab);
      } else {
        // Like begin_rebuild: answered cards stay, unanswered ones are replaced, new ids do not collide.
        emit({
          type: "tab_progress",
          session_id: session.session_id,
          tab,
          percent: 100,
          step: "Ready",
        });
        delete session.progress[tab];
        const answered = session.cards.filter(
          (c) =>
            c.tab === tab && (session.evaluations[c.card_id] ?? []).length > 0,
        );
        session.cards = session.cards.filter(
          (c) => c.tab !== tab || answered.includes(c),
        );
        const round = ++counter;
        session.cards.push(
          ...FIXTURE_CARDS[tab].map((c) => ({
            ...c,
            card_id: `${c.card_id}-r${round}`,
            tab,
            status: "not_started" as const,
            hint_used: false,
          })),
        );
        session.tab_status[tab] = answered.length ? "in_progress" : "ready";
      }
      emit({ type: "tab_ready", session_id: session.session_id, tab });
    }, 600);
  }

  /** Like patch_session with `focus` or `use_defaults`. */
  function patchFocus(
    session: MockSession,
    body: { focus?: unknown; use_defaults?: unknown },
  ) {
    const bad = (error: string) =>
      HttpResponse.json({ error }, { status: 400 });
    const conflict = (error: string) =>
      HttpResponse.json({ error }, { status: 409 });
    if ("use_defaults" in body && body.use_defaults !== true)
      return bad("use_defaults must be true");
    if ("use_defaults" in body && "focus" in body)
      return bad("use_defaults cannot be combined with focus");
    const saved = session.focus ?? defaultFocus();
    let focus: Record<FocusTab, FocusPick>;
    if (body.use_defaults === true) {
      focus = defaultFocus();
    } else {
      const raw = body.focus;
      if (!raw || typeof raw !== "object" || Array.isArray(raw))
        return bad("focus must be an object with at least one tab");
      const entries = Object.entries(raw as Record<string, unknown>);
      if (entries.length === 0)
        return bad("focus must be an object with at least one tab");
      focus = { ...saved };
      for (const [tab, pick] of entries) {
        if (!isFocusTab(tab))
          return bad("focus tabs are technical, behavioral and experience");
        const { topic_ids: ids, count } = (pick ?? {}) as {
          topic_ids?: unknown;
          count?: unknown;
        };
        if (
          !Array.isArray(ids) ||
          !ids.every((x) => typeof x === "string") ||
          new Set(ids).size !== ids.length
        )
          return bad(
            `focus.${tab}.topic_ids must be a list of distinct topic ids`,
          );
        if (
          typeof count !== "number" ||
          !Number.isInteger(count) ||
          count < FOCUS_MIN ||
          count > FOCUS_MAX
        )
          return bad(
            `focus.${tab}.count must be a whole number from ${FOCUS_MIN} to ${FOCUS_MAX}`,
          );
        const known = new Set(FIXTURE_FOCUS_TOPICS[tab].map((x) => x.topic_id));
        if (!ids.every((x) => known.has(x)))
          return bad(`focus.${tab} has a topic that is not in this session`);
        focus[tab] = { topic_ids: [...ids], count };
      }
    }
    if (nextFocus === "error") {
      nextFocus = "ok";
      return HttpResponse.json({ error: "internal error" }, { status: 500 });
    }
    const awaiting = FOCUS_TABS.some(
      (t) => session.tab_status[t] === "awaiting_focus",
    );
    if (awaiting) {
      if (!session.focusToken)
        return conflict("the topics are still loading, try again in a moment");
      session.focus = focus;
      session.focusChosen = true;
      session.focusToken = false;
      session.last_active_at = nowIso();
      FOCUS_TABS.forEach((t) => buildLater(session, t, false));
      return HttpResponse.json({ session_id: session.session_id });
    }
    const answered = (tab: Tab) =>
      session.cards.filter(
        (c) =>
          c.tab === tab && (session.evaluations[c.card_id] ?? []).length > 0,
      ).length;
    const rebuild: FocusTab[] = [];
    for (const t of FOCUS_TABS) {
      const same =
        saved[t].count === focus[t].count &&
        saved[t].topic_ids.join() === focus[t].topic_ids.join();
      const status = session.tab_status[t];
      if (same || status === "failed") continue;
      if (status !== "ready" && status !== "in_progress")
        return conflict(
          `the ${t} tab cannot be changed while it is ${status ?? "not built"}`,
        );
      if (focus[t].count - answered(t) > 0) rebuild.push(t);
    }
    session.focus = focus;
    session.last_active_at = nowIso();
    rebuild.forEach((t) => buildLater(session, t, true));
    return HttpResponse.json({
      session_id: session.session_id,
      rebuilding: rebuild,
    });
  }

  const handlers = [
    link.addEventListener("connection", () => {}),

    http.get(`${API}/sessions`, () =>
      HttpResponse.json({
        sessions: sessions.map((s) => ({
          session_id: s.session_id,
          job_title: s.job_title,
          company: s.company,
          ...(s.title ? { title: s.title } : {}),
          last_active_at: s.last_active_at,
          mode: s.mode,
          tab_status: s.tab_status,
          ...(s.pending_index_version
            ? { pending_index_version: s.pending_index_version }
            : {}),
        })),
      }),
    ),

    // Like start_deletion: 202 straight away, everything goes in the background.
    http.delete(`${API}/profile`, () => {
      profileDeleted = true;
      sessions.length = 0;
      stored.length = 0;
      trend.length = 0;
      saveGrades();
      resumeUploaded = false;
      return HttpResponse.json({ status: "deleting" }, { status: 202 });
    }),
    http.post(`${API}/profile/resume`, async ({ request }) => {
      const body = (await request.json()) as {
        filename?: string;
        content_base64?: string;
      };
      if (!body.filename || !body.content_base64)
        return HttpResponse.json(
          { error: "filename and content_base64 are required" },
          { status: 400 },
        );
      resumeUploaded = true;
      return HttpResponse.json(
        { resume_version: 1, status: "indexing" },
        { status: 202 },
      );
    }),

    http.post(`${API}/sessions`, async ({ request }) => {
      const body = (await request.json()) as {
        jd_text?: string;
        filename?: string;
        job_title?: string;
        company?: string;
      };
      if (!body.jd_text && !body.filename)
        return HttpResponse.json(
          { error: "jd_text is empty" },
          { status: 422 },
        );
      const id = `s-new-${++counter}`;
      const created: MockSession = {
        session_id: id,
        job_title: body.job_title || "Backend Engineer",
        company: body.company || "Example Co",
        last_active_at: new Date().toISOString(),
        mode: "learning",
        index_version: latestIndex,
        tab_status: {
          technical: null,
          behavioral: null,
          experience: null,
          company: null,
        },
        progress: {},
        cards: [],
        attempts: {},
        evaluations: {},
        // The mock's new sessions skip the focus wait, so the older build flows stay as they were.
        focusChosen: true,
        focusToken: false,
      };
      sessions.push(created);
      // Like ProvisionSession once the JD is indexed: every tab moves through the first stages.
      // It stops short of ready, so a test decides when a tab finishes (markReady).
      STAGES.slice(0, 2).forEach(([percent, step], i) =>
        setTimeout(
          () => {
            for (const t of TABS)
              setProgress(
                created,
                t,
                percent,
                t === "behavioral" && i === 0
                  ? "Waiting for the company brief"
                  : step,
              );
          },
          400 * (i + 1),
        ),
      );
      return HttpResponse.json(
        {
          session_id: id,
          job_title: created.job_title,
          company: created.company,
          status: "indexing",
        },
        { status: 202 },
      );
    }),

    // Like patch_session: {mode?, title?}, at least one. A title is trimmed text of 1 to 80 characters.
    http.patch(`${API}/sessions/:id`, async ({ params, request }) => {
      const session = find(params.id);
      const body = (await request.json()) as {
        mode?: unknown;
        title?: unknown;
        focus?: unknown;
        use_defaults?: unknown;
      };
      const bad = (error: string) =>
        HttpResponse.json({ error }, { status: 400 });
      if ("focus" in body || "use_defaults" in body) {
        if (!session)
          return HttpResponse.json(
            { error: "session not found" },
            { status: 404 },
          );
        return patchFocus(session, body);
      }
      if (body.mode === undefined && body.title === undefined)
        return bad("send a mode or a title");
      if (
        body.mode !== undefined &&
        body.mode !== "learning" &&
        body.mode !== "grill"
      )
        return bad("mode must be learning or grill");
      let title: string | undefined;
      if (body.title !== undefined) {
        if (typeof body.title !== "string") return bad("title must be text");
        title = body.title.trim();
        if (!title) return bad("title cannot be empty");
        if (title.length > 80) return bad("title can be at most 80 characters");
        // eslint-disable-next-line no-control-regex
        if (/[\u0000-\u001f\u007f-\u009f]/.test(title))
          return bad("title cannot contain control characters");
      }
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      if (body.mode !== undefined) session.mode = body.mode as Mode;
      if (title !== undefined) session.title = title;
      session.last_active_at = nowIso();
      return HttpResponse.json({
        session_id: session.session_id,
        ...(body.mode !== undefined ? { mode: session.mode } : {}),
        ...(title !== undefined ? { title } : {}),
      });
    }),
    // Like start_session_deletion: 202 straight away, the data goes in the background.
    http.delete(`${API}/sessions/:id`, async ({ params }) => {
      if (deleteDelayMs) await delay(deleteDelayMs);
      const at = sessions.findIndex((s) => s.session_id === params.id);
      if (at < 0)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      if (nextDelete === "error") {
        nextDelete = "ok";
        return HttpResponse.json({ error: "internal error" }, { status: 500 });
      }
      const [gone] = sessions.splice(at, 1);
      deletedSessions.push(gone!.session_id);
      for (let i = stored.length - 1; i >= 0; i--)
        if (stored[i]!.session_id === gone!.session_id) stored.splice(i, 1);
      for (let i = trend.length - 1; i >= 0; i--)
        if (trend[i]!.session_id === gone!.session_id) trend.splice(i, 1);
      saveGrades();
      return HttpResponse.json(
        { session_id: gone!.session_id, status: "deleting" },
        { status: 202 },
      );
    }),
    // Like get_focus: topics without sources, the saved pick and the limits. Never the task token.
    http.get(`${API}/sessions/:id/focus`, ({ params }) => {
      const session = find(params.id);
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      const saved = session.focus ?? defaultFocus();
      const waiting =
        FOCUS_TABS.some((t) => session.tab_status[t] === "awaiting_focus") &&
        session.focusToken;
      return HttpResponse.json({
        status: session.focusChosen
          ? "chosen"
          : waiting
            ? "awaiting_focus"
            : "not_ready",
        topics: FIXTURE_FOCUS_TOPICS,
        selected: Object.fromEntries(
          FOCUS_TABS.map((t) => [t, saved[t].topic_ids]),
        ),
        counts: Object.fromEntries(FOCUS_TABS.map((t) => [t, saved[t].count])),
        defaults: { count: FOCUS_DEFAULT, min: FOCUS_MIN, max: FOCUS_MAX },
      });
    }),
    http.get(`${API}/sessions/:id/tabs/:tab/cards`, ({ params, request }) => {
      const session = find(params.id);
      const tab = params.tab;
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      if (!isTab(tab))
        return HttpResponse.json({ error: "tab not found" }, { status: 404 });
      const withAudio =
        new URL(request.url).searchParams.get("include_audio") === "true";
      return HttpResponse.json({
        session_id: session.session_id,
        tab,
        mode: session.mode,
        tab_status: session.tab_status[tab],
        progress: progressView(session, tab),
        difficulty: "intermediate",
        streak: 0,
        pending_index_version: session.pending_index_version ?? null,
        cards: session.cards
          .filter((c) => c.tab === tab)
          .map((c) => cardView(c, session.mode, withAudio, session)),
      });
    }),

    http.post(
      `${API}/sessions/:id/cards/:cardId/answer`,
      async ({ params, request }) => {
        const session = find(params.id);
        const card = session?.cards.find((c) => c.card_id === params.cardId);
        if (!session || !card)
          return HttpResponse.json(
            { error: "card not found" },
            { status: 404 },
          );
        const body = (await request.json()) as {
          content_type?: string;
          size_bytes?: number;
          duration_seconds?: number;
          attempt_id?: string;
        };
        if (
          body.content_type !== "audio/webm" &&
          body.content_type !== "audio/wav"
        )
          return HttpResponse.json(
            { error: "content_type must be audio/webm or audio/wav" },
            { status: 415 },
          );
        if (!body.size_bytes || !body.duration_seconds)
          return HttpResponse.json(
            {
              error:
                "size_bytes and duration_seconds are required and must be positive",
            },
            { status: 400 },
          );
        if (body.duration_seconds > 180)
          return HttpResponse.json(
            { error: "recording is longer than 3 minutes" },
            { status: 413 },
          );
        if (session.tab_status[card.tab] === "submitted")
          return HttpResponse.json(
            { error: "this tab is submitted, so it takes no new answers" },
            { status: 409 },
          );
        if (session.cards.some((c) => c.parent_card_id === card.card_id))
          return HttpResponse.json(
            { error: "answer the follow-up card instead" },
            { status: 409 },
          );
        const attemptId = body.attempt_id ?? `att-${++counter}`;
        session.attempts[attemptId] = card.card_id;
        return HttpResponse.json(
          {
            attempt_id: attemptId,
            upload: {
              method: "POST",
              url: UPLOAD,
              fields: {
                key: `u/audio/${session.session_id}/${card.card_id}/${attemptId}.webm`,
                "Content-Type": body.content_type,
                tagging: "<Tagging/>",
                policy: "p",
                "x-amz-signature": "s",
              },
              expires_in: 300,
            },
            limits: { max_bytes: 10 * 1024 * 1024, max_seconds: 180 },
          },
          { status: 201 },
        );
      },
    ),

    // The S3 form. The real one answers 204. The evaluation arrives later as a socket event.
    http.post(UPLOAD, async ({ request }) => {
      const form = await request.formData();
      const names = [...form.keys()];
      if (names[names.length - 1] !== "file")
        return HttpResponse.json(
          { error: "the file must be the last field" },
          { status: 400 },
        );
      const key = String(form.get("key"));
      const [, , sessionId, cardId, rest] = key.split("/");
      const session = find(sessionId);
      const card = session?.cards.find((c) => c.card_id === cardId);
      if (!session || !card) return new HttpResponse(null, { status: 403 });
      const attemptId = String(rest).replace(/\.webm$|\.wav$/, "");
      if (card.status === "not_started") card.status = "in_progress";
      setTimeout(() => evaluate(session, card, attemptId), 150);
      return new HttpResponse(null, { status: 204 });
    }),

    http.post(`${API}/sessions/:id/cards/:cardId/hint`, ({ params }) => {
      const session = find(params.id);
      const card = session?.cards.find((c) => c.card_id === params.cardId);
      if (!session || !card)
        return HttpResponse.json({ error: "card not found" }, { status: 404 });
      if (session.tab_status[card.tab] === "submitted")
        return HttpResponse.json(
          { error: "this tab is submitted, so it takes no hints" },
          { status: 409 },
        );
      if (session.mode !== "learning")
        return HttpResponse.json(
          { error: "hints are not available in Grill mode" },
          { status: 409 },
        );
      if (!OPEN.includes(card.status))
        return HttpResponse.json(
          { error: "this card is already answered" },
          { status: 409 },
        );
      card.hint_used = true;
      return HttpResponse.json({
        card_id: card.card_id,
        hint: card.hint,
        hint_used: true,
      });
    }),

    // Like start_grade: 202 straight away, the result later as a `grading_complete` event.
    http.post(`${API}/sessions/:id/grade`, ({ params }) => {
      const session = find(params.id);
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      const gradedAt = new Date(Date.now() + ++counter).toISOString();
      setTimeout(() => finishGrade(session, gradedAt), 800);
      return HttpResponse.json(
        {
          session_id: session.session_id,
          status: "grading",
          graded_at: gradedAt,
        },
        { status: 202 },
      );
    }),

    // Like list_grades: this session's grades newest first, and the user's trend.
    http.get(`${API}/sessions/:id/grades`, ({ params }) => {
      const session = find(params.id);
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      return HttpResponse.json({
        session_id: session.session_id,
        grades: stored
          .filter((g) => g.session_id === session.session_id)
          .reverse(),
        trend: trend.slice(-10),
      });
    }),

    // Like index_refresh: move to the newest ready index only when it is newer. Cards stay.
    http.post(`${API}/sessions/:id/index-refresh`, ({ params }) => {
      const session = find(params.id);
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      if (session.index_version >= latestIndex)
        return HttpResponse.json(
          { error: "There's no newer resume index to switch to yet." },
          { status: 409 },
        );
      session.index_version = latestIndex;
      delete session.pending_index_version;
      return HttpResponse.json({
        session_id: session.session_id,
        index_version: latestIndex,
      });
    }),
    // Like submit_tab: needs one answered card, locks the tab, and a repeat returns the same.
    http.post(`${API}/sessions/:id/tabs/:tab/submit`, ({ params }) => {
      const session = find(params.id);
      const tab = params.tab;
      if (!session || !isTab(tab))
        return HttpResponse.json({ error: "not found" }, { status: 404 });
      const out = submitView(session, tab);
      if (out.answered === 0)
        return HttpResponse.json(
          { error: "answer at least one card before you submit this tab" },
          { status: 409 },
        );
      const status = session.tab_status[tab];
      if (status !== "submitted") {
        if (
          status !== "ready" &&
          status !== "in_progress" &&
          status !== "complete"
        )
          return HttpResponse.json(
            { error: "this tab is not ready to submit" },
            { status: 409 },
          );
        session.tab_status[tab] = "submitted";
      }
      return HttpResponse.json(out);
    }),
    // Like retry_tab_route: 202 straight away, the tab is built later and `tab_ready` says so.
    http.post(`${API}/sessions/:id/tabs/:tab/retry`, ({ params }) => {
      const session = find(params.id);
      const tab = params.tab;
      if (!session)
        return HttpResponse.json(
          { error: "session not found" },
          { status: 404 },
        );
      if (!isTab(tab))
        return HttpResponse.json({ error: "unknown tab" }, { status: 404 });
      const mode = nextRetry;
      nextRetry = "ok";
      if (mode === "error")
        return HttpResponse.json({ error: "internal error" }, { status: 500 });
      const retryable =
        session.tab_status[tab] === "failed" || isStalled(session, tab);
      if (mode === "conflict" || !retryable) {
        // Somebody else already rebuilt it.
        if (session.tab_status[tab] === "failed") buildTab(session, tab);
        return HttpResponse.json(
          { error: "only a failed or stalled tab can be retried" },
          { status: 409 },
        );
      }
      session.tab_status[tab] = "provisioning";
      session.progress[tab] = {
        percent: 0,
        step: "Getting started",
        updated_at: nowIso(),
      };
      STAGES.forEach(([percent, step], i) =>
        setTimeout(
          () => setProgress(session, tab, percent, step),
          150 * (i + 1),
        ),
      );
      setTimeout(() => {
        buildTab(session, tab);
        emit({ type: "tab_ready", session_id: session.session_id, tab });
      }, 600);
      return HttpResponse.json(
        { session_id: session.session_id, tabs: [tab], status: "provisioning" },
        { status: 202 },
      );
    }),
    http.get(`${AUDIO}/:file`, () => {
      // Half a second of silence, so an <audio> element can load it.
      const bytes = new Uint8Array(44 + 8000);
      const view = new DataView(bytes.buffer);
      const text = (o: number, s: string) =>
        [...s].forEach((ch, i) => view.setUint8(o + i, ch.charCodeAt(0)));
      text(0, "RIFF");
      view.setUint32(4, 36 + 8000, true);
      text(8, "WAVEfmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, 16000, true);
      view.setUint32(28, 32000, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      text(36, "data");
      view.setUint32(40, 8000, true);
      return new HttpResponse(bytes, {
        headers: { "Content-Type": "audio/wav" },
      });
    }),
  ];

  /** Test hooks, exposed as window.__mock in the browser build. */
  const controller = {
    emit,
    setNextOutcome(outcome: Outcome) {
      nextOutcome = outcome;
    },
    /** The next grading run fails and sends `grading_complete` with status `failed`. */
    failNextGrade() {
      nextGrade = "fail";
    },
    /** The next grade is stored but no `grading_complete` event is sent. */
    dropNextGradeEvent() {
      dropGradeEvent = true;
    },
    /** How many grades are stored, for waiting on a run that sends no event. */
    storedGrades: () => stored.length,
    /** The next retry request answers 409 ("conflict") or 500 ("error"). */
    setNextRetry(result: "ok" | "conflict" | "error") {
      nextRetry = result;
    },
    /** The topics are stored and the build waits: like store_focus_token, then `focus_ready`. */
    focusReady(sessionId: string) {
      const session = find(sessionId);
      if (!session) throw new Error(`no session ${sessionId}`);
      session.focusToken = true;
      emit({ type: "focus_ready", session_id: sessionId });
    },
    /** The next valid focus PATCH answers 500. */
    failNextFocus() {
      nextFocus = "error";
    },
    focusOf: (sessionId: string) => find(sessionId)?.focus ?? null,
    /** Finish building a tab: add its cards, set it ready and send `tab_ready`. */
    markReady(sessionId: string, tab: Tab) {
      const session = find(sessionId);
      if (!session) throw new Error(`no session ${sessionId}`);
      buildTab(session, tab);
      emit({ type: "tab_ready", session_id: sessionId, tab });
    },
    /**
     * Report a stage for a tab being built, like a ReportProgress state. Sends `tab_progress`
     * unless `quiet`, which stands for a user who is offline and misses the event.
     */
    advance(
      sessionId: string,
      tab: Tab,
      percent: number,
      step: string,
      quiet = false,
    ) {
      const session = find(sessionId);
      if (!session) throw new Error(`no session ${sessionId}`);
      setProgress(session, tab, percent, step, quiet);
    },
    /** Make a building tab look stuck: its progress last moved 10 minutes ago. No event is sent. */
    stall(sessionId: string, tab: Tab) {
      const session = find(sessionId);
      if (!session) throw new Error(`no session ${sessionId}`);
      const current = progressView(session, tab);
      session.progress[tab] = {
        percent: current?.percent ?? 0,
        step: current?.step ?? "Waiting to start",
        updated_at: new Date(Date.now() - 10 * 60_000).toISOString(),
      };
    },
    markFailed(sessionId: string, tab: Tab) {
      const session = find(sessionId);
      if (!session) throw new Error(`no session ${sessionId}`);
      session.tab_status[tab] = "failed";
      emit({ type: "tab_failed", session_id: sessionId, tab });
    },
    /**
     * A new resume finished indexing. Like the indexer, every older session gets
     * pending_index_version, and `reindex_ready` goes out when the user is online.
     */
    resumeIndexed(online: boolean) {
      latestIndex += 1;
      for (const s of sessions)
        if (s.index_version < latestIndex)
          s.pending_index_version = latestIndex;
      if (online) emit({ type: "reindex_ready", version: latestIndex });
      return latestIndex;
    },
    indexVersion: (sessionId: string) => find(sessionId)?.index_version ?? null,
    newestSessionId: () => sessions[sessions.length - 1]?.session_id ?? null,
    resumeUploaded: () => resumeUploaded,
    deletedSessions: () => [...deletedSessions],
    slowDeletes(ms: number) {
      deleteDelayMs = ms;
    },
    failNextDelete() {
      nextDelete = "error";
    },
    titleOf: (sessionId: string) => find(sessionId)?.title ?? null,
    profileDeleted: () => profileDeleted,
  };

  return { handlers, controller };
}

export type MockController = ReturnType<typeof createMockServer>["controller"];
