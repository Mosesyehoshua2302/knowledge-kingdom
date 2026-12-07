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
  cream: "#F7EDE2",
  white: "#FFFFFF",
  /** Ink lifted toward plum: inputs and inset areas on the page background. */
  inkRaised: "#2C1542",
  /** Plum pushed toward ink: rows and wells inside a plum card. */
  plumDeep: "#3D1641",
  /** Plum lifted: row hover and keyboard focus highlight. */
  plumHigh: "#62285F",
  /** Muted cream for secondary lines. */
  creamMuted: "#D9C8BC",
  /** Soft error red that reads on ink and plum. */
  danger: "#FFB4A6",
} as const;

export type ColorName = keyof typeof COLORS;

export interface Pair {
  fg: ColorName;
  bg: ColorName;
  /** "text" needs 4.5:1. "large" (24px+, or 18.66px bold) and "ui" (borders, icons, focus rings) need 3:1. */
  use: "text" | "large" | "ui";
  where: string;
}

/** Every foreground/background pair the stylesheet uses. Add a row when you add a pair. */
export const PAIRS: Pair[] = [
  { fg: "cream", bg: "ink", use: "text", where: "body text on the page" },
  {
    fg: "cream",
    bg: "plum",
    use: "text",
    where: "text on cards, header and tab bar",
  },
  {
    fg: "cream",
    bg: "plumDeep",
    use: "text",
    where: "text in rows and wells inside cards",
  },
  {
    fg: "cream",
    bg: "plumHigh",
    use: "text",
    where: "text on a highlighted row",
  },
  { fg: "cream", bg: "inkRaised", use: "text", where: "text in inputs" },
  {
    fg: "creamMuted",
    bg: "ink",
    use: "text",
    where: "secondary text on the page",
  },
  {
    fg: "creamMuted",
    bg: "plum",
    use: "text",
    where: "secondary text on cards",
  },
  {
    fg: "creamMuted",
    bg: "plumDeep",
    use: "text",
    where: "secondary lines in rows",
  },
  {
    fg: "creamMuted",
    bg: "plumHigh",
    use: "text",
    where: "secondary lines on a highlighted row",
  },
  {
    fg: "sand",
    bg: "ink",
    use: "text",
    where: "links and accents on the page",
  },
  {
    fg: "sand",
    bg: "plum",
    use: "text",
    where: "accent text and chips on cards",
  },
  { fg: "sand", bg: "plumDeep", use: "text", where: "status text in rows" },
  {
    fg: "sand",
    bg: "plumHigh",
    use: "text",
    where: "status text on a highlighted row",
  },
  { fg: "sand", bg: "inkRaised", use: "ui", where: "focus ring on inputs" },
  {
    fg: "ink",
    bg: "sand",
    use: "text",
    where: "primary buttons, active tab, selected mode",
  },
  {
    fg: "white",
    bg: "clay",
    use: "text",
    where: "record button and Grill marker",
  },
  { fg: "danger", bg: "ink", use: "text", where: "error text on the page" },
  { fg: "danger", bg: "plum", use: "text", where: "error text on cards" },
  { fg: "sand", bg: "ink", use: "ui", where: "focus ring on the page" },
  {
    fg: "sand",
    bg: "plum",
    use: "ui",
    where: "focus ring and progress fill on cards",
  },
  {
    fg: "creamMuted",
    bg: "plum",
    use: "ui",
    where: "input and button borders on cards",
  },
  {
    fg: "creamMuted",
    bg: "ink",
    use: "ui",
    where: "input borders on the page",
  },
  {
    fg: "clay",
    bg: "ink",
    use: "ui",
    where: "recording dot and large decorative shapes",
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
