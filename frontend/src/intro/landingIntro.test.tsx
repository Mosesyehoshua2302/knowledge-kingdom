import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthClient } from "../auth/auth";
import { SignedOut } from "../pages/SignedOut";
import { INTRO_KEY, INTRO_MS, markIntroPlayed, shouldPlayIntro } from "./landingIntro";

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
}

function setReducedMotion(reduce: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: reduce && query.includes("reduce"),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}

const auth = (): AuthClient => ({
  init: vi.fn(),
  signIn: vi.fn(),
  signOut: vi.fn(),
  getToken: vi.fn(),
});

const skipButton = () => screen.queryByRole("button", { name: "Skip intro" });
const screenEl = (c: HTMLElement) => c.querySelector(".signin-screen") as HTMLElement;

describe("shouldPlayIntro", () => {
  it("plays when motion is allowed and the flag is not set", () => {
    expect(shouldPlayIntro({ reducedMotion: false, storage: memoryStorage() })).toBe(true);
  });
  it("does not play once the flag is set", () => {
    expect(
      shouldPlayIntro({ reducedMotion: false, storage: memoryStorage({ [INTRO_KEY]: "1" }) }),
    ).toBe(false);
  });
  it("never plays with reduced motion", () => {
    expect(shouldPlayIntro({ reducedMotion: true, storage: memoryStorage() })).toBe(false);
  });
  it("shows the final state when storage is missing or cannot be read", () => {
    expect(shouldPlayIntro({ reducedMotion: false, storage: null })).toBe(false);
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => undefined,
    };
    expect(shouldPlayIntro({ reducedMotion: false, storage: broken })).toBe(false);
  });
  it("markIntroPlayed swallows a storage write failure", () => {
    const broken = {
      getItem: () => null,
      setItem: () => {
        throw new Error("quota");
      },
    };
    expect(() => markIntroPlayed(broken)).not.toThrow();
  });
});

describe("SignedOut landing intro", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setReducedMotion(false);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("plays once per session: the flag is set, and the next visit goes straight to the page", () => {
    const first = render(<SignedOut auth={auth()} />);
    expect(skipButton()).toBeInTheDocument();
    expect(screenEl(first.container).dataset.intro).toBe("playing");
    expect(window.sessionStorage.getItem(INTRO_KEY)).toBe("1");
    first.unmount();
    const second = render(<SignedOut auth={auth()} />);
    expect(skipButton()).not.toBeInTheDocument();
    expect(screenEl(second.container).dataset.intro).toBeUndefined();
  });

  it("keeps the real heading and sign-in button in the page while it plays, and the laptop is hidden from assistive tech", () => {
    const a = auth();
    const { container } = render(<SignedOut auth={a} />);
    expect(
      screen.getByRole("heading", { level: 1, name: "Practice the interview you will actually get." }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(container.querySelector(".intro-overlay")).toHaveAttribute("aria-hidden", "true");
    fireEvent.click(screen.getByRole("button", { name: /Continue to sign in/ }));
    expect(a.signIn).toHaveBeenCalledTimes(1);
  });

  it("Skip intro jumps to the final state and moves focus to sign in", () => {
    const { container } = render(<SignedOut auth={auth()} />);
    const skip = skipButton()!;
    skip.focus();
    fireEvent.click(skip);
    expect(skipButton()).not.toBeInTheDocument();
    expect(screenEl(container).dataset.intro).toBe("settled");
    expect(screen.getByRole("button", { name: /Continue to sign in/ })).toHaveFocus();
  });

  it("Escape jumps to the final state", () => {
    const { container } = render(<SignedOut auth={auth()} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(skipButton()).not.toBeInTheDocument();
    expect(screenEl(container).dataset.intro).toBe("settled");
  });

  it("ends on its own after the sequence", () => {
    vi.useFakeTimers();
    const { container } = render(<SignedOut auth={auth()} />);
    act(() => {
      vi.advanceTimersByTime(INTRO_MS + 500);
    });
    expect(screenEl(container).dataset.intro).toBe("settled");
  });

  it("does not play with reduced motion", () => {
    setReducedMotion(true);
    const { container } = render(<SignedOut auth={auth()} />);
    expect(skipButton()).not.toBeInTheDocument();
    expect(container.querySelector(".intro-overlay")).toBeNull();
    expect(screenEl(container).dataset.intro).toBeUndefined();
  });

  it("shows the final state when the flag cannot be read", () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    const { container } = render(<SignedOut auth={auth()} />);
    expect(skipButton()).not.toBeInTheDocument();
    expect(screenEl(container).dataset.intro).toBeUndefined();
    spy.mockRestore();
  });

  it("a frozen frame holds the intro at that progress and ignores the session flag", () => {
    window.sessionStorage.setItem(INTRO_KEY, "1");
    const { container, unmount } = render(<SignedOut auth={auth()} introFrame={0.35} />);
    const el = screenEl(container);
    expect(el.dataset.intro).toBe("playing");
    expect(el).toHaveAttribute("data-frozen");
    expect(el.style.getPropertyValue("--intro-p")).toBe("0.35");
    unmount();
    const done = render(<SignedOut auth={auth()} introFrame={1} />);
    expect(screenEl(done.container).dataset.intro).toBe("settled");
  });
});
