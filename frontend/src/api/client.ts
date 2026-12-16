import type {
  AnswerRequest,
  AnswerTicket,
  CardsResponse,
  CreateSessionResponse,
  DeleteProfileResponse,
  DeleteSessionResponse,
  FocusBody,
  FocusResponse,
  FocusSaveResponse,
  GradeStarted,
  GradesResponse,
  HintResponse,
  IndexRefreshResponse,
  Mode,
  ResumeResponse,
  RetryTabResponse,
  SubmitTabResponse,
  SessionModeResponse,
  SessionRenameResponse,
  SessionSummary,
  Tab,
} from "./types";

export const MAX_FILE_BYTES = 4 * 1024 * 1024;
export const FILE_EXTENSIONS = [".pdf", ".docx", ".txt"] as const;

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface ApiOptions {
  baseUrl: string;
  /** Returns the Cognito ID token for the Authorization header. */
  getToken: () => Promise<string>;
  /** Called on a 401 so the app can send the user back to sign in. */
  onUnauthorized?: () => void;
  fetchImpl?: typeof fetch;
}

export type JdInput = { text: string } | { file: File };

export interface Api {
  uploadResume(file: File): Promise<ResumeResponse>;
  createSession(
    jd: JdInput,
    extra?: { jobTitle?: string; company?: string },
  ): Promise<CreateSessionResponse>;
  listSessions(): Promise<SessionSummary[]>;
  listCards(
    sessionId: string,
    tab: Tab,
    opts?: { includeAudio?: boolean },
  ): Promise<CardsResponse>;
  startAnswer(
    sessionId: string,
    cardId: string,
    body: AnswerRequest,
  ): Promise<AnswerTicket>;
  uploadRecording(ticket: AnswerTicket, file: Blob): Promise<void>;
  requestHint(sessionId: string, cardId: string): Promise<HintResponse>;
  setMode(sessionId: string, mode: Mode): Promise<SessionModeResponse>;
  /** Names the session. The server trims the title and allows 1 to 80 characters. */
  renameSession(
    sessionId: string,
    title: string,
  ): Promise<SessionRenameResponse>;
  /** Starts deleting one session with its cards, answers and grades. The resume stays. */
  deleteSession(sessionId: string): Promise<DeleteSessionResponse>;
  /** Rebuilds one failed tab. The tab_ready or tab_failed event finishes it. */
  retryTab(sessionId: string, tab: Tab): Promise<RetryTabResponse>;
  /** Locks a tab and returns its score. Repeating it returns the same result. 409 with no answered card. */
  submitTab(sessionId: string, tab: Tab): Promise<SubmitTabResponse>;
  /** Moves the session to the newest ready resume index. 409 when there is none newer. */
  refreshIndex(sessionId: string): Promise<IndexRefreshResponse>;
  /** Starts grading. The result arrives as a `grading_complete` event. */
  grade(sessionId: string): Promise<GradeStarted>;
  /** The session's stored grades, newest first, and the trend. */
  getGrades(sessionId: string): Promise<GradesResponse>;
  /** The topics to pick from, the saved pick and the count limits. */
  getFocus(sessionId: string): Promise<FocusResponse>;
  /**
   * Saves the focus pick. While the first build waits it releases the build. For a built tab it
   * rebuilds the unanswered cards, and the response lists the tabs that rebuild.
   */
  patchFocus(sessionId: string, body: FocusBody): Promise<FocusSaveResponse>;
  /** Starts deleting the user's data. The sign-in account stays. */
  deleteProfile(): Promise<DeleteProfileResponse>;
}

/** Base64 of a file for the JSON upload routes, without building one huge string argument list. */
export async function fileToBase64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/** A readable reason when a file will not be accepted, or null when it looks fine. */
export function checkDocument(file: {
  name: string;
  size: number;
}): string | null {
  const name = file.name.toLowerCase();
  if (!FILE_EXTENSIONS.some((ext) => name.endsWith(ext)))
    return "Use a PDF, DOCX or TXT file.";
  if (file.size > MAX_FILE_BYTES) return "That file is larger than 4 MB.";
  if (file.size === 0) return "That file is empty.";
  return null;
}

export function createApi(opts: ApiOptions): Api {
  const doFetch =
    opts.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const base = opts.baseUrl.replace(/\/+$/, "");

  async function request<T>(
    method: string,
    path: string,
    body?: unknown,
  ): Promise<T> {
    const token = await opts.getToken();
    const res = await doFetch(`${base}${path}`, {
      method,
      headers: {
        Authorization: token,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }
    if (!res.ok) {
      if (res.status === 401) opts.onUnauthorized?.();
      const record = (data ?? {}) as { error?: unknown; message?: unknown };
      const reason =
        typeof record.error === "string"
          ? record.error
          : typeof record.message === "string"
            ? record.message
            : "";
      throw new ApiError(
        res.status,
        reason || `Request failed (${res.status})`,
      );
    }
    return data as T;
  }

  const enc = encodeURIComponent;

  return {
    async uploadResume(file) {
      return request("POST", "/profile/resume", {
        filename: file.name,
        content_base64: await fileToBase64(file),
      });
    },
    async createSession(jd, extra = {}) {
      const meta = {
        ...(extra.jobTitle?.trim() ? { job_title: extra.jobTitle.trim() } : {}),
        ...(extra.company?.trim() ? { company: extra.company.trim() } : {}),
      };
      if ("text" in jd)
        return request("POST", "/sessions", { jd_text: jd.text, ...meta });
      return request("POST", "/sessions", {
        filename: jd.file.name,
        content_base64: await fileToBase64(jd.file),
        ...meta,
      });
    },
    async listSessions() {
      const data = await request<
        SessionSummary[] | { sessions: SessionSummary[] }
      >("GET", "/sessions");
      return Array.isArray(data) ? data : (data?.sessions ?? []);
    },
    listCards(sessionId, tab, { includeAudio = true } = {}) {
      const query = includeAudio ? "?include_audio=true" : "";
      return request(
        "GET",
        `/sessions/${enc(sessionId)}/tabs/${enc(tab)}/cards${query}`,
      );
    },
    startAnswer(sessionId, cardId, body) {
      return request(
        "POST",
        `/sessions/${enc(sessionId)}/cards/${enc(cardId)}/answer`,
        body,
      );
    },
    async uploadRecording(ticket, file) {
      // The form goes straight to S3: no Authorization header, every field first, the file last.
      const form = new FormData();
      for (const [name, value] of Object.entries(ticket.upload.fields))
        form.append(name, value);
      form.append("file", file);
      const res = await doFetch(ticket.upload.url, {
        method: "POST",
        body: form,
      });
      if (!res.ok)
        throw new ApiError(
          res.status,
          "The recording could not be uploaded. Please try again.",
        );
    },
    requestHint(sessionId, cardId) {
      return request(
        "POST",
        `/sessions/${enc(sessionId)}/cards/${enc(cardId)}/hint`,
        {},
      );
    },
    setMode(sessionId, mode) {
      return request("PATCH", `/sessions/${enc(sessionId)}`, { mode });
    },
    renameSession(sessionId, title) {
      return request("PATCH", `/sessions/${enc(sessionId)}`, { title });
    },
    deleteSession(sessionId) {
      // The route reads no body. The user comes from the token.
      return request("DELETE", `/sessions/${enc(sessionId)}`);
    },
    retryTab(sessionId, tab) {
      // The route reads no body.
      return request(
        "POST",
        `/sessions/${enc(sessionId)}/tabs/${enc(tab)}/retry`,
      );
    },
    submitTab(sessionId, tab) {
      // The route reads no body.
      return request(
        "POST",
        `/sessions/${enc(sessionId)}/tabs/${enc(tab)}/submit`,
      );
    },
    refreshIndex(sessionId) {
      // The route reads no body.
      return request("POST", `/sessions/${enc(sessionId)}/index-refresh`);
    },
    grade(sessionId) {
      // The route reads no body.
      return request("POST", `/sessions/${enc(sessionId)}/grade`);
    },
    getGrades(sessionId) {
      return request("GET", `/sessions/${enc(sessionId)}/grades`);
    },
    getFocus(sessionId) {
      return request("GET", `/sessions/${enc(sessionId)}/focus`);
    },
    patchFocus(sessionId, body) {
      return request("PATCH", `/sessions/${enc(sessionId)}`, body);
    },
    deleteProfile() {
      // The route reads no body. The user comes from the token.
      return request("DELETE", "/profile");
    },
  };
}
