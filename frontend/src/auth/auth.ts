// Cognito hosted UI sign-in with the authorization code flow and PKCE. The hosted page
// lets the user pick Google, Yahoo or an enterprise provider. Tokens live in
// sessionStorage, so they are gone when the tab closes.
import type { AppConfig } from "../config";

export interface AuthUser {
  sub: string;
  email: string;
}

export interface AuthClient {
  /** Finish a redirect if there is one, restore a saved session, and report who is signed in. */
  init(): Promise<AuthUser | null>;
  signIn(): void;
  signOut(): void;
  /** The ID token for API calls. Refreshes it when it is close to expiry. */
  getToken(): Promise<string>;
}

interface Stored {
  id_token: string;
  access_token: string;
  refresh_token?: string;
  /** Epoch seconds. */
  expires_at: number;
}

const TOKENS = "ic.tokens";
const PENDING = "ic.pkce";
const REFRESH_MARGIN_SECONDS = 60;

export interface AuthDeps {
  storage?: Storage;
  fetchImpl?: typeof fetch;
  /** Where the page is now. Tests pass a fake location. */
  location?: { href: string; origin: string; assign(url: string): void };
  replaceUrl?: (url: string) => void;
  now?: () => number;
  random?: (bytes: number) => Uint8Array;
  sha256?: (data: Uint8Array) => Promise<ArrayBuffer>;
}

export function base64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function decodeJwt(token: string): Record<string, unknown> {
  const part = token.split(".")[1];
  if (!part) throw new Error("Not a valid token");
  const padded = part.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(part.length / 4) * 4, "=");
  return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(padded), (c) => c.charCodeAt(0))));
}

export function createAuth(config: AppConfig, deps: AuthDeps = {}): AuthClient {
  const storage = deps.storage ?? sessionStorage;
  const doFetch = deps.fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  const loc = deps.location ?? {
    get href() {
      return window.location.href;
    },
    get origin() {
      return window.location.origin;
    },
    assign: (url: string) => window.location.assign(url),
  };
  const replaceUrl = deps.replaceUrl ?? ((url: string) => window.history.replaceState({}, "", url));
  const now = deps.now ?? (() => Math.floor(Date.now() / 1000));
  const random = deps.random ?? ((n: number) => crypto.getRandomValues(new Uint8Array(n)));
  const sha256 = deps.sha256 ?? ((data: Uint8Array) => crypto.subtle.digest("SHA-256", data as BufferSource));

  const domain = config.cognitoDomain.replace(/\/+$/, "");
  const redirectUri = `${loc.origin}/`;

  const read = (): Stored | null => {
    const raw = storage.getItem(TOKENS);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as Stored;
    } catch {
      return null;
    }
  };
  const save = (tokens: Stored) => storage.setItem(TOKENS, JSON.stringify(tokens));

  async function tokenRequest(params: Record<string, string>): Promise<Stored> {
    const res = await doFetch(`${domain}/oauth2/token`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: config.userPoolClientId, ...params }),
    });
    if (!res.ok) throw new Error("Sign-in could not be completed.");
    const data = (await res.json()) as {
      id_token: string;
      access_token: string;
      refresh_token?: string;
      expires_in: number;
    };
    return {
      id_token: data.id_token,
      access_token: data.access_token,
      // A refresh response carries no new refresh token. Keep the one we have.
      refresh_token: data.refresh_token ?? read()?.refresh_token,
      expires_at: now() + data.expires_in,
    };
  }

  async function finishRedirect(): Promise<boolean> {
    const url = new URL(loc.href);
    const code = url.searchParams.get("code");
    const error = url.searchParams.get("error");
    if (!code && !error) return false;
    const pending = JSON.parse(storage.getItem(PENDING) ?? "null") as { state: string; verifier: string } | null;
    storage.removeItem(PENDING);
    replaceUrl(redirectUri);
    if (error) throw new Error(url.searchParams.get("error_description") || "Sign-in was cancelled.");
    if (!pending || pending.state !== url.searchParams.get("state")) throw new Error("Sign-in could not be verified. Please try again.");
    save(
      await tokenRequest({
        grant_type: "authorization_code",
        code: code as string,
        redirect_uri: redirectUri,
        code_verifier: pending.verifier,
      }),
    );
    return true;
  }

  function user(): AuthUser | null {
    const tokens = read();
    if (!tokens) return null;
    try {
      const claims = decodeJwt(tokens.id_token);
      return { sub: String(claims.sub ?? ""), email: String(claims.email ?? "") };
    } catch {
      return null;
    }
  }

  return {
    async init() {
      await finishRedirect();
      const tokens = read();
      if (tokens && tokens.expires_at <= now() && !tokens.refresh_token) {
        storage.removeItem(TOKENS);
        return null;
      }
      return user();
    },

    signIn() {
      const verifier = base64Url(random(32));
      const state = base64Url(random(16));
      storage.setItem(PENDING, JSON.stringify({ state, verifier }));
      void sha256(new TextEncoder().encode(verifier)).then((digest) => {
        const query = new URLSearchParams({
          response_type: "code",
          client_id: config.userPoolClientId,
          redirect_uri: redirectUri,
          scope: "openid email profile",
          state,
          code_challenge: base64Url(new Uint8Array(digest)),
          code_challenge_method: "S256",
        });
        loc.assign(`${domain}/oauth2/authorize?${query}`);
      });
    },

    signOut() {
      storage.removeItem(TOKENS);
      storage.removeItem(PENDING);
      const query = new URLSearchParams({ client_id: config.userPoolClientId, logout_uri: redirectUri });
      loc.assign(`${domain}/logout?${query}`);
    },

    async getToken() {
      const tokens = read();
      if (!tokens) throw new Error("Not signed in");
      if (tokens.expires_at - REFRESH_MARGIN_SECONDS > now()) return tokens.id_token;
      if (!tokens.refresh_token) {
        storage.removeItem(TOKENS);
        throw new Error("Your session has ended. Please sign in again.");
      }
      try {
        const next = await tokenRequest({ grant_type: "refresh_token", refresh_token: tokens.refresh_token });
        save(next);
        return next.id_token;
      } catch {
        storage.removeItem(TOKENS);
        throw new Error("Your session has ended. Please sign in again.");
      }
    },
  };
}

/** Stand-in for the mock build: always signed in, no redirects. */
export function createStubAuth(email = "learner@example.com"): AuthClient {
  return {
    async init() {
      return { sub: "mock-user", email };
    },
    signIn() {},
    signOut() {
      window.location.reload();
    },
    async getToken() {
      return "mock-token";
    },
  };
}
