export function PitchAtlasMark({
  size = 34,
  idPrefix = "pa",
}: {
  size?: number;
  idPrefix?: string;
}) {
  const clipBall = `${idPrefix}-ball-clip`;
  const ringGrad = `${idPrefix}-ring-grad`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <defs>
        <clipPath id={clipBall}>
          <circle cx="32" cy="32" r="14.8" />
        </clipPath>
        <linearGradient id={ringGrad} x1="5" y1="44" x2="59" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#D9D9D9" />
          <stop offset="50%" stopColor="#FFFFFF" />
          <stop offset="100%" stopColor="#D9D9D9" />
        </linearGradient>
      </defs>

      {/* Void Obsidian plate with crisp Graphite structural frame */}
      <rect width="64" height="64" rx="14" fill="#0B0B0B" />
      <rect x="0.75" y="0.75" width="62.5" height="62.5" rx="13.25" stroke="#333333" strokeWidth="1.5" />

      {/* True symmetrical orbital ellipse — BACK arc (behind football) */}
      <g transform="rotate(-28 32 32)">
        <path
          d="M 5.5 32 A 26.5 8.6 0 0 1 58.5 32"
          stroke="#9A9A9A"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
      </g>

      {/* Pure Chalk flat geometric football with exact 5-fold symmetry */}
      <circle cx="32" cy="32" r="14.8" fill="#FFFFFF" />
      <g clipPath={`url(#${clipBall})`} stroke="#0B0B0B" strokeWidth="1.55" strokeLinejoin="round">
        <polygon points="32.00,26.60 37.14,30.33 35.17,36.37 28.83,36.37 26.86,30.33" fill="#0B0B0B" />
        <line x1="32.00" y1="26.60" x2="32.00" y2="21.10" />
        <line x1="37.14" y1="30.33" x2="42.37" y2="28.63" />
        <line x1="35.17" y1="36.37" x2="38.41" y2="40.82" />
        <line x1="28.83" y1="36.37" x2="25.59" y2="40.82" />
        <line x1="26.86" y1="30.33" x2="21.63" y2="28.63" />
        <polygon points="32.00,21.10 25.91,16.13 32.00,13.20 38.09,16.13" fill="#0B0B0B" />
        <polygon points="42.37,28.63 45.21,21.30 49.88,26.19 48.98,32.89" fill="#0B0B0B" />
        <polygon points="38.41,40.82 46.26,41.26 43.05,47.21 36.40,48.42" fill="#0B0B0B" />
        <polygon points="25.59,40.82 27.60,48.42 20.95,47.21 17.74,41.26" fill="#0B0B0B" />
        <polygon points="21.63,28.63 15.02,32.89 14.12,26.19 18.79,21.30" fill="#0B0B0B" />
      </g>
      <circle cx="32" cy="32" r="14.8" stroke="#0B0B0B" strokeWidth="1.2" />

      {/* True symmetrical orbital ellipse — FRONT arc with crisp knockout gap */}
      <g transform="rotate(-28 32 32)">
        <path
          d="M 58.5 32 A 26.5 8.6 0 0 1 5.5 32"
          stroke="#0B0B0B"
          strokeWidth="6.4"
          strokeLinecap="round"
        />
        <path
          d="M 58.5 32 A 26.5 8.6 0 0 1 5.5 32"
          stroke={`url(#${ringGrad})`}
          strokeWidth="3.2"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}

export default function PitchAtlasLogo({
  compact = false,
  idPrefix = "hdr",
}: {
  compact?: boolean;
  idPrefix?: string;
}) {
  return (
    <span className="inline-flex select-none items-center gap-2.5">
      <PitchAtlasMark size={compact ? 30 : 34} idPrefix={idPrefix} />
      <span className="flex flex-col leading-none">
        <span className="font-display text-[17px] font-bold tracking-[-0.03em] text-text-primary">
          Pitch<span className="font-medium text-text-secondary">Atlas</span>
        </span>
        {!compact && (
          <span className="mt-0.5 text-[9px] font-semibold uppercase tracking-[0.18em] text-text-muted">
            Football Digital Twin
          </span>
        )}
      </span>
    </span>
  );
}
