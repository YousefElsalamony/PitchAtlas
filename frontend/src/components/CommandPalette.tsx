"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { apiUrl } from "@/lib/config";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";

interface QuickItem {
  id: string;
  label: string;
  sub: string;
  href: string;
  kind: "page" | "league" | "club";
  code?: string;
}

const STATIC_ITEMS: QuickItem[] = [
  { id: "p-home", label: "Overview & Telemetry Hub", sub: "Home dashboard", href: "/", kind: "page" },
  { id: "p-live", label: "Live 2026/27 Season Twins", sub: "10,000 Monte Carlo runs per league", href: "/simulation/live", kind: "page" },
  { id: "p-obs", label: "Global Football Observatory", sub: "Interactive satellite & atlas map (40 leagues)", href: "/observatory", kind: "page" },
  { id: "international", label: "World & Cups", sub: "FIFA World Cup, UEFA Champions League & Nations Elo", href: "/international", kind: "page" },
  { id: "lab", label: "Analytics Lab", sub: "xPts Justice, Fixture SOS, 10k Knockout Sim & Player Radar", href: "/lab", kind: "page" },
  { id: "p-rat", label: "Club Power Ratings & H2H Simulator", sub: "1,290 clubs · Elo & matchup predictor", href: "/ratings", kind: "page" },
  { id: "p-lrat", label: "League Strength Index", sub: "38 global divisions ranked", href: "/ratings/leagues", kind: "page" },
  { id: "p-arena", label: "Leak-Free Model Arena", sub: "Walk-forward benchmarks, SHAP & conformal sets", href: "/arena", kind: "page" },
  { id: "p-hist", label: "Historical Backvalidation", sub: "Brier Skill Score across 6 historical cases", href: "/simulation/historical", kind: "page" },
  { id: "p-cf", label: "Counterfactual Scenarios", sub: "Paired Monte Carlo experiments", href: "/simulation/counterfactuals", kind: "page" },
  { id: "p-res", label: "Causal Research Lab", sub: "5 empirical football studies", href: "/research", kind: "page" },
  { id: "p-hfa", label: "Home-Field Advantage Decay", sub: "32 seasons meta-analysis", href: "/research/home-advantage", kind: "page" },
  { id: "p-cov", label: "COVID-19 Ghost Games Study", sub: "38-league causal crowd experiment", href: "/research/covid", kind: "page" },
  { id: "p-ref", label: "British Referee Bias Lab", sub: "558 officials empirical-Bayes ranking", href: "/research/referee", kind: "page" },
  { id: "p-pro", label: "Promotion Shock & Survival", sub: "819 promotion transitions", href: "/research/promotion", kind: "page" },
  { id: "p-rul", label: "Rules & 3-Point Era Study", sub: "Policy shock econometrics", href: "/research/rules", kind: "page" },
  { id: "p-rep", label: "Master Publication Report", sub: "Full monograph & 300 DPI figures", href: "/report", kind: "page" },
  { id: "l-e0", label: "Premier League (2026/27 Live Twin)", sub: "England · Tier 1", href: "/simulation/live/E0", kind: "league", code: "E0" },
  { id: "l-sp1", label: "La Liga (2026/27 Live Twin)", sub: "Spain · Tier 1", href: "/simulation/live/SP1", kind: "league", code: "SP1" },
  { id: "l-d1", label: "Bundesliga (2026/27 Live Twin)", sub: "Germany · Tier 1", href: "/simulation/live/D1", kind: "league", code: "D1" },
  { id: "l-i1", label: "Serie A (2026/27 Live Twin)", sub: "Italy · Tier 1", href: "/simulation/live/I1", kind: "league", code: "I1" },
  { id: "l-f1", label: "Ligue 1 (2026/27 Live Twin)", sub: "France · Tier 1", href: "/simulation/live/F1", kind: "league", code: "F1" },
  { id: "l-n1", label: "Eredivisie (2026/27 Live Twin)", sub: "Netherlands · Tier 1", href: "/simulation/live/N1", kind: "league", code: "N1" },
  { id: "l-p1", label: "Primeira Liga (2026/27 Live Twin)", sub: "Portugal · Tier 1", href: "/simulation/live/P1", kind: "league", code: "P1" },
  { id: "l-t1", label: "Super Lig (2026/27 Live Twin)", sub: "Turkey · Tier 1", href: "/simulation/live/T1", kind: "league", code: "T1" },
  { id: "l-e1", label: "Championship (2026/27 Live Twin)", sub: "England · Tier 2", href: "/simulation/live/E1", kind: "league", code: "E1" },
];

export default function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [clubs, setClubs] = useState<QuickItem[]>([]);
  const [clubsLoading, setClubsLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const lastFocusedRef = useRef<HTMLElement | null>(null);
  const loadedClubsRef = useRef(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    };
    const onOpenEvt = () => setOpen(true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("pitchatlas-open-search", onOpenEvt);
    window.addEventListener("pitchatlas:open-command", onOpenEvt);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("pitchatlas-open-search", onOpenEvt);
      window.removeEventListener("pitchatlas:open-command", onOpenEvt);
    };
  }, []);

  useEffect(() => {
    if (!open) return;

    lastFocusedRef.current = document.activeElement as HTMLElement | null;
    const raf = window.requestAnimationFrame(() => {
      setQuery("");
      setActiveIdx(0);
      inputRef.current?.focus();
    });

    if (!loadedClubsRef.current) {
      loadedClubsRef.current = true;
      void Promise.resolve().then(() => setClubsLoading(true));
      fetch(apiUrl("/ratings/top?limit=1290"))
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          const list = Array.isArray(data)
            ? data
            : Array.isArray(data?.clubs)
              ? data.clubs
              : Array.isArray(data?.items)
                ? data.items
                : Array.isArray(data?.rows)
                  ? data.rows
                  : [];
          const mapped: QuickItem[] = list.slice(0, 1290).map((c: Record<string, unknown>, i: number) => {
            const name = String(c.team ?? c.club ?? c.name ?? "");
            const lc = String(c.league_code ?? c.league ?? "");
            const elo =
              typeof c.elo === "number"
                ? Math.round(c.elo)
                : typeof c.rating === "number"
                  ? Math.round(c.rating)
                  : null;
            return {
              id: `c-${i}-${name}`,
              label: name,
              sub: `${lc}${elo !== null ? ` · Elo ${elo}` : ""}`,
              href: `/ratings?q=${encodeURIComponent(name)}`,
              kind: "club",
              code: lc,
            };
          });
          setClubs(mapped.filter((x) => x.label.length > 0));
        })
        .catch(() => {})
        .finally(() => setClubsLoading(false));
    }

    return () => {
      window.cancelAnimationFrame(raf);
      lastFocusedRef.current?.focus?.();
    };
  }, [open]);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return STATIC_ITEMS.slice(0, 10);
    const pool = [...STATIC_ITEMS, ...clubs];
    return pool
      .filter(
        (it) =>
          it.label.toLowerCase().includes(q) ||
          it.sub.toLowerCase().includes(q) ||
          (it.code && it.code.toLowerCase().includes(q))
      )
      .slice(0, 14);
  }, [query, clubs]);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => setActiveIdx(0));
    return () => window.cancelAnimationFrame(id);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    document.getElementById(`cmdk-option-${activeIdx}`)?.scrollIntoView({ block: "nearest" });
  }, [activeIdx, open]);

  if (!open) return null;

  const navigate = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  const trapFocus = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Tab" || !panelRef.current) return;
    const focusables = Array.from(
      panelRef.current.querySelectorAll<HTMLElement>('input, button:not([disabled]), [href]')
    ).filter((el) => el.tabIndex !== -1);
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey) {
      if (active === first || !panelRef.current.contains(active)) {
        e.preventDefault();
        last.focus();
      }
    } else if (active === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return (
    <div
      className="fixed inset-0 z-[9000] flex items-start justify-center bg-scrim px-4 pt-[11vh]"
      onClick={(e) => {
        if (e.target === e.currentTarget) setOpen(false);
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label="Global PitchAtlas search"
        onKeyDown={trapFocus}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-border-strong bg-surface shadow-[var(--shadow-lg)]"
      >
        <div className="flex items-center gap-3 border-b border-border-subtle px-4 py-3">
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            className="shrink-0 text-accent-emerald"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-3.5-3.5" />
          </svg>
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((i) => Math.min(i + 1, Math.max(0, results.length - 1)));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter" && results[activeIdx]) {
                e.preventDefault();
                navigate(results[activeIdx].href);
              }
            }}
            role="combobox"
            aria-expanded="true"
            aria-label="Search clubs, leagues and pages"
            aria-controls="cmdk-results"
            aria-autocomplete="list"
            aria-activedescendant={results.length > 0 ? `cmdk-option-${activeIdx}` : undefined}
            placeholder="Search any club (Arsenal, Real Madrid...), league (E0, SP1...), or study..."
            className="w-full bg-transparent text-sm text-text-primary placeholder:text-text-muted focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close search"
            className="rounded border border-border-subtle px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-muted transition-colors hover:border-border-strong hover:text-text-primary"
          >
            ESC
          </button>
        </div>

        <div
          id="cmdk-results"
          role="listbox"
          aria-label="Search results"
          className="custom-scrollbar max-h-[55vh] overflow-y-auto p-2"
        >
          {results.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-text-muted">
              {clubsLoading && query.trim().length > 0
                ? "Loading clubs…"
                : `No clubs, leagues, or modules matched \u201c${query}\u201d.`}
            </div>
          ) : (
            results.map((item, idx) => (
              <button
                key={item.id}
                id={`cmdk-option-${idx}`}
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                onClick={() => navigate(item.href)}
                onMouseEnter={() => setActiveIdx(idx)}
                className={`flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left transition-colors ${
                  idx === activeIdx
                    ? "bg-accent-emerald-soft text-text-primary"
                    : "text-text-secondary hover:bg-elevated"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  {item.kind === "club" ? (
                    <ClubCrest name={item.label} size={24} />
                  ) : item.kind === "league" && item.code ? (
                    <LeagueBadge code={item.code} compact />
                  ) : (
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-accent-emerald-soft font-mono text-[10px] font-bold text-accent-emerald">
                      PA
                    </span>
                  )}
                  <span className="min-w-0">
                    <span className="block truncate text-xs font-semibold text-text-primary">
                      {item.label}
                    </span>
                    <span className="block truncate text-[11px] text-text-muted">
                      {item.sub}
                    </span>
                  </span>
                </span>
                <span className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                  {item.kind}
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
