import { FOCUS_TABS, TAB_LABELS, type FocusTab, type Tab } from "../api/types";
import { useApp } from "../state/StoreContext";

const WHOLE: Record<FocusTab, string> = {
  technical: "Whole job description",
  behavioral: "Whole job description",
  experience: "Whole resume",
};

const NONE: never[] = [];

const isFocusTab = (tab: Tab): tab is FocusTab =>
  (FOCUS_TABS as readonly string[]).includes(tab);

/**
 * The tab's saved focus at the top of a card tab: the topics the user picked as tags, or what the
 * tab covers when none were picked, and a button that opens Change focus. Company has no picker,
 * so it gets one quiet line. Nothing shows until the pick has been read from the API.
 */
export function FocusStrip({ tab }: { tab: Tab }) {
  const loaded = useApp((s) => s.focus.loaded);
  const topics = useApp((s) => (isFocusTab(tab) ? s.focus.topics[tab] : NONE));
  const picked = useApp((s) =>
    isFocusTab(tab) ? s.focus.saved[tab].topic_ids : NONE,
  );
  const open = useApp((s) => s.openChangeFocus);
  if (!isFocusTab(tab)) {
    return (
      <p className="focus-strip focus-strip-quiet mono-note">
        This tab covers the company.
      </p>
    );
  }
  if (!loaded) return null;
  const names = picked
    .map((id) => topics.find((t) => t.topic_id === id)?.label)
    .filter((x): x is string => !!x);
  return (
    <div
      className="focus-strip"
      role="group"
      aria-label={`Focus for ${TAB_LABELS[tab]}`}
    >
      <span className="focus-strip-label mono-note" aria-hidden="true">
        Focus
      </span>
      {names.length > 0 ? (
        <ul className="focus-strip-tags">
          {names.map((name) => (
            <li key={name}>
              <span className={`tag tag-${tab}`}>{name}</span>
            </li>
          ))}
        </ul>
      ) : (
        <span className="focus-strip-whole">{WHOLE[tab]}</span>
      )}
      <button type="button" className="link-button" onClick={() => void open()}>
        Edit focus
      </button>
    </div>
  );
}
