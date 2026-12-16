import { useCallback, useEffect, useMemo, useState } from "react";
import { createApi, type Api } from "./api/client";
import { FOCUS_TABS, TAB_LABELS, type Tab } from "./api/types";
import type { AuthClient, AuthUser } from "./auth/auth";
import { ChangeFocusDialog } from "./components/ChangeFocusDialog";
import { RefreshDialog } from "./components/RefreshDialog";
import { SessionPicker } from "./components/SessionPicker";
import { SideNav, panelId, tabId, tabMarker } from "./components/SideNav";
import { Toasts } from "./components/Toasts";
import type { AppConfig } from "./config";
import { Onboarding } from "./pages/Onboarding";
import { Practice } from "./pages/Practice";
import { Results } from "./pages/Results";
import { SignedOut } from "./pages/SignedOut";
import { Settings } from "./pages/Settings";
import { createNotifier } from "./state/notifier";
import { StoreProvider, useApp } from "./state/StoreContext";
import {
  createAppStore,
  sessionAwaitsFocus,
  type AppStore,
} from "./state/store";

type Phase =
  | { kind: "loading" }
  | { kind: "signed-out"; error?: string }
  | { kind: "ready"; user: AuthUser };

export function App({
  config,
  auth,
  introFrame,
}: {
  config: AppConfig;
  auth: AuthClient;
  /** Mock builds only: freeze the landing intro at this progress (0 to 1). */
  introFrame?: number;
}) {
  const [phase, setPhase] = useState<Phase>({ kind: "loading" });
  const signedOut = useCallback(
    () =>
      setPhase({
        kind: "signed-out",
        error: "Your session has ended. Please sign in again.",
      }),
    [],
  );

  useEffect(() => {
    let cancelled = false;
    auth
      .init()
      .then(
        (user) =>
          !cancelled &&
          setPhase(user ? { kind: "ready", user } : { kind: "signed-out" }),
      )
      .catch(
        (e: unknown) =>
          !cancelled &&
          setPhase({
            kind: "signed-out",
            error: e instanceof Error ? e.message : "Sign-in failed.",
          }),
      );
    return () => {
      cancelled = true;
    };
  }, [auth]);

  if (phase.kind === "loading") {
    return (
      <main className="center-screen" aria-busy="true">
        <p role="status">Loading…</p>
      </main>
    );
  }
  if (phase.kind === "signed-out") {
    return (
      <SignedOut auth={auth} error={phase.error} introFrame={introFrame} />
    );
  }
  return (
    <Signed
      config={config}
      auth={auth}
      user={phase.user}
      onSignedOut={signedOut}
    />
  );
}

function Signed({
  config,
  auth,
  user,
  onSignedOut,
}: {
  config: AppConfig;
  auth: AuthClient;
  user: AuthUser;
  onSignedOut: () => void;
}) {
  const api = useMemo(
    () =>
      createApi({
        baseUrl: config.apiBaseUrl,
        getToken: () => auth.getToken(),
        onUnauthorized: onSignedOut,
      }),
    [config.apiBaseUrl, auth, onSignedOut],
  );
  const store = useMemo(() => createAppStore(api), [api]);

  useEffect(() => {
    const state = store.getState();
    void state.loadSessions().then(() => {
      const first = store.getState().sessions[0];
      if (first) void store.getState().selectSession(first.session_id);
    });
    const notifier = createNotifier({
      url: config.websocketUrl,
      getToken: () => auth.getToken(),
      onEvent: (event) => store.getState().handleEvent(event),
      // A dropped socket can miss events, so refetch what is on screen.
      onReconnect: () => {
        void store.getState().loadSessions();
        void store.getState().refreshAll();
      },
    });
    notifier.start();
    return () => notifier.stop();
  }, [store, config.websocketUrl, auth]);

  return (
    <StoreProvider store={store}>
      <Shell api={api} user={user} auth={auth} store={store} />
    </StoreProvider>
  );
}

const resumeKey = (sub: string) => `ic.resume.${sub}`;

function Shell({
  api,
  user,
  auth,
  store,
}: {
  api: Api;
  user: AuthUser;
  auth: AuthClient;
  store: AppStore;
}) {
  const sessions = useApp((s) => s.sessions);
  const loaded = useApp((s) => s.sessionsLoaded);
  const sessionId = useApp((s) => s.sessionId);
  const mode = useApp((s) => s.mode);
  const active = useApp((s) => s.activeTab);
  const onboarding = useApp((s) => s.onboarding);
  const toasts = useApp((s) => s.toasts);
  const loadError = useApp((s) => s.error);
  const refreshOffer = useApp((s) => s.refreshOffer);
  const refreshBusy = useApp((s) => s.refreshBusy);
  const refreshError = useApp((s) => s.refreshError);
  const changingFocus = useApp(
    (s) => s.focus.open && s.focus.mode === "change",
  );
  // Change focus is offered once the first build has its pick and the three tabs are loaded.
  const canChangeFocus = useApp(
    (s) =>
      FOCUS_TABS.every((t) => s.tabs[t].loaded) && !sessionAwaitsFocus(s.tabs),
  );
  const [resumeOnFile, setResumeOnFile] = useState(
    () => localStorage.getItem(resumeKey(user.sub)) === "1",
  );
  const [view, setView] = useState<"practice" | "settings">("practice");
  const onDeleted = useCallback(() => {
    localStorage.removeItem(resumeKey(user.sub));
    auth.signOut();
  }, [auth, user.sub]);

  const showOnboarding = loaded && (onboarding || sessions.length === 0);
  const act = store.getState();
  // The tab view fills the centre area and splits into card and list at wide widths.
  const wideTab =
    view === "practice" &&
    !showOnboarding &&
    !!sessionId &&
    active !== "results";

  return (
    <div className="app app-shell">
      <a href="#main" className="skip-link">
        Skip to the main content
      </a>
      <SideNav
        email={user.email}
        mode={mode}
        hasSession={!!sessionId && !showOnboarding && loaded}
        view={view}
        onMode={(m) => void act.changeMode(m)}
        onSettings={() =>
          setView(view === "settings" ? "practice" : "settings")
        }
        onSignOut={() => auth.signOut()}
        onTab={() => setView("practice")}
      />
      <main
        id="main"
        tabIndex={-1}
        className={`app-main shell-main${wideTab ? " shell-main-tab" : ""}`}
      >
        <div className="session-bar">
          <SessionPicker
            sessions={sessions}
            value={sessionId}
            onSelect={(id) => {
              setView("practice");
              void act.selectSession(id);
            }}
            onNew={() => {
              setView("practice");
              act.startOnboarding();
            }}
            onRename={(id, title) => act.renameSession(id, title)}
            onDelete={(id) => act.deleteSession(id)}
            onChangeFocus={
              sessionId && canChangeFocus && !showOnboarding
                ? () => {
                    setView("practice");
                    void act.openChangeFocus();
                  }
                : undefined
            }
          />
        </div>
        {loadError ? (
          <p className="error-text" role="alert">
            {loadError}
          </p>
        ) : null}
        {view === "settings" ? (
          <div className="panel-body">
            <Settings
              api={api}
              onDeleted={onDeleted}
              onBack={() => setView("practice")}
            />
          </div>
        ) : !loaded ? (
          <div className="state skeleton" role="status">
            <span className="sr-only">Loading your sessions…</span>
            <div className="skeleton-bar" />
            <div className="skeleton-bar short" />
          </div>
        ) : showOnboarding ? (
          <Onboarding
            api={api}
            resumeOnFile={resumeOnFile}
            hasSessions={sessions.length > 0}
            onResumeUploaded={() => {
              localStorage.setItem(resumeKey(user.sub), "1");
              setResumeOnFile(true);
            }}
            onCancel={
              sessions.length > 0
                ? () => store.setState({ onboarding: false })
                : undefined
            }
          />
        ) : sessionId ? (
          <>
            <div
              role="tabpanel"
              id={panelId}
              aria-labelledby={tabId(active)}
              tabIndex={0}
              className="panel-body"
              key={`${sessionId}-${active}`}
            >
              {active === "results" ? (
                <Results />
              ) : (
                <>
                  <div className="tab-head">
                    <h2 className="page-title">{TAB_LABELS[active]}</h2>
                    <TabStatusLine tab={active} />
                  </div>
                  <Practice tab={active} />
                </>
              )}
            </div>
          </>
        ) : null}
      </main>
      <Toasts toasts={toasts} onDismiss={(id) => act.dismissToast(id)} />
      {changingFocus && sessionId ? <ChangeFocusDialog /> : null}
      {refreshOffer && sessionId ? (
        <RefreshDialog
          busy={refreshBusy}
          error={refreshError}
          onAccept={() => void act.acceptRefresh()}
          onDecline={() => act.declineRefresh()}
        />
      ) : null}
    </div>
  );
}

/** The selected tab's status in words, under its title. */
function TabStatusLine({ tab }: { tab: Tab }) {
  const data = useApp((s) => s.tabs[tab]);
  const marker = tabMarker(data);
  if (!marker.text) return null;
  return (
    <p className="tab-status">
      {marker.kind === "progress"
        ? `In progress · ${marker.text}`
        : marker.text}
    </p>
  );
}
