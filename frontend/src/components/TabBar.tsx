import { useRef, type KeyboardEvent } from "react";
import { TABS, TAB_LABELS, type TabStatus } from "../api/types";
import { useApp } from "../state/StoreContext";
import type { ActiveTab } from "../state/store";

const ORDER: ActiveTab[] = [...TABS, "results"];

export const panelId = "tab-panel";
export const tabId = (tab: ActiveTab) => `tab-${tab}`;

function statusText(status: TabStatus | null, loaded: boolean): string {
  if (!loaded) return "";
  switch (status) {
    case "ready":
    case "in_progress":
      return "";
    case "complete":
      return "done";
    case "failed":
      return "problem";
    default:
      return "preparing";
  }
}

export function TabBar() {
  const active = useApp((s) => s.activeTab);
  const tabs = useApp((s) => s.tabs);
  const setActive = useApp((s) => s.setActiveTab);
  const refs = useRef<Partial<Record<ActiveTab, HTMLButtonElement | null>>>({});

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const index = ORDER.indexOf(active);
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % ORDER.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + ORDER.length) % ORDER.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = ORDER.length - 1;
    else return;
    event.preventDefault();
    const tab = ORDER[next] as ActiveTab;
    setActive(tab);
    refs.current[tab]?.focus();
  }

  return (
    <div role="tablist" aria-label="Interview areas" className="tabbar">
      {ORDER.map((tab) => {
        const label = tab === "results" ? "Results" : TAB_LABELS[tab];
        const note = tab === "results" ? "" : statusText(tabs[tab].status, tabs[tab].loaded);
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
            aria-controls={panelId}
            tabIndex={selected ? 0 : -1}
            className={selected ? "tab tab-active" : "tab"}
            onClick={() => setActive(tab)}
            onKeyDown={onKeyDown}
          >
            {label}
            {note ? <span className="tab-note"> ({note})</span> : null}
          </button>
        );
      })}
    </div>
  );
}
