import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { SessionSummary } from "../api/types";
import { SessionPicker, sessionLabel } from "./SessionPicker";

const A: SessionSummary = {
  session_id: "a",
  job_title: "Senior Backend Engineer",
  company: "Acme",
  last_active_at: "2026-03-03T10:00:00Z",
};
const B: SessionSummary = {
  session_id: "b",
  job_title: "Data Engineer",
  company: "Globex",
  title: "Globex loop",
  last_active_at: "2026-03-02T10:00:00Z",
};

function Harness({
  onRename = vi.fn().mockResolvedValue(undefined),
  onDelete = vi.fn().mockResolvedValue(undefined),
  initial = [A, B],
}: {
  onRename?: (id: string, title: string) => Promise<void>;
  onDelete?: (id: string) => Promise<void>;
  initial?: SessionSummary[];
}) {
  const [sessions, setSessions] = useState(initial);
  return (
    <SessionPicker
      sessions={sessions}
      value="a"
      onSelect={vi.fn()}
      onNew={vi.fn()}
      onRename={async (id, title) => {
        await onRename(id, title);
        setSessions((rows) =>
          rows.map((r) => (r.session_id === id ? { ...r, title } : r)),
        );
      }}
      onDelete={async (id) => {
        await onDelete(id);
        setSessions((rows) => rows.filter((r) => r.session_id !== id));
      }}
    />
  );
}

async function openPicker(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: /session/i }));
}

const kebab = (name: RegExp) => screen.getByRole("button", { name });

describe("session label", () => {
  it("shows the title when there is one, else the job title at the company", () => {
    expect(sessionLabel(A)).toBe("Senior Backend Engineer at Acme");
    expect(sessionLabel(B)).toBe("Globex loop");
    expect(sessionLabel({ ...B, title: "   " })).toBe(
      "Data Engineer at Globex",
    );
    expect(sessionLabel({ ...A, company: "" })).toBe("Senior Backend Engineer");
  });
});

describe("row menu", () => {
  it("is a menu button that announces itself and opens with Enter", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await openPicker(user);
    const button = kebab(/actions for senior backend engineer at acme/i);
    expect(button).toHaveAttribute("aria-haspopup", "menu");
    expect(button).toHaveAttribute("aria-expanded", "false");
    button.focus();
    await user.keyboard("{Enter}");
    expect(button).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("menu", {
      name: /actions for senior backend/i,
    });
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((i) => i.textContent),
    ).toEqual(["Rename", "Delete"]);
    expect(screen.getByRole("menuitem", { name: "Rename" })).toHaveFocus();
  });

  it("opens on the last item with ArrowUp and moves with arrows, Home and End, wrapping", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await openPicker(user);
    kebab(/actions for senior/i).focus();
    await user.keyboard("{ArrowUp}");
    expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Rename" })).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
    await user.keyboard("{Home}");
    expect(screen.getByRole("menuitem", { name: "Rename" })).toHaveFocus();
    await user.keyboard("{End}");
    expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
  });

  it("Escape closes the menu, returns focus to its button and leaves the picker open", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await openPicker(user);
    const button = kebab(/actions for senior/i);
    button.focus();
    await user.keyboard("{ArrowDown}{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.getByRole("button", { name: /session/i, expanded: true }),
    ).toBeInTheDocument();
    // A second Escape closes the picker, as before.
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: /^session/i })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("closes on a click outside it and on Tab", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    expect(screen.getByRole("menu")).toBeInTheDocument();
    await user.click(screen.getByRole("heading", { name: /your sessions/i }));
    expect(screen.queryByRole("menu")).toBeNull();
    await user.click(kebab(/actions for senior/i));
    await user.keyboard("{Tab}");
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("rename", () => {
  it("edits in place with a live count, saves on Enter and shows the new name", async () => {
    const user = userEvent.setup();
    const onRename = vi.fn().mockResolvedValue(undefined);
    render(<Harness onRename={onRename} />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    const input = screen.getByRole("textbox", { name: /session name/i });
    expect(input).toHaveFocus();
    expect(input).toHaveValue("Senior Backend Engineer at Acme");
    await user.clear(input);
    expect(screen.getByText(/0 of 80 characters/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(input, "  Acme final round  ");
    expect(screen.getByText(/16 of 80 characters/)).toBeInTheDocument();
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(onRename).toHaveBeenCalledWith("a", "Acme final round"),
    );
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    expect(screen.getAllByText("Acme final round").length).toBeGreaterThan(0);
    await waitFor(() =>
      expect(kebab(/actions for acme final round/i)).toHaveFocus(),
    );
  });

  it("Escape cancels without saving and returns focus to the menu button", async () => {
    const user = userEvent.setup();
    const onRename = vi.fn();
    render(<Harness onRename={onRename} />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    await user.type(screen.getByRole("textbox"), " extra");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(onRename).not.toHaveBeenCalled();
    await waitFor(() => expect(kebab(/actions for senior/i)).toHaveFocus());
    // The picker is still open.
    expect(screen.getByRole("button", { name: /^session/i })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("blocks a name over 80 characters and says so", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    const input = screen.getByRole("textbox");
    await user.clear(input);
    await user.click(input);
    await user.paste("x".repeat(81));
    expect(
      screen.getByText(/81 of 80 characters \(too long\)/),
    ).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  it("keeps the form open and shows the server's reason when the save fails", async () => {
    const user = userEvent.setup();
    const onRename = vi
      .fn()
      .mockRejectedValue(
        new ApiError(400, "title cannot contain control characters"),
      );
    render(<Harness onRename={onRename} />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    await user.type(screen.getByRole("textbox"), "!{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "title cannot contain control characters",
    );
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  it("makes no request when the name did not change", async () => {
    const user = userEvent.setup();
    const onRename = vi.fn();
    render(<Harness onRename={onRename} />);
    await openPicker(user);
    await user.click(kebab(/actions for senior/i));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    expect(onRename).not.toHaveBeenCalled();
  });
});

describe("delete", () => {
  async function openDelete(user: ReturnType<typeof userEvent.setup>) {
    await openPicker(user);
    await user.click(kebab(/actions for globex loop/i));
    await user.click(screen.getByRole("menuitem", { name: "Delete" }));
    return screen.getByRole("dialog", { name: /delete this session/i });
  }

  it("asks first, names the session and says what goes and that it cannot be undone", async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn().mockResolvedValue(undefined);
    render(<Harness onDelete={onDelete} />);
    const dialog = await openDelete(user);
    expect(within(dialog).getByText("Globex loop")).toBeInTheDocument();
    expect(dialog).toHaveTextContent(
      /cards, your recorded answers and its grades/i,
    );
    expect(dialog).toHaveTextContent(/cannot be undone/i);
    expect(dialog).toHaveTextContent(/resume and your other sessions stay/i);
    expect(
      within(dialog).getByRole("button", { name: "Cancel" }),
    ).toHaveFocus();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("Cancel and Escape close it without deleting and put focus back on the menu button", async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn();
    render(<Harness onDelete={onDelete} />);
    await openDelete(user);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() =>
      expect(kebab(/actions for globex loop/i)).toHaveFocus(),
    );
    // The picker is still open behind it.
    expect(screen.getByRole("button", { name: /^session/i })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await user.click(kebab(/actions for globex loop/i));
    await user.click(screen.getByRole("menuitem", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("keeps Tab inside the dialog", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const dialog = await openDelete(user);
    const remove = within(dialog).getByRole("button", {
      name: "Delete session",
    });
    const cancel = within(dialog).getByRole("button", { name: "Cancel" });
    cancel.focus();
    await user.tab();
    expect(remove).toHaveFocus();
    await user.tab();
    expect(cancel).toHaveFocus();
    await user.tab({ shift: true });
    expect(remove).toHaveFocus();
  });

  it("shows a pending state, ignores a second click, then the row disappears", async () => {
    const user = userEvent.setup();
    let finish: () => void = () => {};
    const onDelete = vi
      .fn()
      .mockImplementation(
        () => new Promise<void>((resolve) => (finish = resolve)),
      );
    render(<Harness onDelete={onDelete} />);
    const dialog = await openDelete(user);
    const remove = within(dialog).getByRole("button", {
      name: "Delete session",
    });
    await user.click(remove);
    expect(
      await within(dialog).findByRole("button", { name: "Deleting…" }),
    ).toHaveAttribute("aria-busy", "true");
    await user.click(within(dialog).getByRole("button", { name: "Deleting…" }));
    await user.keyboard("{Escape}");
    expect(onDelete).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    finish();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText("Globex loop")).toBeNull();
    expect(screen.getByText("Senior Backend Engineer")).toBeInTheDocument();
  });

  it("keeps the session and says so when the server refuses", async () => {
    const user = userEvent.setup();
    const onDelete = vi
      .fn()
      .mockRejectedValue(new ApiError(500, "internal error"));
    render(<Harness onDelete={onDelete} />);
    const dialog = await openDelete(user);
    await user.click(
      within(dialog).getByRole("button", { name: "Delete session" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      /internal error/,
    );
    expect(
      within(dialog).getByRole("button", { name: "Delete session" }),
    ).toBeEnabled();
    expect(screen.getAllByText("Globex loop").length).toBeGreaterThan(0);
  });
});
