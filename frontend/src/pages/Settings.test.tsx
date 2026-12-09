import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { fakeApi } from "../test/fakes";
import { Settings } from "./Settings";

function renderSettings(over: Partial<Parameters<typeof Settings>[0]> = {}) {
  const props = {
    api: fakeApi(),
    onDeleted: vi.fn(),
    onBack: vi.fn(),
    signOutDelayMs: 5000,
    ...over,
  };
  render(<Settings {...props} />);
  return props;
}

afterEach(() => {
  vi.useRealTimers();
});

describe("Settings: delete my data", () => {
  it("says what is removed and that the sign-in account stays", () => {
    renderSettings();
    expect(screen.getByRole("heading", { name: "Delete my data" })).toBeInTheDocument();
    expect(screen.getByText("your recorded answers, transcripts and feedback")).toBeInTheDocument();
    expect(screen.getByText(/Your sign-in account stays/)).toBeInTheDocument();
  });

  it("needs the typed word before it will delete, and focus moves into the field", async () => {
    const user = userEvent.setup();
    const { api } = renderSettings();
    await user.click(screen.getByRole("button", { name: "Delete my data" }));
    const field = screen.getByLabelText("Type DELETE to confirm");
    expect(field).toHaveFocus();
    const confirm = screen.getByRole("button", { name: "Delete everything" });
    expect(confirm).toBeDisabled();
    await user.type(field, "DELET");
    expect(confirm).toBeDisabled();
    await user.keyboard("{Enter}");
    expect(api.deleteProfile).not.toHaveBeenCalled();
    await user.type(field, "E");
    expect(confirm).toBeEnabled();
  });

  it("Cancel closes the form, clears the word and puts focus back", async () => {
    const user = userEvent.setup();
    renderSettings();
    await user.click(screen.getByRole("button", { name: "Delete my data" }));
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    const start = screen.getByRole("button", { name: "Delete my data" });
    expect(start).toHaveFocus();
    await user.click(start);
    expect(screen.getByLabelText("Type DELETE to confirm")).toHaveValue("");
  });

  it("shows progress, then done with focus on the result, then signs out", async () => {
    let finish: (v: unknown) => void = () => {};
    const api = fakeApi({
      deleteProfile: vi.fn().mockImplementation(() => new Promise((resolve) => (finish = resolve))),
    });
    const user = userEvent.setup();
    const { onDeleted } = renderSettings({ api });
    await user.click(screen.getByRole("button", { name: "Delete my data" }));
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "delete");
    await user.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(screen.getByRole("button", { name: "Deleting…" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Starting the deletion…");
    expect(api.deleteProfile).toHaveBeenCalledTimes(1);

    vi.useFakeTimers();
    await act(async () => finish({ status: "deleting" }));
    const heading = screen.getByRole("heading", { name: "Your data is being deleted" });
    expect(heading).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("finishes in the background");
    expect(onDeleted).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(5000));
    expect(onDeleted).toHaveBeenCalledTimes(1);
  });

  it("Sign out now signs out straight away", async () => {
    const user = userEvent.setup();
    const { onDeleted } = renderSettings({ signOutDelayMs: 60_000 });
    await user.click(screen.getByRole("button", { name: "Delete my data" }));
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    await user.click(screen.getByRole("button", { name: "Delete everything" }));
    await user.click(await screen.findByRole("button", { name: "Sign out now" }));
    expect(onDeleted).toHaveBeenCalledTimes(1);
  });

  it("a failed request says nothing was removed and lets the user try again", async () => {
    const api = fakeApi({ deleteProfile: vi.fn().mockRejectedValue(new ApiError(500, "internal error")) });
    const user = userEvent.setup();
    const { onDeleted } = renderSettings({ api });
    await user.click(screen.getByRole("button", { name: "Delete my data" }));
    await user.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    await user.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was removed");
    expect(screen.getByRole("button", { name: "Delete everything" })).toBeEnabled();
    expect(onDeleted).not.toHaveBeenCalled();
  });

  it("Back to practice leaves without deleting", async () => {
    const user = userEvent.setup();
    const { api, onBack } = renderSettings();
    await user.click(screen.getByRole("button", { name: "Back to practice" }));
    expect(onBack).toHaveBeenCalledTimes(1);
    expect(api.deleteProfile).not.toHaveBeenCalled();
  });
});
