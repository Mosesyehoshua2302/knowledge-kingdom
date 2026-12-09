import { useCallback, useEffect, useMemo, useState } from "react";
import { createApi, type Api } from "./api/client";
import { TAB_LABELS } from "./api/types";
import type { AuthClient, AuthUser } from "./auth/auth";
import { DotArt } from "./components/DotArt";
import { ModeToggle } from "./components/ModeToggle";
import { RefreshDialog } from "./components/RefreshDialog";
import { SessionPicker } from "./components/SessionPicker";
import { TabBar, panelId, tabId } from "./components/TabBar";
import { Toasts } from "./components/Toasts";
import type { AppConfig } from "./config";
import { Onboarding } from "./pages/Onboarding";
import { Practice } from "./pages/Practice";
import { Results } from "./pages/Results";
import { Settings } from "./pages/Settings";
import { createNotifier } from "./state/notifier";
import { StoreProvider, useApp } from "./state/StoreContext";
import { createAppStore, type AppStore } from "./state/store";

type Phase =
  | { kind: "loading" }
  | { kind: "signed-out"; error?: string }
  | { kind: "ready"; user: AuthUser };

export function App({ config, auth }: { config: AppConfig; auth: AuthClient }) {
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
      <div className="signin-screen">
        <header className="app-header">
          <div className="hdr-cell hdr-brand">
            <span className="brand">Interview Coach</span>
          </div>
          <div className="hdr-cell hdr-nav" aria-hidden="true" />
          <div className="hdr-cell hdr-account">
            <span className="mono-note">Voice practice for job interviews</span>
          </div>
        </header>
        <main className="hero">
          <DotArt side="left" />
          <DotArt side="right" />
          <h1 className="display">
            Practice the interview you will actually get.
          </h1>
          <div className="signin">
            <p className="signin-sub">
              Bring your resume and a job description. You get questions about
              the role and about your own experience, and you answer out loud.
            </p>
            {phase.error ? (
              <p className="error-text" role="alert">
                {phase.error}
              </p>
            ) : null}
            <ul className="rows">
              <li>
                <button
                  type="button"
                  className="row"
                  onClick={() => auth.signIn()}
                >
                  <span className="row-icon" aria-hidden="true">
                    →
                  </span>
                  <span className="row-text">
                    <span className="row-primary">Continue to sign in</span>
                    <span className="row-secondary">
                      Google, Yahoo or your company account
                    </span>
                  </span>
                </button>
              </li>
            </ul>
          </div>
        </main>
      </div>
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

  return (
    <div className="app">
      <a href="#main" className="skip-link">
        Skip to the main content
      </a>
      <header className="app-header">
        <div className="hdr-cell hdr-brand">
          <h1 className="brand">Interview Coach</h1>
        </div>
        <div className="hdr-cell hdr-nav">
          <SessionPicker
            sessions={sessions}
            value={sessionId}
            onSelect={(id) => void act.selectSession(id)}
            onNew={() => act.startOnboarding()}
          />
          <ModeToggle
            mode={mode}
            onChange={(m) => void act.changeMode(m)}
            disabled={!sessionId}
          />
        </div>
        <div className="hdr-cell hdr-account">
          <span className="mono-note" title="Signed in as">
            {user.email}
          </span>
          <button
            type="button"
            className="btn btn-quiet"
            aria-current={view === "settings" ? "page" : undefined}
            onClick={() =>
              setView(view === "settings" ? "practice" : "settings")
            }
          >
            {view === "settings" ? "Back to practice" : "Settings"}
          </button>
          <button
            type="button"
            className="btn btn-quiet"
            onClick={() => auth.signOut()}
          >
            Sign out
          </button>
        </div>
      </header>

      <main id="main" tabIndex={-1} className="app-main">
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
            <TabBar />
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
                  <h2 className="page-title">{TAB_LABELS[active]}</h2>
                  <Practice tab={active} />
                </>
              )}
            </div>
          </>
        ) : null}
      </main>
      <Toasts toasts={toasts} onDismiss={(id) => act.dismissToast(id)} />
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
