import { useRef } from "react";
import { TAB_LABELS } from "../api/types";
import { useApp } from "../state/StoreContext";
import { focusPlan } from "../state/store";
import { FocusPicker } from "./FocusPicker";
import { useFocusTrap } from "./useFocusTrap";

/**
 * Change focus for a built session. Modal: focus stays inside, Escape cancels. It says which tabs
 * will rebuild before the user confirms. Submitted and building tabs cannot change.
 */
export function ChangeFocusDialog() {
  const focus = useApp((s) => s.focus);
  const tabs = useApp((s) => s.tabs);
  const toggle = useApp((s) => s.toggleFocusTopic);
  const setCount = useApp((s) => s.setFocusCount);
  const save = useApp((s) => s.saveChangedFocus);
  const close = useApp((s) => s.closeFocus);
  const box = useRef<HTMLDivElement>(null);
  useFocusTrap(box, true, close);

  const plan = focusPlan(focus, tabs);
  const n = plan.rebuild.length;
  const names = plan.rebuild.map((t) => TAB_LABELS[t]).join(" and ");
  const summary =
    n > 0
      ? `This rebuilds ${names}. Answered cards and their feedback stay; unanswered cards are replaced.`
      : plan.changed.length > 0
        ? "This saves your focus. No tab rebuilds now."
        : "Nothing has changed yet.";
  const nothing = plan.changed.length === 0;

  return (
    <div className="dialog-backdrop">
      <div
        ref={box}
        className="dialog dialog-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="change-focus-title"
        aria-describedby="change-focus-body"
      >
        <h2 id="change-focus-title" className="dialog-title">
          Change focus
        </h2>
        <p id="change-focus-body">
          Pick new topics or a new card count. A tab you change rebuilds its unanswered cards.
        </p>
        <FocusPicker
          topics={focus.topics}
          draft={focus.draft}
          limits={focus.limits}
          companyStatus={tabs.company.status}
          locked={plan.locked}
          notes={plan.notes}
          onToggle={toggle}
          onCount={setCount}
        />
        <p className="focus-rebuild" role="status">
          {summary}
        </p>
        {focus.error ? (
          <p className="error-text" role="alert">
            {focus.error}
          </p>
        ) : null}
        <div className="button-row">
          <button
            type="button"
            className="btn btn-primary"
            aria-disabled={nothing || undefined}
            aria-busy={focus.submitting}
            onClick={() => {
              if (!nothing) void save();
            }}
          >
            {focus.submitting
              ? "Saving…"
              : n > 0
                ? `Rebuild ${n} ${n === 1 ? "tab" : "tabs"}`
                : "Save focus"}
          </button>
          <button type="button" className="btn" onClick={close}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
