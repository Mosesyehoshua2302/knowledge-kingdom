import { useId, useState, type KeyboardEvent } from "react";
import {
  FOCUS_TABS,
  TAB_LABELS,
  type FocusPick,
  type FocusTab,
  type FocusTopic,
  type TabStatus,
} from "../api/types";
import { useApp } from "../state/StoreContext";
import { clampCount, highCountWarning, isBuilding } from "../state/store";

type Limits = { min: number; max: number };

const EMPTY_NOTE: Record<FocusTab, string> = {
  technical:
    "No topics were found for this tab. Its cards cover the whole job description.",
  behavioral:
    "No topics were found for this tab. Its cards cover the whole job description.",
  experience:
    "No topics were found for this tab. Its cards cover your whole resume.",
};

/**
 * A card count from `min` to `max`: a number input with Fewer and More buttons. Arrow keys step,
 * Home and End jump to the limits, and anything typed is clamped when the field loses focus.
 */
export function CountStepper({
  tab,
  value,
  limits,
  disabled = false,
  describedBy,
  onChange,
}: {
  tab: FocusTab;
  value: number;
  limits: Limits;
  disabled?: boolean;
  describedBy?: string;
  onChange: (count: number) => void;
}) {
  const id = useId();
  // What the user is typing, until it is committed. Null shows the stored value.
  const [text, setText] = useState<string | null>(null);
  const label = TAB_LABELS[tab];
  const commit = () => {
    if (text === null) return;
    const n = Number(text);
    if (text.trim() !== "" && Number.isFinite(n))
      onChange(clampCount(n, limits));
    setText(null);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      setText(null);
      onChange(e.key === "Home" ? limits.min : limits.max);
    } else if (e.key === "Enter") {
      e.preventDefault();
      commit();
    }
  };
  const step = (delta: number) => {
    if (disabled) return;
    setText(null);
    onChange(clampCount(value + delta, limits));
  };
  const atMin = value <= limits.min;
  const atMax = value >= limits.max;
  return (
    <div className="stepper">
      <label htmlFor={id} className="stepper-label">
        Questions in this tab
      </label>
      <div className="stepper-row">
        <button
          type="button"
          className="btn stepper-btn"
          aria-label={`Fewer ${label} cards`}
          aria-disabled={disabled || atMin || undefined}
          onClick={() => !atMin && step(-1)}
        >
          −
        </button>
        <input
          id={id}
          aria-label={`${label} cards`}
          className="stepper-input"
          type="number"
          inputMode="numeric"
          min={limits.min}
          max={limits.max}
          step={1}
          value={text ?? String(value)}
          disabled={disabled}
          aria-describedby={describedBy}
          onChange={(e) => {
            const raw = e.target.value;
            setText(raw);
            const n = Number(raw);
            // Arrow keys and whole numbers in range take effect at once. Anything else waits for blur.
            if (
              raw !== "" &&
              Number.isInteger(n) &&
              n >= limits.min &&
              n <= limits.max
            )
              onChange(n);
          }}
          onBlur={commit}
          onKeyDown={onKeyDown}
        />
        <button
          type="button"
          className="btn stepper-btn"
          aria-label={`More ${label} cards`}
          aria-disabled={disabled || atMax || undefined}
          onClick={() => !atMax && step(1)}
        >
          +
        </button>
      </div>
      <p className="stepper-range mono-note">
        {limits.min} to {limits.max}
      </p>
      <p className="sr-only" role="status">
        {value} {label} cards
      </p>
    </div>
  );
}

function TopicColumn({
  tab,
  topics,
  pick,
  limits,
  locked,
  note,
  onToggle,
  onCount,
}: {
  tab: FocusTab;
  topics: FocusTopic[];
  pick: FocusPick;
  limits: Limits;
  locked: string | null;
  note: string | null;
  onToggle: (topicId: string) => void;
  onCount: (count: number) => void;
}) {
  const warnId = useId();
  const noteId = useId();
  const warning = highCountWarning(pick);
  const label = TAB_LABELS[tab];
  return (
    <fieldset
      className="focus-col"
      data-tab={tab}
      disabled={!!locked}
      aria-describedby={locked ? noteId : undefined}
    >
      <legend className={`tag tag-${tab} focus-legend`}>{label}</legend>
      {locked ? (
        <p id={noteId} className="focus-locked">
          {locked}
        </p>
      ) : null}
      {topics.length === 0 ? (
        <p className="muted focus-empty">{EMPTY_NOTE[tab]}</p>
      ) : (
        <>
          <p className="focus-hint mono-note">
            {pick.topic_ids.length === 0
              ? "Nothing picked: covers everything"
              : `${pick.topic_ids.length} picked`}
          </p>
          <ul className="topic-list" aria-label={`${label} topics`}>
            {topics.map((t) => (
              <li key={t.topic_id}>
                <label className="topic-chip">
                  <input
                    type="checkbox"
                    className="topic-check"
                    checked={pick.topic_ids.includes(t.topic_id)}
                    onChange={() => onToggle(t.topic_id)}
                  />
                  <span className="topic-label">{t.label}</span>
                  {t.critical ? (
                    <span className="tag tag-critical">Critical gap</span>
                  ) : null}
                </label>
              </li>
            ))}
          </ul>
        </>
      )}
      <CountStepper
        tab={tab}
        value={pick.count}
        limits={limits}
        disabled={!!locked}
        describedBy={warning ? warnId : undefined}
        onChange={onCount}
      />
      {warning ? (
        <p id={warnId} className="focus-warning">
          {warning}
        </p>
      ) : null}
      {note ? <p className="focus-note mono-note">{note}</p> : null}
    </fieldset>
  );
}

function companyText(status: TabStatus | null): string {
  if (status === "failed")
    return "Could not be built. You can retry it from its tab.";
  if (isBuilding(status)) return "Building now. It needs no focus.";
  return "Ready. It needs no focus.";
}

export interface FocusPickerProps {
  topics: Record<FocusTab, FocusTopic[]>;
  draft: Record<FocusTab, FocusPick>;
  limits: Limits;
  companyStatus: TabStatus | null;
  locked?: Partial<Record<FocusTab, string | null>>;
  notes?: Partial<Record<FocusTab, string | null>>;
  onToggle: (tab: FocusTab, topicId: string) => void;
  onCount: (tab: FocusTab, count: number) => void;
}

/** The picker body: one column per tab with topic checkboxes and a card count, and a line about Company. */
export function FocusPicker({
  topics,
  draft,
  limits,
  companyStatus,
  locked = {},
  notes = {},
  onToggle,
  onCount,
}: FocusPickerProps) {
  return (
    <div className="focus-body">
      <p className="focus-company">
        <span className="tag tag-company">Company</span>
        <span>{companyText(companyStatus)}</span>
      </p>
      <div className="focus-cols">
        {FOCUS_TABS.map((tab) => (
          <TopicColumn
            key={tab}
            tab={tab}
            topics={topics[tab]}
            pick={draft[tab]}
            limits={limits}
            locked={locked[tab] ?? null}
            note={notes[tab] ?? null}
            onToggle={(id) => onToggle(tab, id)}
            onCount={(n) => onCount(tab, n)}
          />
        ))}
      </div>
    </div>
  );
}

/** "Choose your focus": shown in the centre while the first build waits for the pick. */
export function FocusPanel() {
  const focus = useApp((s) => s.focus);
  const company = useApp((s) => s.tabs.company.status);
  const toggle = useApp((s) => s.toggleFocusTopic);
  const setCount = useApp((s) => s.setFocusCount);
  const start = useApp((s) => s.startFocus);
  const defaults = useApp((s) => s.useDefaultFocus);
  const ready = focus.loaded && focus.mode === "awaiting";
  return (
    <section className="focus" aria-labelledby="focus-title">
      <h3 id="focus-title" className="focus-title">
        Choose your focus
      </h3>
      <p className="focus-intro">
        Pick the topics you want each tab to dig into and how many cards to
        make. A tab with nothing picked covers the whole role.
      </p>
      <p className="focus-intro mono-note">
        Questions are spread across the topics you pick.
      </p>
      {ready ? (
        <FocusPicker
          topics={focus.topics}
          draft={focus.draft}
          limits={focus.limits}
          companyStatus={company}
          onToggle={toggle}
          onCount={setCount}
        />
      ) : (
        <p className="state" role="status">
          Your topics are almost ready…
        </p>
      )}
      {focus.error ? (
        <p className="error-text" role="alert">
          {focus.error}
        </p>
      ) : null}
      {ready ? (
        <div className="button-row focus-actions">
          {/* Not disabled while busy, so focus stays put. The store ignores a second click. */}
          <button
            type="button"
            className="btn btn-primary"
            aria-busy={focus.submitting}
            onClick={() => void start()}
          >
            {focus.submitting ? "Starting…" : "Start"}
          </button>
          <button type="button" className="btn" onClick={() => void defaults()}>
            Use defaults
          </button>
        </div>
      ) : null}
    </section>
  );
}
