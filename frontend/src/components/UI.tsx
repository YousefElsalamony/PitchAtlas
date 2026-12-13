export function KpiCard({
  label,
  value,
  subValue,
  trend,
}: {
  label: string;
  value: string | number;
  subValue?: string;
  trend?: number;
}) {
  return (
    <div className="bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-5 rounded-lg shadow-[var(--shadow-sm)] hover:shadow-[var(--shadow-md)] transition-shadow">
      <div className="text-xs font-mono uppercase tracking-widest text-[var(--text-muted)] mb-2">{label}</div>
      <div className="flex items-baseline gap-2">
        <div className="num text-3xl font-bold text-[var(--text-primary)]">{value}</div>
        {trend !== undefined && (
          <div
            className={`text-xs font-bold ${
              trend >= 0 ? "text-[var(--success)]" : "text-[var(--danger)]"
            }`}
          >
            {trend >= 0 ? "↑" : "↓"} {Math.abs(trend).toFixed(1)}%
          </div>
        )}
      </div>
      {subValue && <div className="text-xs text-[var(--text-secondary)] mt-1">{subValue}</div>}
    </div>
  );
}

export function LoadingSkeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <div className={`animate-pulse bg-[var(--bg-elevated)] rounded-md ${className}`} />;
}

export function SectionHeader({
  title,
  subtitle,
  badge,
}: {
  title: string;
  subtitle?: string;
  badge?: string;
}) {
  return (
    <div className="mb-8 border-b border-[var(--border-subtle)] pb-6">
      <div className="flex items-center gap-3 mb-2">
        <h2 className="font-display text-3xl font-semibold">{title}</h2>
        {badge && (
          <span className="bg-[var(--accent-emerald)] text-[var(--on-accent-emerald)] text-[10px] font-mono px-2 py-0.5 rounded uppercase tracking-tighter">
            {badge}
          </span>
        )}
      </div>
      {subtitle && <p className="text-[var(--text-secondary)] max-w-2xl">{subtitle}</p>}
    </div>
  );
}

export function StatBar({
  label,
  value,
  colorClass = "bg-[var(--accent-emerald)]",
}: {
  label: string;
  value: number;
  colorClass?: string;
}) {
  const pct = Math.min(100, Math.max(0, value * 100));
  return (
    <div className="space-y-1.5">
      <div className="flex justify-between text-xs font-medium">
        <span>{label}</span>
        <span className="num">{pct.toFixed(1)}%</span>
      </div>
      <div className="h-1.5 w-full bg-[var(--bg-elevated)] rounded-full overflow-hidden">
        <div className={`h-full transition-all duration-1000 ${colorClass}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}