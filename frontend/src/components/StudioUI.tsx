import Link from "next/link";
import type { ReactNode } from "react";

export interface HeroKpi {
  label: string;
  value: string;
  sub?: string;
  accent?: "emerald" | "amber" | "sky" | "rose" | "neutral";
}

export interface SubTab {
  label: string;
  href: string;
  active?: boolean;
  badge?: string;
}

/** Accent classes are dark/light safe: each token resolves per theme. */
const ACCENT_CLASS: Record<NonNullable<HeroKpi["accent"]>, string> = {
  emerald: "text-[var(--accent-emerald)]",
  amber: "text-[var(--accent-gold)]",
  sky: "text-[var(--accent-sky)]",
  rose: "text-[var(--accent-rose)]",
  neutral: "text-[var(--text-primary)]",
};

const MUTED_CLASS = "text-[var(--text-muted)]";

export function PageHero({
  title,
  subtitle,
  kpis = [],
  tabs = [],
  actions,
}: {
  eyebrow?: string;
  title: string;
  subtitle: string;
  kpis?: HeroKpi[];
  tabs?: SubTab[];
  actions?: ReactNode;
  dark?: boolean;
  compact?: boolean;
}) {
  return (
    <section className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]">
      <div className="mx-auto max-w-[1440px] px-4 pt-6 pb-5 md:px-6">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="max-w-3xl">
            <h1 className="font-display text-2xl font-bold leading-tight md:text-[32px] text-[var(--text-primary)]">
              {title}
            </h1>
            <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-secondary)]">{subtitle}</p>
          </div>
          {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
        </div>

        {kpis.length > 0 && (
          <div className="mt-5 grid grid-cols-2 gap-y-3 border-t border-[var(--border-subtle)] pt-4 sm:grid-cols-4 sm:divide-x sm:divide-[var(--border-subtle)]">
            {kpis.map((kpi, idx) => (
              <div key={kpi.label} className={idx > 0 ? "sm:pl-5" : ""}>
                <div className={`font-mono text-[10px] font-semibold uppercase tracking-wider ${MUTED_CLASS}`}>
                  {kpi.label}
                </div>
                <div className="mt-0.5 flex items-baseline gap-2">
                  <span className={`num text-xl font-bold ${ACCENT_CLASS[kpi.accent ?? "neutral"]}`}>
                    {kpi.value}
                  </span>
                  {kpi.sub && (
                    <span className={`truncate font-mono text-[11px] ${MUTED_CLASS}`}>{kpi.sub}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {tabs.length > 0 && (
          <nav
            className="-mb-5 mt-5 flex items-center gap-1 overflow-x-auto border-t border-[var(--border-subtle)] pt-1"
            aria-label="Section tabs"
          >
            {tabs.map((tab) => (
              <Link
                key={tab.href}
                href={tab.href}
                className={`relative inline-flex shrink-0 items-center gap-2 px-3 py-2.5 text-xs font-semibold transition-colors ${
                  tab.active
                    ? "text-[var(--text-primary)]"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                <span>{tab.label}</span>
                {tab.badge && <span className="num font-mono text-[11px] opacity-70">{tab.badge}</span>}
                {tab.active && (
                  <span className="absolute bottom-0 left-0 right-0 h-[2px] bg-[var(--accent-emerald)]" />
                )}
              </Link>
            ))}
          </nav>
        )}
      </div>
    </section>
  );
}

export function StudioContainer({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={`mx-auto max-w-[1440px] px-4 py-7 md:px-6 ${className}`}>{children}</div>;
}

export function SectionHeading({
  title,
  description,
  right,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  right?: ReactNode;
}) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3 border-t-2 border-[var(--border-strong)] pt-3">
      <div>
        <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)] md:text-xl">{title}</h2>
        {description && <p className="mt-0.5 text-xs text-[var(--text-muted)]">{description}</p>}
      </div>
      {right && <div className="flex items-center gap-2">{right}</div>}
    </div>
  );
}

const TONE_CLASS: Record<"pos" | "neg" | "warn" | "info" | "neutral", string> = {
  pos: "text-[var(--success)]",
  neg: "text-[var(--danger)]",
  warn: "text-[var(--warning)]",
  info: "text-[var(--info)]",
  neutral: "text-[var(--text-primary)]",
};

export function MetricTile({
  label,
  value,
  sub,
  tone = "neutral",
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "pos" | "neg" | "warn" | "info" | "neutral";
}) {
  return (
    <div className="studio-card p-3.5">
      <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {label}
      </div>
      <div className={`num mt-1 text-xl font-bold ${TONE_CLASS[tone]}`}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-[var(--text-muted)]">{sub}</div>}
    </div>
  );
}

const PILL_CLASS: Record<"pos" | "neg" | "warn" | "info" | "neutral", string> = {
  pos: "border-[var(--success)]/35 bg-[var(--success-soft)] text-[var(--success)]",
  neg: "border-[var(--danger)]/35 bg-[var(--danger-soft)] text-[var(--danger)]",
  warn: "border-[var(--warning)]/35 bg-[var(--warning-soft)] text-[var(--warning)]",
  info: "border-[var(--info)]/35 bg-[var(--info-soft)] text-[var(--info)]",
  neutral: "border-[var(--border-strong)] bg-[var(--bg-subtle)] text-[var(--text-secondary)]",
};

export function StatusPill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "pos" | "neg" | "warn" | "info" | "neutral";
}) {
  return (
    <span
      className={`inline-flex items-center border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${PILL_CLASS[tone]}`}
    >
      {children}
    </span>
  );
}

export function InlineBar({
  pct,
  color = "var(--accent-emerald)",
  track = "var(--bg-subtle)",
}: {
  pct: number;
  color?: string;
  track?: string;
}) {
  const clamped = Math.max(0, Math.min(100, pct));
  return (
    <div className="h-1.5 w-full overflow-hidden" style={{ backgroundColor: track }}>
      <div className="h-full" style={{ width: `${clamped}%`, backgroundColor: color }} />
    </div>
  );
}