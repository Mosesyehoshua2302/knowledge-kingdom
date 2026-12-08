import { useEffect, useId, useRef, useState } from "react";
import { TABS, type SessionSummary } from "../api/types";

export function sessionLabel(s: SessionSummary): string {
  const title = s.job_title || "Untitled role";
  return s.company ? `${title} at ${s.company}` : title;
}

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
    ["ready", "in_progress", "complete"].includes(s.tab_status?.[t] ?? ""),
  ).length;
  return `${ready} of ${TABS.length} tabs ready`;
}

function initials(s: SessionSummary): string {
  const source = s.company || s.job_title || "?";
  return source.trim().slice(0, 1).toUpperCase();
}

interface Props {
  sessions: SessionSummary[];
  value: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
}

/** A disclosure that opens a list of past job sessions, with a last row for a new one. */
export function SessionPicker({ sessions, value, onSelect, onNew }: Props) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const button = useRef<HTMLButtonElement | null>(null);
  const wrap = useRef<HTMLDivElement | null>(null);
  const current = sessions.find((s) => s.session_id === value);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onClick = (e: MouseEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  const choose = (fn: () => void) => {
    setOpen(false);
    fn();
    button.current?.focus();
  };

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
        <h2 className="picker-title">Your sessions</h2>
        <p className="picker-sub">
          Pick a job to keep practicing, or start a new one.
        </p>
        <ul className="rows" aria-label="Your sessions">
          {sessions.map((s) => {
            const selected = s.session_id === value;
            const status = tabSummary(s);
            return (
              <li key={s.session_id}>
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
                      {s.job_title || "Untitled role"}
                    </span>
                    <span className="row-secondary">
                      {s.company || "Company not set"}
                    </span>
                    <span className="row-status">
                      {lastActive(s.last_active_at)}
                      {status ? ` · ${status}` : ""}
                      {selected ? " · Open now" : ""}
                    </span>
                  </span>
                </button>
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
    </div>
  );
}
