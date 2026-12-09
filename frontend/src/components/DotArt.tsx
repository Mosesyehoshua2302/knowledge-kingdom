/** Dot-matrix blocks in pale plum. Decorative only: hidden from assistive tech and never takes input. */
export function DotArt({ side }: { side: "left" | "right" }) {
  const id = `dots-${side}`;
  const faint = `${id}-faint`;
  return (
    <svg
      className={`dot-art dot-art-${side}`}
      viewBox="0 0 240 340"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <pattern id={id} width="8" height="8" patternUnits="userSpaceOnUse">
          <rect x="2" y="2" width="3" height="3" fill="var(--dot)" />
        </pattern>
        <pattern id={faint} width="10" height="10" patternUnits="userSpaceOnUse">
          <rect x="4" y="4" width="2" height="2" fill="var(--dot)" />
        </pattern>
      </defs>
      <rect x="0" y="0" width="80" height="96" fill={`url(#${id})`} />
      <rect x="40" y="136" width="96" height="88" fill={`url(#${id})`} />
      <rect x="136" y="48" width="48" height="40" fill={`url(#${id})`} />
      <rect x="0" y="264" width="80" height="76" fill={`url(#${id})`} />
      <rect x="96" y="88" width="40" height="40" fill={`url(#${faint})`} />
      <rect x="160" y="136" width="80" height="48" fill={`url(#${faint})`} />
      <rect x="0" y="136" width="40" height="64" fill={`url(#${faint})`} />
      <rect x="96" y="256" width="64" height="48" fill={`url(#${faint})`} />
    </svg>
  );
}
