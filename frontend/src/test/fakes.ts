import { vi } from "vitest";
import type { Api } from "../api/client";
import type {
  CardView,
  CardsResponse,
  Mode,
  Tab,
  TabStatus,
} from "../api/types";

export function makeCard(id: string, over: Partial<CardView> = {}): CardView {
  return {
    card_id: id,
    card_type: "technical",
    tab: "technical",
    difficulty: "intermediate",
    prompt_content: `Question ${id}?`,
    hint_used: false,
    parent_card_id: null,
    status: "not_started",
    hint_available: true,
    prompt_audio_url: `https://audio.test/${id}.mp3`,
    ...over,
  };
}

export function cardsResponse(
  tab: Tab,
  cards: CardView[],
  mode: Mode = "learning",
  status: TabStatus | null = "ready",
): CardsResponse {
  return { session_id: "s1", tab, mode, tab_status: status, cards };
}

/** An Api where every method is a mock. Tabs other than `technical` come back empty and ready. */
export function fakeApi(
  over: Partial<Record<keyof Api, unknown>> = {},
): Api & Record<keyof Api, ReturnType<typeof vi.fn>> {
  const api = {
    uploadResume: vi
      .fn()
      .mockResolvedValue({ resume_version: 1, status: "indexing" }),
    createSession: vi.fn().mockResolvedValue({
      session_id: "s2",
      job_title: "Dev",
      company: "Co",
      status: "indexing",
    }),
    listSessions: vi.fn().mockResolvedValue([
      {
        session_id: "s1",
        job_title: "Backend Engineer",
        company: "Acme",
        last_active_at: "2026-03-02T00:00:00Z",
      },
    ]),
    listCards: vi
      .fn()
      .mockImplementation(async (_id: string, tab: Tab) =>
        cardsResponse(
          tab,
          tab === "technical" ? [makeCard("c1"), makeCard("c2")] : [],
        ),
      ),
    startAnswer: vi.fn().mockResolvedValue({
      attempt_id: "a1",
      upload: {
        method: "POST",
        url: "https://s3.test/",
        fields: { key: "k" },
        expires_in: 300,
      },
      limits: { max_bytes: 10485760, max_seconds: 180 },
    }),
    uploadRecording: vi.fn().mockResolvedValue(undefined),
    requestHint: vi.fn().mockResolvedValue({
      card_id: "c1",
      hint: "Think about keys.",
      hint_used: true,
    }),
    setMode: vi.fn().mockImplementation(async (id: string, mode: Mode) => ({
      session_id: id,
      mode,
    })),
    retryTab: vi.fn().mockImplementation(async (id: string, tab: Tab) => ({
      session_id: id,
      tabs: [tab],
      status: "provisioning",
    })),
    grade: vi.fn().mockImplementation(async (id: string) => ({
      session_id: id,
      status: "grading",
      graded_at: "2026-03-01T10:00:00.000001Z",
    })),
    refreshIndex: vi.fn().mockImplementation(async (id: string) => ({
      session_id: id,
      index_version: 2,
    })),
    getGrades: vi.fn().mockImplementation(async (id: string) => ({
      session_id: id,
      grades: [],
      trend: [],
    })),
    getFocus: vi.fn().mockResolvedValue({
      status: "chosen",
      topics: {},
      selected: {},
      counts: {},
      defaults: { count: 10, min: 4, max: 24 },
    }),
    patchFocus: vi
      .fn()
      .mockImplementation(async (id: string) => ({ session_id: id })),
    deleteProfile: vi.fn().mockResolvedValue({ status: "deleting" }),
    renameSession: vi
      .fn()
      .mockImplementation(async (id: string, title: string) => ({
        session_id: id,
        title: title.trim(),
      })),
    submitTab: vi.fn().mockImplementation(async (id: string, tab: Tab) => ({
      session_id: id,
      tab,
      score: 70,
      answered: 1,
      skipped: 1,
      feedback: [],
    })),
    deleteSession: vi.fn().mockImplementation(async (id: string) => ({
      session_id: id,
      status: "deleting",
    })),
    ...over,
  };
  return api as never;
}
