import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { EvaluatedEvent } from "../api/types";
import { MAX_RECORDING_SECONDS } from "../audio/useRecorder";
import { Practice } from "../pages/Practice";
import { StoreProvider } from "../state/StoreContext";
import { createAppStore } from "../state/store";
import { cardsResponse, fakeApi, makeCard } from "../test/fakes";
import { FeedbackPanel } from "./FeedbackPanel";
import { HintButton } from "./HintButton";
import { Recorder } from "./Recorder";

const evaluated = (over: Partial<EvaluatedEvent> = {}): EvaluatedEvent => ({
  session_id: "s1",
  card_id: "c1",
  attempt_id: "a1",
  status: "evaluated",
  outcome: "failed",
  score: 40,
  feedback: "You missed the main idea.",
  criteria_met: ["MET-POINT"],
  criteria_missed: ["MISSED-POINT"],
  follow_up_card: null,
  ...over,
});

describe("FeedbackPanel", () => {
  it("never lists criteria for a card that was not cleared", () => {
    render(
      <FeedbackPanel
        mode="learning"
        result={evaluated()}
        failure={undefined}
        waiting={false}
      />,
    );
    expect(screen.getByText("You missed the main idea.")).toBeInTheDocument();
    expect(screen.queryByText("MISSED-POINT")).toBeNull();
    expect(screen.queryByText("MET-POINT")).toBeNull();
  });

  it("lists what was covered for a cleared card, never what was missed", () => {
    render(
      <FeedbackPanel
        mode="learning"
        result={evaluated({ outcome: "cleared", score: 90 })}
        failure={undefined}
        waiting={false}
      />,
    );
    expect(screen.getByText("MET-POINT")).toBeInTheDocument();
    expect(screen.queryByText("MISSED-POINT")).toBeNull();
  });

  it("shows no feedback in Grill mode", () => {
    render(
      <FeedbackPanel
        mode="grill"
        result={evaluated()}
        failure={undefined}
        waiting={false}
      />,
    );
    expect(screen.queryByText("You missed the main idea.")).toBeNull();
    expect(screen.getByText(/held until the end/)).toBeInTheDocument();
  });
});

describe("HintButton", () => {
  it("is hidden in Grill mode", () => {
    const { container } = render(
      <HintButton card={makeCard("c1")} mode="grill" onRequest={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("asks for the hint and shows it in Learning mode", async () => {
    const onRequest = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <HintButton
        card={makeCard("c1")}
        mode="learning"
        onRequest={onRequest}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a hint" }));
    expect(onRequest).toHaveBeenCalled();
    rerender(
      <HintButton
        card={makeCard("c1", { hint_used: true })}
        mode="learning"
        hintText="Think about keys."
        onRequest={onRequest}
      />,
    );
    expect(screen.getByText("Think about keys.")).toBeInTheDocument();
    expect(
      screen.getByText("You used a hint on this card."),
    ).toBeInTheDocument();
  });
});

class FakeRecorder {
  static isTypeSupported = (t: string) => t === "audio/webm;codecs=opus";
  state: "inactive" | "recording" = "inactive";
  mimeType = "audio/webm;codecs=opus";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({
      data: new Blob(["sound"], { type: this.mimeType }),
    });
    this.onstop?.();
  }
}

const stream = {
  getTracks: () => [{ stop: vi.fn() }],
} as unknown as MediaStream;

describe("Recorder", () => {
  it("explains how to enable a blocked microphone", async () => {
    const getUserMedia = vi
      .fn()
      .mockRejectedValue(
        Object.assign(new Error("no"), { name: "NotAllowedError" }),
      );
    render(
      <Recorder
        busy={false}
        onSubmit={vi.fn()}
        deps={{ getUserMedia, MediaRecorderImpl: FakeRecorder as never }}
      />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Start recording" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /allow the microphone/i,
    );
  });

  it("records, allows a re-record and submits", async () => {
    vi.stubGlobal(
      "URL",
      Object.assign(URL, {
        createObjectURL: () => "blob:x",
        revokeObjectURL: () => {},
      }),
    );
    let clock = 0;
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <Recorder
        busy={false}
        onSubmit={onSubmit}
        deps={{
          getUserMedia: async () => stream,
          MediaRecorderImpl: FakeRecorder as never,
          now: () => clock,
        }}
      />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Start recording" }),
    );
    clock = 5000;
    await userEvent.click(
      screen.getByRole("button", { name: "Stop recording" }),
    );
    expect(screen.getByRole("timer")).toHaveTextContent("0:05");
    expect(
      screen.getByRole("button", { name: "Record again" }),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Submit answer" }),
    );
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        contentType: "audio/webm",
        durationSeconds: 5,
      }),
    );
  });

  it("stops by itself at 3 minutes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let clock = 0;
    render(
      <Recorder
        busy={false}
        onSubmit={vi.fn()}
        deps={{
          getUserMedia: async () => stream,
          MediaRecorderImpl: FakeRecorder as never,
          now: () => clock,
        }}
      />,
    );
    await act(async () =>
      screen.getByRole("button", { name: "Start recording" }).click(),
    );
    clock = MAX_RECORDING_SECONDS * 1000 + 10;
    await act(async () => {
      vi.advanceTimersByTime(300);
    });
    expect(screen.getByRole("timer")).toHaveTextContent("3:00");
    expect(
      screen.getByRole("button", { name: "Submit answer" }),
    ).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe("Practice tab states", () => {
  async function renderTab(status: "provisioning" | "failed" | "ready" | null) {
    const api = fakeApi({
      listCards: vi
        .fn()
        .mockImplementation(async (_id, tab) =>
          cardsResponse(
            tab,
            status === "ready" ? [makeCard("c1"), makeCard("c2")] : [],
            "learning",
            status,
          ),
        ),
    });
    const store = createAppStore(api);
    await store.getState().selectSession("s1");
    render(
      <StoreProvider store={store}>
        <Practice tab="technical" />
      </StoreProvider>,
    );
    return api;
  }

  it("shows a loading state while provisioning", async () => {
    await renderTab("provisioning");
    expect(screen.getByText("Building your Technical tab")).toBeInTheDocument();
  });

  it("shows the failed state with an enabled retry that starts the rebuild", async () => {
    const api = await renderTab("failed");
    expect(
      screen.getByText("The Technical tab could not be built"),
    ).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Retry this tab" });
    expect(button).toBeEnabled();
    expect(screen.queryByText(/not available yet/)).toBeNull();
    await userEvent.click(button);
    expect(api.retryTab).toHaveBeenCalledWith("s1", "technical");
    expect(
      await screen.findByText("Building your Technical tab"),
    ).toBeInTheDocument();
  });

  it("shows a plain error and keeps the retry usable when it fails", async () => {
    const api = await renderTab("failed");
    api.retryTab.mockRejectedValueOnce(new ApiError(500, "internal error"));
    await userEvent.click(
      screen.getByRole("button", { name: "Retry this tab" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "internal error",
    );
    expect(
      screen.getByRole("button", { name: "Retry this tab" }),
    ).toBeEnabled();
  });

  it("shows one card with its text, audio button and progress", async () => {
    await renderTab("ready");
    expect(
      screen.getByText("Question c1?", { selector: "#card-prompt" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Play the question" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute(
      "aria-valuetext",
      "0 of 2 cards done",
    );
  });
});
