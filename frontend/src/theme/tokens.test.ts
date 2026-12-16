import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  BRAND,
  COLORS,
  PAIRS,
  RECEDED_TEXT,
  RECEDE_OPACITY,
  REQUIRED,
  blend,
  contrast,
} from "./tokens";
const css = readFileSync(resolve(__dirname, "tokens.css"), "utf8");
const kebab = (name: string) =>
  name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
describe("colour tokens", () => {
  it("keeps the four brand colours exactly", () => {
    expect(BRAND).toEqual({
      ink: "#210F37",
      plum: "#4F1C51",
      clay: "#A55B4B",
      sand: "#DCA06D",
    });
  });
  it.each(Object.entries(COLORS))(
    "tokens.css defines --%s with the same value",
    (name, value) => {
      const match = css.match(
        new RegExp(`--${kebab(name)}:\\s*(#[0-9a-fA-F]{6})\\s*;`),
      );
      expect(match?.[1]?.toLowerCase()).toBe(value.toLowerCase());
    },
  );
  it.each(PAIRS)(
    "$fg on $bg ($use: $where) meets WCAG AA",
    ({ fg, bg, use }) => {
      expect(contrast(COLORS[fg], COLORS[bg])).toBeGreaterThanOrEqual(
        REQUIRED[use],
      );
    },
  );
  it("matches the measured figures for the brand pairs", () => {
    expect(contrast(COLORS.ink, COLORS.paper)).toBeGreaterThan(15);
    expect(contrast(COLORS.ink, COLORS.sand)).toBeCloseTo(7.8, 1);
    expect(contrast(COLORS.white, COLORS.clay)).toBeCloseTo(5.0, 1);
    expect(contrast(COLORS.white, COLORS.plum)).toBeGreaterThan(12);
  });
  it("uses sand only as a fill behind ink text, and clay only for UI parts or behind white text", () => {
    expect(contrast(COLORS.sand, COLORS.paper)).toBeLessThan(3);
    expect(PAIRS.some((p) => p.fg === "sand")).toBe(false);
    for (const p of PAIRS) {
      if (p.fg === "clay") expect(p.use).toBe("ui");
    }
  });
  it.each([
    ["white", "plum", "text"],
    ["ink", "paper", "text"],
    ["muted", "paper", "text"],
    ["plum", "panel", "ui"],
  ] as const)(
    "the tab building state's %s on %s (%s) is a listed pair",
    (fg, bg, use) => {
      expect(
        PAIRS.some((p) => p.fg === fg && p.bg === bg && p.use === use),
      ).toBe(true);
    },
  );
  it.each([
    ["ink", "paper", "text"],
    ["ink", "plumTint", "text"],
    ["muted", "paper", "text"],
    ["white", "clay", "text"],
    ["ink", "sand", "text"],
    ["ink", "panel", "text"],
    ["ink", "white", "text"],
    ["muted", "paper", "ui"],
    ["plum", "paper", "ui"],
    ["plum", "plumTint", "ui"],
  ] as const)(
    "the focus picker's %s on %s (%s) is a listed pair",
    (fg, bg, use) => {
      expect(
        PAIRS.some((p) => p.fg === fg && p.bg === bg && p.use === use),
      ).toBe(true);
    },
  );
  it("keeps --recede in tokens.css equal to RECEDE_OPACITY", () => {
    expect(css).toMatch(new RegExp(`--recede:\\s*${RECEDE_OPACITY}\\s*;`));
  });

  it.each(RECEDED_TEXT)(
    "%s text stays AA on the page when the card list recedes",
    (fg) => {
      const shown = blend(COLORS[fg], COLORS.paper, RECEDE_OPACITY);
      expect(contrast(shown, COLORS.paper)).toBeGreaterThanOrEqual(
        REQUIRED.text,
      );
    },
  );

  it("has one light theme and no dark theme", () => {
    expect(css).not.toMatch(/prefers-color-scheme/);
    expect(css).toMatch(/color-scheme:\s*light/);
  });
});
