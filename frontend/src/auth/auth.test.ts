import { describe, expect, it, vi } from "vitest";
import { MOCK_CONFIG } from "../config";
import { createAuth, decodeJwt } from "./auth";

class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  clear() {
    this.data.clear();
  }
  getItem(k: string) {
    return this.data.get(k) ?? null;
  }
  key(i: number) {
    return [...this.data.keys()][i] ?? null;
  }
  removeItem(k: string) {
    this.data.delete(k);
  }
  setItem(k: string, v: string) {
    this.data.set(k, v);
  }
}

const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
const jwt = (claims: object) => `h.${b64(claims)}.s`;

function setup(href = "https://app.test/") {
  const storage = new MemoryStorage();
  const loc = { href, origin: "https://app.test", assign: vi.fn() };
  const replaceUrl = vi.fn();
  const fetchImpl = vi.fn();
  let clock = 1000;
  const auth = createAuth(MOCK_CONFIG, {
    storage,
    location: loc,
    replaceUrl,
    fetchImpl: fetchImpl as never,
    now: () => clock,
    random: (n) => new Uint8Array(n).fill(7),
    sha256: async () => new Uint8Array(32).fill(1).buffer,
  });
  return { auth, storage, loc, replaceUrl, fetchImpl, tick: (s: number) => (clock += s) };
}

const tokenResponse = (over: object = {}) => ({
  ok: true,
  json: async () => ({ id_token: jwt({ sub: "u1", email: "a@b.c" }), access_token: "acc", refresh_token: "ref", expires_in: 3600, ...over }),
});

describe("auth", () => {
  it("signIn sends the user to the hosted UI with PKCE", async () => {
    const { auth, loc, storage } = setup();
    auth.signIn();
    await new Promise((r) => setTimeout(r, 0));
    const url = new URL(loc.assign.mock.calls[0]![0] as string);
    expect(url.origin + url.pathname).toBe("https://mock.auth.local/oauth2/authorize");
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    expect(url.searchParams.get("redirect_uri")).toBe("https://app.test/");
    expect(url.searchParams.get("client_id")).toBe("mockclient");
    expect(JSON.parse(storage.getItem("ic.pkce")!).state).toBe(url.searchParams.get("state"));
  });

  it("finishes the redirect, checks state and stores tokens", async () => {
    const first = setup();
    first.auth.signIn();
    await new Promise((r) => setTimeout(r, 0));
    const state = JSON.parse(first.storage.getItem("ic.pkce")!).state;

    const { auth, storage, fetchImpl, replaceUrl } = setup(`https://app.test/?code=abc&state=${state}`);
    storage.setItem("ic.pkce", first.storage.getItem("ic.pkce")!);
    fetchImpl.mockResolvedValue(tokenResponse());
    const user = await auth.init();
    expect(user).toEqual({ sub: "u1", email: "a@b.c" });
    expect(replaceUrl).toHaveBeenCalledWith("https://app.test/");
    const body = fetchImpl.mock.calls[0]![1].body as URLSearchParams;
    expect(body.get("grant_type")).toBe("authorization_code");
    expect(body.get("code_verifier")).toBeTruthy();
    expect(await auth.getToken()).toBe(jwt({ sub: "u1", email: "a@b.c" }));
  });

  it("rejects a redirect whose state does not match", async () => {
    const { auth, storage } = setup("https://app.test/?code=abc&state=wrong");
    storage.setItem("ic.pkce", JSON.stringify({ state: "right", verifier: "v" }));
    await expect(auth.init()).rejects.toThrow(/could not be verified/);
  });

  it("refreshes an expiring token and keeps the refresh token", async () => {
    const { auth, storage, fetchImpl, tick } = setup();
    storage.setItem("ic.tokens", JSON.stringify({ id_token: "old", access_token: "a", refresh_token: "ref", expires_at: 1030 }));
    fetchImpl.mockResolvedValue(tokenResponse({ refresh_token: undefined, id_token: "new" }));
    tick(0);
    expect(await auth.getToken()).toBe("new");
    expect(JSON.parse(storage.getItem("ic.tokens")!).refresh_token).toBe("ref");
  });

  it("signOut clears tokens and goes to the hosted logout", () => {
    const { auth, storage, loc } = setup();
    storage.setItem("ic.tokens", "{}");
    auth.signOut();
    expect(storage.getItem("ic.tokens")).toBeNull();
    expect(loc.assign).toHaveBeenCalledWith("https://mock.auth.local/logout?client_id=mockclient&logout_uri=https%3A%2F%2Fapp.test%2F");
  });

  it("decodes a JWT payload", () => {
    expect(decodeJwt(jwt({ sub: "x" }))).toEqual({ sub: "x" });
  });
});
