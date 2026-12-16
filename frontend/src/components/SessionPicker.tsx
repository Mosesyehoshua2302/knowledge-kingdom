import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { ApiError } from "../api/client";
import { MAX_TITLE_CHARS, TABS, type SessionSummary } from "../api/types";
import { sessionLabel } from "../state/sessionLabel";
import { DeleteSessionDialog } from "./DeleteSessionDialog";

export { sessionLabel };

export function lastActive(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";
  const days = Math.floor((now.getTime() - then.getTime()) / 86_400_000);
  if (days <= 0) return "Active today";
  if (days === 1) return "Active yesterday";
  if (days < 30) return `Active ${days} days ago`;
  return `Active ${then.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
}

export function tabSummary(s: SessionSummary): string {
  if (!s.tab_status) return "";
  const ready = TABS.filter((t) =>
    ["ready", "in_progress", "complete", "submitted"].includes(
      s.tab_status?.[t] ?? "",
    ),
  ).length;
  return `${ready} of ${TABS.length} tabs ready`;
}

function initials(s: SessionSummary): string {
  const source = s.company || s.job_title || "?";
  return source.trim().slice(0, 1).toUpperCase();
}

/** The job line under a name the user chose. Without a name the row shows the company instead. */
function jobLine(s: SessionSummary): string {
  const job = s.job_title || "Untitled role";
  return s.company ? `${job} at ${s.company}` : job;
}

function reason(e: unknown, fallback: string): string {
  return e instanceof ApiError && e.message ? e.message : fallback;
}

interface Props {
  sessions: SessionSummary[];
  value: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  /** Saves a new name. Rejects with an ApiError whose message says why it was refused. */
  onRename: (id: string, title: string) => Promise<void>;
  /** Deletes the session. Resolves once the server accepts it. */
  onDelete: (id: string) => Promise<void>;
  /** Opens Change focus for the open session. Left out while its first build waits for a pick. */
  onChangeFocus?: () => void;
}

/** A disclosure that opens a list of past job sessions, with a last row for a new one. */
export function SessionPicker({
  sessions,
  value,
  onSelect,
  onNew,
  onRename,
  onDelete,
  onChangeFocus,
}: Props) {
  const [open, setOpen] = useState(false);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const listId = useId();
  const button = useRef<HTMLButtonElement | null>(null);
  const wrap = useRef<HTMLDivElement | null>(null);
  const title = useRef<HTMLHeadingElement | null>(null);
  const kebabs = useRef(new Map<string, HTMLButtonElement>());
  // Escape and outside clicks belong to whatever is open on top of the panel first.
  const layered = useRef(false);
  useEffect(() => {
    layered.current =
      menuFor !== null || editing !== null || confirming !== null;
  }, [menuFor, editing, confirming]);
  const current = sessions.find((s) => s.session_id === value);
  const target = sessions.find((s) => s.session_id === confirming);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !layered.current) {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onClick = (e: MouseEvent) => {
      if (layered.current && confirming !== null) return;
      if (wrap.current && !wrap.current.contains(e.target as Node)) {
        setOpen(false);
        setMenuFor(null);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open, confirming]);

  const choose = (fn: () => void) => {
    setOpen(false);
    fn();
    button.current?.focus();
  };

  const focusKebab = (id: string) =>
    // After the next render, when the row is back in its normal state.
    window.setTimeout(() => kebabs.current.get(id)?.focus(), 0);

  async function confirmDelete() {
    if (!confirming || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await onDelete(confirming);
      setConfirming(null);
      setDeleting(false);
      // The row is gone, so the list heading is the nearest steady place for focus.
      window.setTimeout(() => title.current?.focus(), 0);
    } catch (e) {
      setDeleting(false);
      setDeleteError(
        reason(
          e,
          "The session could not be deleted. Nothing was removed. Please try again.",
        ),
      );
    }
  }

  return (
    <div className="session-picker" ref={wrap}>
      <button
        ref={button}
        type="button"
        className="picker-button"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="picker-label">Session</span>
        <span className="picker-value">
          {current ? sessionLabel(current) : "Choose a session"}
        </span>
      </button>
      <div id={listId} className="picker-panel" hidden={!open}>
        <h2 className="picker-title" ref={title} tabIndex={-1}>
          Your sessions
        </h2>
        <p className="picker-sub">
          Pick a job to keep practicing, or start a new one.
        </p>
        <ul className="rows" aria-label="Your sessions">
          {sessions.map((s) => {
            const selected = s.session_id === value;
            const status = tabSummary(s);
            const named = Boolean(s.title?.trim());
            if (editing === s.session_id) {
              return (
                <li key={s.session_id} className="row-item">
                  <RenameForm
                    initial={sessionLabel(s)}
                    onSave={async (next) => {
                      if (next !== sessionLabel(s))
                        await onRename(s.session_id, next);
                      setEditing(null);
                      focusKebab(s.session_id);
                    }}
                    onCancel={() => {
                      setEditing(null);
                      focusKebab(s.session_id);
                    }}
                  />
                </li>
              );
            }
            return (
              <li
                key={s.session_id}
                className={`row-item${menuFor === s.session_id ? " row-item-open" : ""}`}
              >
                <button
                  type="button"
                  className="row"
                  aria-current={selected ? "true" : undefined}
                  onClick={() => choose(() => onSelect(s.session_id))}
                >
                  <span className="row-icon" aria-hidden="true">
                    {initials(s)}
                  </span>
                  <span className="row-text">
                    <span className="row-primary">
                      {named ? s.title : s.job_title || "Untitled role"}
                    </span>
                    <span className="row-secondary">
                      {named ? jobLine(s) : s.company || "Company not set"}
                    </span>
                    <span className="row-status">
                      {lastActive(s.last_active_at)}
                      {status ? ` · ${status}` : ""}
                      {selected ? " · Open now" : ""}
                    </span>
                  </span>
                </button>
                <RowMenu
                  label={sessionLabel(s)}
                  open={menuFor === s.session_id}
                  buttonRef={(el) => {
                    if (el) kebabs.current.set(s.session_id, el);
                    else kebabs.current.delete(s.session_id);
                  }}
                  onOpen={() => setMenuFor(s.session_id)}
                  onClose={() => setMenuFor(null)}
                  onChangeFocus={
                    selected && onChangeFocus
                      ? () => {
                          setMenuFor(null);
                          setOpen(false);
                          onChangeFocus();
                        }
                      : undefined
                  }
                  onRename={() => {
                    setMenuFor(null);
                    setEditing(s.session_id);
                  }}
                  onDelete={() => {
                    setMenuFor(null);
                    setDeleteError(null);
                    setConfirming(s.session_id);
                  }}
                />
              </li>
            );
          })}
          <li>
            <button
              type="button"
              className="row row-new"
              onClick={() => choose(onNew)}
            >
              <span className="row-icon row-icon-plus" aria-hidden="true">
                +
              </span>
              <span className="row-text">
                <span className="row-primary">New job description</span>
                <span className="row-secondary">
                  Start a session for another role
                </span>
              </span>
            </button>
          </li>
        </ul>
      </div>
      {target ? (
        <DeleteSessionDialog
          name={sessionLabel(target)}
          busy={deleting}
          error={deleteError}
          onConfirm={() => void confirmDelete()}
          onCancel={() => {
            if (deleting) return;
            const id = target.session_id;
            setConfirming(null);
            setDeleteError(null);
            focusKebab(id);
          }}
        />
      ) : null}
    </div>
  );
}

/**
 * The ⋮ button and its menu, following the menu button pattern: the button announces a menu and
 * whether it is open, arrow keys move between items, Escape closes and returns focus to the button.
 */
function RowMenu({
  label,
  open,
  buttonRef,
  onOpen,
  onClose,
  onChangeFocus,
  onRename,
  onDelete,
}: {
  label: string;
  open: boolean;
  buttonRef: (el: HTMLButtonElement | null) => void;
  onOpen: () => void;
  onClose: () => void;
  /** Only on the open session's row, once its first build has its pick. */
  onChangeFocus?: () => void;
  onRename: () => void;
  onDelete: () => void;
}) {
  const ITEMS = [
    { label: "Rename", danger: false, run: onRename },
    ...(onChangeFocus
      ? [{ label: "Change focus", danger: false, run: onChangeFocus }]
      : []),
    { label: "Delete", danger: true, run: onDelete },
  ];
  const menuId = useId();
  const root = useRef<HTMLDivElement | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  // Which item to focus when the menu opens: arrow up opens on the last one.
  const start = useRef(0);

  useEffect(() => {
    if (open) items.current[start.current]?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) onClose();
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, onClose]);

  const move = (to: number) => {
    const n = ITEMS.length;
    items.current[((to % n) + n) % n]?.focus();
  };

  const onTriggerKey = (e: ReactKeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      start.current = e.key === "ArrowUp" ? ITEMS.length - 1 : 0;
      onOpen();
    }
  };

  const onItemKey = (e: ReactKeyboardEvent, index: number) => {
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        move(index + 1);
        break;
      case "ArrowUp":
        e.preventDefault();
        move(index - 1);
        break;
      case "Home":
        e.preventDefault();
        move(0);
        break;
      case "End":
        e.preventDefault();
        move(ITEMS.length - 1);
        break;
      case "Escape":
        // Closes the menu only. The picker stays open behind it.
        e.preventDefault();
        e.stopPropagation();
        onClose();
        trigger.current?.focus();
        break;
      case "Tab":
        onClose();
        break;
    }
  };

  return (
    <div className="row-menu" ref={root}>
      <button
        type="button"
        className="row-kebab"
        ref={(el) => {
          trigger.current = el;
          buttonRef(el);
        }}
        aria-label={`Actions for ${label}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => {
          if (open) {
            onClose();
          } else {
            start.current = 0;
            onOpen();
          }
        }}
        onKeyDown={onTriggerKey}
      >
        <svg
          viewBox="0 0 4 16"
          width="4"
          height="16"
          aria-hidden="true"
          focusable="false"
        >
          <circle cx="2" cy="2" r="1.6" fill="currentColor" />
          <circle cx="2" cy="8" r="1.6" fill="currentColor" />
          <circle cx="2" cy="14" r="1.6" fill="currentColor" />
        </svg>
      </button>
      {open ? (
        <div
          id={menuId}
          className="row-menu-list"
          role="menu"
          aria-label={`Actions for ${label}`}
        >
          {ITEMS.map((item, index) => (
            <button
              key={item.label}
              ref={(el) => {
                items.current[index] = el;
              }}
              type="button"
              role="menuitem"
              tabIndex={-1}
              className={
                item.danger ? "menu-item menu-item-danger" : "menu-item"
              }
              onKeyDown={(e) => onItemKey(e, index)}
              onClick={item.run}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Edits a name in place. Enter saves, Escape cancels, and the count shows how much of the 80 is used. */
function RenameForm({
  initial,
  onSave,
  onCancel,
}: {
  initial: string;
  onSave: (title: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [text, setText] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement | null>(null);
  const form = useRef<HTMLFormElement | null>(null);
  const inputId = useId();
  const countId = useId();
  const errorId = useId();
  const trimmed = text.trim();
  const over = trimmed.length > MAX_TITLE_CHARS;
  const invalid = trimmed.length === 0 || over;

  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);

  // Escape cancels. A native listener on the form, so it also stops the picker behind from closing.
  const latest = useRef({ saving, onCancel });
  useEffect(() => {
    latest.current = { saving, onCancel };
  }, [saving, onCancel]);
  useEffect(() => {
    const el = form.current;
    if (!el) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      if (!latest.current.saving) latest.current.onCancel();
    };
    el.addEventListener("keydown", onKey);
    return () => el.removeEventListener("keydown", onKey);
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (invalid || saving) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(trimmed);
    } catch (err) {
      setSaving(false);
      setError(reason(err, "The name could not be saved. Please try again."));
    }
  }

  return (
    <form
      ref={form}
      className="row-edit"
      onSubmit={(e) => void submit(e)}
      aria-busy={saving}
      noValidate
    >
      <label htmlFor={inputId} className="row-edit-label">
        Session name
      </label>
      <input
        ref={input}
        id={inputId}
        type="text"
        autoComplete="off"
        spellCheck={false}
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-invalid={over || error ? true : undefined}
        aria-describedby={`${countId}${error ? ` ${errorId}` : ""}`}
      />
      <p
        id={countId}
        className={`row-edit-count${over ? " over" : ""}`}
        aria-live="polite"
      >
        {trimmed.length} of {MAX_TITLE_CHARS} characters
        {over ? " (too long)" : trimmed.length === 0 ? " (add a name)" : ""}
      </p>
      {error ? (
        <p id={errorId} className="error-text" role="alert">
          {error}
        </p>
      ) : null}
      <div className="button-row">
        <button
          type="submit"
          className="btn btn-primary"
          disabled={invalid || saving}
        >
          {saving ? "Saving…" : "Save"}
        </button>
        <button
          type="button"
          className="btn"
          onClick={onCancel}
          disabled={saving}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
