// What the API sends to the browser. Shapes follow services/voice/views.py (cards, hints,
// evaluation events), services/ingestion/handlers.py (uploads) and services/provisioning
// (tab events). Enums come from the generated schema types so they cannot drift.
import type { EvaluationResult, Flashcard, Grade } from "./generated/schemas";

export type { Grade };

export type Tab = Flashcard["card_type"];
export type Difficulty = Flashcard["difficulty"];
export type Outcome = EvaluationResult["outcome"];
export type Mode = "learning" | "grill";
/**
 * `failed` is set by the provisioning flow when a specialist cannot build its tab.
 * `submitted` is set when the user submits the tab: it is locked and shows its score.
 * `awaiting_focus`: Technical, Behavioral and Experience wait here until the user picks focus topics.
 */
export type TabStatus =
  | "awaiting_focus"
  | "provisioning"
  | "ready"
  | "in_progress"
  | "complete"
  | "submitted"
  | "failed";
/**
 * How far a tab being built has got. `percent` only goes up and is 100 only once the tab
 * is ready. `step` is a short fixed label. `updated_at` is when it last moved (UTC ISO).
 */
export interface TabProgress {
  percent: number;
  step: string;
  updated_at: string | null;
}

/** In Grill mode a settled card is reported as `answered`, never as cleared or failed. */
export type CardStatus = Flashcard["status"] | "answered";

export const TABS: readonly Tab[] = [
  "technical",
  "behavioral",
  "experience",
  "company",
];
export const TAB_LABELS: Record<Tab, string> = {
  technical: "Technical",
  behavioral: "Behavioral",
  experience: "Experience",
  company: "Company",
};

/** The tabs whose topics and card count the user can choose. Company has neither. */
export type FocusTab = "technical" | "behavioral" | "experience";
export const FOCUS_TABS: readonly FocusTab[] = [
  "technical",
  "behavioral",
  "experience",
];
export function isFocusTab(tab: unknown): tab is FocusTab {
  return (
    typeof tab === "string" && (FOCUS_TABS as readonly string[]).includes(tab)
  );
}

/** One topic to pick from. The server never sends its sources. */
export interface FocusTopic {
  topic_id: string;
  label: string;
  kind: string;
  critical: boolean;
}

/** 200 from GET /sessions/{id}/focus. */
export interface FocusResponse {
  status: "not_ready" | "awaiting_focus" | "chosen";
  topics: Partial<Record<FocusTab, FocusTopic[]>>;
  /** The saved pick, so Change focus can start from it. */
  selected: Partial<Record<FocusTab, string[]>>;
  counts: Partial<Record<FocusTab, number>>;
  defaults: { count: number; min: number; max: number };
}

/** The user's pick for one tab: the topics to focus on (none means everything) and how many cards. */
export interface FocusPick {
  topic_ids: string[];
  count: number;
}

/** Body of PATCH /sessions/{id} for a focus change: tabs not listed keep their saved pick. */
export type FocusBody =
  | { focus: Partial<Record<FocusTab, FocusPick>> }
  | { use_defaults: true };

/** 200 from PATCH /sessions/{id} with a focus. `rebuilding` is missing while the first build is released. */
export interface FocusSaveResponse {
  session_id: string;
  rebuilding?: Tab[];
}

/** A card as the client may see it. The answer key and context pointer are never sent. */
export interface CardView {
  card_id: string;
  card_type: Tab;
  tab: Tab;
  difficulty: Difficulty;
  prompt_content: string;
  hint_used: boolean;
  parent_card_id: string | null;
  status: CardStatus;
  hint_available: boolean;
  /** Only when the request asked for `include_audio=true`. Null when Polly could not make it. */
  prompt_audio_url?: string | null;
  /**
   * The newest stored result of a settled card. Learning mode, or any mode once the tab is
   * submitted (Grill shows its deferred feedback then).
   */
  evaluation?: EvaluationEvent;
  /** How many evaluated answers this card has. More than one means it was answered again. */
  answers?: number;
}

export interface CardsResponse {
  session_id: string;
  tab: Tab;
  mode: Mode;
  tab_status: TabStatus | null;
  /** The tab's current level and cleared/failed streak. Lets a reloaded past session pick up where it left off. */
  difficulty?: Difficulty | null;
  streak?: number;
  /** Set when a newer resume index finished while the user was away. The client offers a refresh. */
  pending_index_version?: number | null;
  /** While the tab is not ready: how far it has got. Null once it is ready, in use or failed. */
  progress?: TabProgress | null;
  cards: CardView[];
}

export interface HintResponse {
  card_id: string;
  hint: string;
  hint_used: true;
}

export interface AnswerRequest {
  content_type: "audio/webm" | "audio/wav";
  size_bytes: number;
  duration_seconds: number;
  attempt_id?: string;
}

export interface UploadForm {
  method: "POST";
  url: string;
  fields: Record<string, string>;
  expires_in: number;
}

export interface AnswerTicket {
  attempt_id: string;
  upload: UploadForm;
  limits: { max_bytes: number; max_seconds: number };
}

export interface ResumeResponse {
  resume_version: number;
  status: "indexing";
}

export interface CreateSessionResponse {
  session_id: string;
  job_title: string;
  company: string;
  status: "indexing";
}

/** 202 from POST /sessions/{id}/tabs/{tab}/retry. */
export interface RetryTabResponse {
  session_id: string;
  tabs: Tab[];
  status: "provisioning";
}

/** One answered card in a submitted tab: the newest evaluated answer. */
export interface SubmittedCardFeedback {
  card_id: string;
  difficulty: Difficulty;
  hint_used: boolean;
  outcome: Outcome;
  score: number;
  feedback: string;
  criteria_met: string[];
  criteria_missed: string[];
}

/** 200 from POST /sessions/{id}/tabs/{tab}/submit. A repeat request returns the same. */
export interface SubmitTabResponse {
  session_id: string;
  tab: Tab;
  /** Weighted like the readiness grade, over answered cards only. */
  score: number | null;
  answered: number;
  skipped: number;
  feedback: SubmittedCardFeedback[];
}

/** 202 from DELETE /profile. The data is removed in the background. */
export interface DeleteProfileResponse {
  status: "deleting";
}

/** 200 from POST /sessions/{id}/index-refresh. */
export interface IndexRefreshResponse {
  session_id: string;
  index_version: number;
}

export interface SessionModeResponse {
  session_id: string;
  mode: Mode;
}

/** Longest session title the API accepts, in characters. */
export const MAX_TITLE_CHARS = 80;

/** 200 from PATCH /sessions/{id} with a title. A mode sent in the same request comes back too. */
export interface SessionRenameResponse {
  session_id: string;
  title: string;
  mode?: Mode;
}

/** 202 from DELETE /sessions/{id}. The session's data is removed in the background. */
export interface DeleteSessionResponse {
  session_id: string;
  status: "deleting";
}

/**
 * One row of GET /sessions, newest first. Summary fields only: a past session reloads
 * through the cards route, one tab at a time.
 */
export interface SessionSummary {
  session_id: string;
  job_title: string;
  company: string;
  /** A name the user gave the session. The picker falls back to "job title at company". */
  title?: string;
  last_active_at: string;
  mode?: Mode;
  /** Shown in the picker when the route sends it. */
  tab_status?: Partial<Record<Tab, TabStatus>>;
  /** A newer resume index is ready for this session. */
  pending_index_version?: number;
}

// WebSocket events. Every message is `{type, ...payload}`.
export interface EvaluatedEvent {
  type?: "evaluation_ready";
  session_id: string;
  card_id: string;
  attempt_id: string;
  status: "evaluated";
  outcome: Outcome;
  score: number;
  feedback: string;
  criteria_met: string[];
  criteria_missed: string[];
  follow_up_card: CardView | null;
  feedback_audio_url?: string;
}

/** Grill mode, or feedback that was deferred. Nothing about the result. */
export interface ReceivedEvent {
  type?: "evaluation_ready";
  session_id: string;
  card_id: string;
  attempt_id: string;
  status: "received";
}

export type EvaluationEvent = EvaluatedEvent | ReceivedEvent;

export interface EvaluationFailedEvent {
  type?: "evaluation_failed";
  session_id: string;
  card_id: string;
  attempt_id: string;
  reason: string;
  message: string;
}

/** 202 from POST /sessions/{id}/grade. The result arrives later as `grading_complete`. */
export interface GradeStarted {
  session_id: string;
  status: "grading";
  graded_at: string;
}

/** One point of the readiness trend. Oldest first in the event. */
export interface TrendPoint {
  graded_at: string;
  session_id: string;
  readiness_score: number | null;
}

/** A deferred feedback entry as sent to the browser. `truncated` is set when it was cut to 300 characters. */
export type DeferredFeedback = Grade["deferred_feedback"][number] & {
  truncated?: boolean;
};

/** A grade as the event and the grades route send it: the stored grade, with long feedback cut. */
export type GradePayload = Omit<Grade, "deferred_feedback"> & {
  deferred_feedback: DeferredFeedback[];
};

/** 200 from GET /sessions/{id}/grades. */
export interface GradesResponse {
  session_id: string;
  /** This session's grades, newest first. */
  grades: (GradePayload & { graded_at: string })[];
  /** Up to 10 of the user's grades across sessions, oldest first. */
  trend: TrendPoint[];
}

/**
 * Sent when a GradeSession run ends. It is a notification: the app reads the stored
 * grades back from GET /sessions/{id}/grades.
 */
export type GradingCompleteEvent =
  | {
      type: "grading_complete";
      session_id: string;
      graded_at: string;
      status: "complete";
      /** Deferred feedback entries are cut to 300 characters in the event. */
      grade: GradePayload;
      trend: TrendPoint[];
    }
  | {
      type: "grading_complete";
      session_id: string;
      graded_at: string;
      status: "failed";
      message: string;
    };

export type ServerEvent =
  | { type: "tab_ready"; session_id: string; tab: Tab }
  | { type: "tab_failed"; session_id: string; tab: Tab }
  | {
      type: "tab_progress";
      session_id: string;
      tab: Tab;
      percent: number;
      step: string;
    }
  | (EvaluationEvent & { type: "evaluation_ready" })
  | (EvaluationFailedEvent & { type: "evaluation_failed" })
  | { type: "focus_ready"; session_id: string }
  | { type: "reindex_ready"; version: number }
  | { type: "index_failed"; source_type: "resume" | "jd"; session_id?: string }
  | GradingCompleteEvent;

export function isTab(value: unknown): value is Tab {
  return (
    typeof value === "string" && (TABS as readonly string[]).includes(value)
  );
}
