// The colour tokens, in one place. tokens.css mirrors these values as custom properties and
// a unit test checks the two agree and that every pair the UI uses meets WCAG 2.1 AA.

export const BRAND = {
  ink: "#210F37",
  plum: "#4F1C51",
  clay: "#A55B4B",
  sand: "#DCA06D",
} as const;

export const COLORS = {
  ...BRAND,
  /** Page background. */
  paper: "#F3F2EE",
  /** Wells and secondary surfaces, a step darker than the page. */
  panel: "#E8E5DE",
  white: "#FFFFFF",
  /** Secondary text and the borders of inputs. */
  muted: "#5C506B",
  /** Pale plum: selected rows, hover fills, the dot-matrix family. */
  plumTint: "#E2D3E3",
  /** Error text. */
  danger: "#8E2A1B",
  /** Laptop in the landing intro: body, bezel and screen-off, hairline highlight. Decorative, no text on them. */
  chassis: "#2E1D44",
  chassisDeep: "#170A27",
  chassisEdge: "#6B5A7E",
} as const;
export type ColorName = keyof typeof COLORS;

/** Opacity of the centre content behind the open card (--recede in tokens.css). */
export const RECEDE_OPACITY = 0.88;

/** Text colours that sit in the receded card list, on the page background. */
export const RECEDED_TEXT: ColorName[] = ["ink", "muted", "plum"];

/** The colour `fg` shows as at `alpha` over `bg`. */
export function blend(fg: string, bg: string, alpha: number): string {
  const parse = (hex: string) => [0, 2, 4].map((i) => parseInt(hex.replace("#", "").slice(i, i + 2), 16));
  const [f, b] = [parse(fg), parse(bg)];
  return (
    "#" +
    f
      .map((c, i) => Math.round(c * alpha + (b[i] as number) * (1 - alpha)))
      .map((c) => c.toString(16).padStart(2, "0"))
      .join("")
  );
}
export interface Pair {
  fg: ColorName;
  bg: ColorName;
  /** "text" needs 4.5:1. "large" (24px+, or 18.66px bold) and "ui" (borders, icons, focus rings) need 3:1. */
  use: "text" | "large" | "ui";
  where: string;
}
/** Every foreground/background pair the stylesheet uses. Add a row when you add a pair. */
export const PAIRS: Pair[] = [
  { fg: "ink", bg: "paper", use: "text", where: "body text on the page" },
  {
    fg: "ink",
    bg: "panel",
    use: "text",
    where: "text in wells (recorder, feedback, hint, plan)",
  },
  {
    fg: "ink",
    bg: "plumTint",
    use: "text",
    where: "selected row and hover fill",
  },
  {
    fg: "muted",
    bg: "paper",
    use: "text",
    where: "secondary text, mono metadata, disabled labels",
  },
  { fg: "muted", bg: "panel", use: "text", where: "secondary text in wells" },
  {
    fg: "muted",
    bg: "plumTint",
    use: "text",
    where: "secondary line on a selected row",
  },
  {
    fg: "white",
    bg: "plum",
    use: "text",
    where: "accent button, active tab, TAB and domain tags, build percent tag",
  },
  {
    fg: "white",
    bg: "ink",
    use: "text",
    where: "solid dark buttons, record button",
  },
  {
    fg: "white",
    bg: "clay",
    use: "text",
    where: "Grill marker, missed tags, delete button",
  },
  {
    fg: "ink",
    bg: "sand",
    use: "text",
    where: "hint tag, basic-level tag, highlights",
  },
  { fg: "plum", bg: "white", use: "text", where: "Learning marker" },
  { fg: "plum", bg: "paper", use: "text", where: "Edit focus link" },
  {
    fg: "plum",
    bg: "paper",
    use: "text",
    where: "links and outlined labels on the page",
  },
  { fg: "plum", bg: "plumTint", use: "text", where: "intermediate-level tag" },
  {
    fg: "plum",
    bg: "panel",
    use: "text",
    where: "status line on the open row",
  },
  { fg: "ink", bg: "white", use: "text", where: "text typed into inputs, and text on the raised card" },
  { fg: "muted", bg: "white", use: "text", where: "secondary text and progress label on the raised card" },
  { fg: "danger", bg: "white", use: "text", where: "error text on the raised card" },
  { fg: "plum", bg: "white", use: "ui", where: "raised card frame and focus ring on it" },
  { fg: "ink", bg: "white", use: "ui", where: "outlined button border on the raised card" },
  { fg: "muted", bg: "white", use: "ui", where: "input borders" },
  { fg: "danger", bg: "paper", use: "text", where: "error text on the page" },
  { fg: "danger", bg: "panel", use: "text", where: "error text in wells" },
  {
    fg: "plum",
    bg: "paper",
    use: "ui",
    where: "focus ring, detection-box frame, progress fill, trend line",
  },
  {
    fg: "plum",
    bg: "panel",
    use: "ui",
    where: "focus ring and progress fill in wells, the build progress bar on its panel track",
  },
  {
    fg: "plum",
    bg: "plumTint",
    use: "ui",
    where: "focus ring on a selected row",
  },
  {
    fg: "muted",
    bg: "paper",
    use: "ui",
    where: "input and button borders on the page",
  },
  {
    fg: "muted",
    bg: "panel",
    use: "ui",
    where: "input and button borders in wells",
  },
  {
    fg: "ink",
    bg: "paper",
    use: "ui",
    where: "outlined button border and tab-bar rule",
  },
  {
    fg: "ink",
    bg: "paper",
    use: "text",
    where: "headline and button label on the laptop screen in the landing intro",
  },
  {
    fg: "clay",
    bg: "paper",
    use: "ui",
    where: "recording dot, failed-tab rule",
  },
  {
    fg: "clay",
    bg: "panel",
    use: "ui",
    where: "rule beside the delete section",
  },
];
function channel(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function luminance(hex: string): number {
  const n = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16));
  return (
    0.2126 * channel(r as number) +
    0.7152 * channel(g as number) +
    0.0722 * channel(b as number)
  );
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [
    number,
    number,
  ];
  return (hi + 0.05) / (lo + 0.05);
}

export const REQUIRED = { text: 4.5, large: 3, ui: 3 } as const;
