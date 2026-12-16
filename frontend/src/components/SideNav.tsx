import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { TABS, TAB_LABELS, type Mode } from "../api/types";
import { useApp } from "../state/StoreContext";
import {
  isAnswered,
  isAwaitingFocus,
  isBuilding,
  type ActiveTab,
  type TabData,
} from "../state/store";
import { ModeToggle } from "./ModeToggle";
import { useFocusTrap } from "./useFocusTrap";

const ORDER: ActiveTab[] = [...TABS, "results"];
export const panelId = "tab-panel";
export const tabId = (tab: ActiveTab) => `tab-${tab}`;

/** At this width and below the panel turns into a top bar with a drawer. Same as the CSS. */
export const PHONE_QUERY = "(max-width: 48rem)";

export function useMediaQuery(query: string): boolean {
  const get = () =>
    typeof window !== "undefined" && !!window.matchMedia?.(query).matches;
  const [matches, setMatches] = useState(get);
  useEffect(() => {
    const list = window.matchMedia?.(query);
    if (!list) return;
    const update = () => setMatches(list.matches);
    update();
    list.addEventListener("change", update);
    return () => list.removeEventListener("change", update);
  }, [query]);
  return matches;
}

/** The status marker beside a tab: what it shows, and the words a screen reader hears. */
export function tabMarker(data: TabData): {
  text: string;
  spoken: string;
  kind: string;
} {
  if (!data.loaded) return { text: "", spoken: "", kind: "none" };
  if (data.status === "failed")
    return { text: "Failed", spoken: "could not be built", kind: "failed" };
  if (data.status === "submitted")
    return { text: "Submitted", spoken: "submitted", kind: "submitted" };
  if (isAwaitingFocus(data.status))
    return {
      text: "Focus",
      spoken: "waiting for you to choose focus",
      kind: "awaiting",
    };
  if (isBuilding(data.status)) {
    const percent = data.progress?.percent ?? 0;
    return {
      text: `${percent}%`,
      spoken: `building, ${percent} percent`,
      kind: "building",
    };
  }
  const answered = data.cards.filter(isAnswered).length;
  if (answered === 0) return { text: "Ready", spoken: "ready", kind: "ready" };
  const total = data.cards.length;
  return {
    text: `${answered}/${total} answered`,
    spoken: `in progress, ${answered} of ${total} answered`,
    kind: "progress",
  };
}

const ICON_PATHS: Record<ActiveTab, ReactNode> = {
  technical: <path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16" />,
  behavioral: <path d="M4 5h16v11H9l-5 4z" />,
  experience: (
    <>
      <rect x="3" y="7" width="18" height="13" />
      <path d="M9 7V4h6v3M3 12h18" />
    </>
  ),
  company: <path d="M4 21V4h10v17M14 9h6v12M2 21h20M7 8h4M7 12h4M7 16h4" />,
  results: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
};

function NavIcon({ tab }: { tab: ActiveTab }) {
  return (
    <svg
      className="nav-icon"
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      {ICON_PATHS[tab]}
    </svg>
  );
}

function Tabs({
  onPicked,
  panelShown,
}: {
  onPicked: () => void;
  panelShown: boolean;
}) {
  const active = useApp((s) => s.activeTab);
  const tabs = useApp((s) => s.tabs);
  const setActive = useApp((s) => s.setActiveTab);
  const refs = useRef<Partial<Record<ActiveTab, HTMLButtonElement | null>>>({});

  function pick(tab: ActiveTab) {
    setActive(tab);
    onPicked();
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const index = ORDER.indexOf(active);
    let next = index;
    if (event.key === "ArrowDown" || event.key === "ArrowRight")
      next = (index + 1) % ORDER.length;
    else if (event.key === "ArrowUp" || event.key === "ArrowLeft")
      next = (index - 1 + ORDER.length) % ORDER.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = ORDER.length - 1;
    else return;
    event.preventDefault();
    const tab = ORDER[next] as ActiveTab;
    setActive(tab);
    refs.current[tab]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label="Interview areas"
      aria-orientation="vertical"
      className="nav-tabs"
    >
      {ORDER.map((tab) => {
        const label = tab === "results" ? "Results" : TAB_LABELS[tab];
        const marker = tab === "results" ? null : tabMarker(tabs[tab]);
        const selected = tab === active;
        return (
          <button
            key={tab}
            ref={(el) => {
              refs.current[tab] = el;
            }}
            id={tabId(tab)}
            role="tab"
            type="button"
            aria-selected={selected}
            aria-controls={panelShown ? panelId : undefined}
            tabIndex={selected ? 0 : -1}
            className={selected ? "nav-tab nav-tab-active" : "nav-tab"}
            onClick={() => pick(tab)}
            onKeyDown={onKeyDown}
          >
            <NavIcon tab={tab} />
            <span className="nav-label">{label}</span>
            {marker?.text ? (
              <>
                <span
                  className={`nav-marker nav-marker-${marker.kind}`}
                  aria-hidden="true"
                >
                  {marker.text}
                </span>
                <span className="sr-only">, {marker.spoken}</span>
              </>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

interface Props {
  email: string;
  mode: Mode;
  hasSession: boolean;
  view: "practice" | "settings";
  onMode: (mode: Mode) => void;
  onSettings: () => void;
  onSignOut: () => void;
  /** A tab was chosen. Leaves Settings, so the tab shows. */
  onTab: () => void;
}

/**
 * The left-hand panel: wordmark, the session's tabs as a vertical tab list, the mode toggle and the
 * account cell. On a phone it becomes a top bar whose menu button opens the same panel as a drawer.
 */
export function SideNav({
  email,
  mode,
  hasSession,
  view,
  onMode,
  onSettings,
  onSignOut,
  onTab,
}: Props) {
  const phone = useMediaQuery(PHONE_QUERY);
  const [wanted, setOpen] = useState(false);
  // Widening the window past phone size closes the drawer.
  const open = phone && wanted;
  const drawer = useRef<HTMLElement>(null);
  const close = () => setOpen(false);
  useFocusTrap(drawer, open, close);

  const body = (
    <>
      <div className="nav-head">
        {phone ? (
          <p className="brand">Interview Coach</p>
        ) : (
          <h1 className="brand">Interview Coach</h1>
        )}
        {phone ? (
          <button
            type="button"
            className="btn btn-quiet nav-close"
            onClick={close}
          >
            Close
          </button>
        ) : null}
      </div>
      {hasSession ? (
        <>
          <p className="nav-group" id="nav-group-tabs">
            Practice areas
          </p>
          <Tabs
            panelShown={view === "practice"}
            onPicked={() => {
              onTab();
              if (phone) close();
            }}
          />
          <div className="nav-mode">
            <p className="nav-group">Mode</p>
            <ModeToggle mode={mode} onChange={onMode} disabled={!hasSession} />
          </div>
        </>
      ) : null}
      <div className="nav-account">
        <span className="mono-note nav-email" title="Signed in as">
          {email}
        </span>
        <div className="nav-account-actions">
          <button
            type="button"
            className="btn btn-quiet"
            aria-current={view === "settings" ? "page" : undefined}
            onClick={() => {
              onSettings();
              if (phone) close();
            }}
          >
            {view === "settings" ? "Back to practice" : "Settings"}
          </button>
          <button type="button" className="btn btn-quiet" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      </div>
    </>
  );

  if (!phone) {
    return (
      <aside className="sidenav" aria-label="Session navigation">
        {body}
      </aside>
    );
  }
  return (
    <>
      <header className="topbar">
        <h1 className="brand">Interview Coach</h1>
        <button
          type="button"
          className="btn nav-menu"
          aria-expanded={open}
          aria-controls="nav-drawer"
          onClick={() => setOpen(true)}
        >
          Menu
        </button>
      </header>
      {/* Closed, the drawer stays in the page (hidden) so the tab panel keeps its tab label. */}
      <div
        className="drawer-backdrop"
        hidden={!open}
        onClick={close}
        aria-hidden="true"
      />
      <aside
        ref={drawer}
        id="nav-drawer"
        className="sidenav sidenav-drawer"
        role={open ? "dialog" : undefined}
        aria-modal={open ? true : undefined}
        aria-label="Session navigation"
        hidden={!open}
      >
        {body}
      </aside>
    </>
  );
}
