/** The NOVARA mark: two orbits and a four-point star, coloured from tokens. */
export function Logo({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 28 28" aria-hidden="true" focusable="false">
      <circle cx="14" cy="14" r="11.2" fill="none" stroke="var(--accent)" strokeWidth="1.5" />
      <circle
        cx="14"
        cy="14"
        r="6.6"
        fill="none"
        stroke="var(--accent)"
        strokeWidth="1"
        opacity="0.55"
      />
      <path
        d="M14 2.5L15.6 12.4 25.5 14 15.6 15.6 14 25.5 12.4 15.6 2.5 14 12.4 12.4z"
        fill="var(--nova)"
      />
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="inline-flex items-center gap-2.5 text-ink">
      <Logo />
      <span className="font-display text-[15px] font-bold tracking-[0.16em]">NOVARA</span>
    </span>
  );
}
