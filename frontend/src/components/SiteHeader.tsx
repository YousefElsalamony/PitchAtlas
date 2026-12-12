"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import PitchAtlasLogo from "@/components/PitchAtlasLogo";
import { ThemeToggle } from "@/components/ThemeProvider";
import { LeagueBadge } from "@/components/SportsBadges";

const NAV_ITEMS = [
  { label: "Overview", href: "/" },
  { label: "Observatory", href: "/observatory" },
  { label: "World & Cups", href: "/international" },
  { label: "Archive", href: "/archive" },
  { label: "Lab", href: "/lab" },
  { label: "Ratings", href: "/ratings" },
  { label: "Arena", href: "/arena" },
  { label: "Live Twins", href: "/simulation/live", matchPrefix: "/simulation" },
  { label: "Research", href: "/research" },
  { label: "Report", href: "/report" },
];

const QUICK_LEAGUES = [
  { code: "E0", label: "Premier League" },
  { code: "SP1", label: "La Liga" },
  { code: "D1", label: "Bundesliga" },
  { code: "I1", label: "Serie A" },
  { code: "F1", label: "Ligue 1" },
  { code: "N1", label: "Eredivisie" },
  { code: "P1", label: "Primeira Liga" },
  { code: "T1", label: "Super Lig" },
  { code: "E1", label: "Championship" },
];

function isActivePath(pathname: string, href: string, matchPrefix?: string) {
  if (href === "/") return pathname === "/";
  const prefix = matchPrefix ?? href;
  return pathname === href || pathname.startsWith(prefix + "/");
}

export default function SiteHeader() {
  const pathname = usePathname() || "/";
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => setMenuOpen(false));
    return () => window.cancelAnimationFrame(id);
  }, [pathname]);

  const openSearch = () => {
    window.dispatchEvent(new Event("pitchatlas:open-command"));
  };

  return (
    <header className="sticky top-0 z-40 border-b border-border-subtle bg-[var(--header-bg)] text-text-primary">
      <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-6">
          <Link href="/" className="shrink-0 rounded-md" aria-label="PitchAtlas home">
            <PitchAtlasLogo idPrefix="nav" />
          </Link>

          <nav className="hidden items-center gap-1 lg:flex" aria-label="Primary">
            {NAV_ITEMS.map((item) => {
              const active = isActivePath(pathname, item.href, item.matchPrefix);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                    active
                      ? "bg-accent-emerald-soft text-accent-emerald"
                      : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2.5">
          <button
            type="button"
            onClick={openSearch}
            aria-label="Search clubs and leagues (Ctrl+K)"
            className="inline-flex h-8 items-center gap-2 rounded-full border border-border-strong bg-elevated px-2.5 text-xs text-text-secondary transition-colors hover:border-accent-emerald hover:text-text-primary sm:px-3"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.3"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="M20 20l-3.5-3.5" />
            </svg>
            <span className="hidden md:inline">Search clubs &amp; leagues</span>
            <kbd className="hidden rounded border border-border-subtle bg-surface px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-muted sm:inline">
              Ctrl K
            </kbd>
          </button>

          <span className="hidden items-center gap-1.5 rounded-full border border-accent-emerald/30 bg-accent-emerald-soft px-2.5 py-1 text-[10.5px] font-semibold text-accent-emerald xl:inline-flex">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent-emerald" aria-hidden="true" />
            2026/27 LIVE
          </span>

          <ThemeToggle />

          <button
            type="button"
            onClick={() => setMenuOpen((v) => !v)}
            aria-expanded={menuOpen}
            aria-controls="mobile-primary-nav"
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border-strong bg-elevated text-text-secondary transition-colors hover:border-accent-emerald hover:text-text-primary lg:hidden"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
              {menuOpen ? (
                <path d="M6 6l12 12M18 6L6 18" />
              ) : (
                <path d="M4 7h16M4 12h16M4 17h16" />
              )}
            </svg>
          </button>
        </div>
      </div>

      {menuOpen && (
        <nav
          id="mobile-primary-nav"
          aria-label="Primary mobile"
          className="absolute inset-x-0 top-full z-50 border-b border-border-subtle bg-surface p-3 shadow-[var(--shadow-md)] lg:hidden"
        >
          <ul className="grid grid-cols-2 gap-1.5">
            {NAV_ITEMS.map((item) => {
              const active = isActivePath(pathname, item.href, item.matchPrefix);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    onClick={() => setMenuOpen(false)}
                    className={`block rounded-md px-3 py-2 text-sm font-semibold transition-colors ${
                      active
                        ? "bg-accent-emerald-soft text-accent-emerald"
                        : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                    }`}
                  >
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
      )}

      <div className="border-t border-border-subtle bg-subtle">
        <div className="no-scrollbar mx-auto flex max-w-[1440px] items-center gap-2 overflow-x-auto px-4 py-1.5 sm:px-6">
          <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider text-text-muted">
            2026/27 Twins:
          </span>
          {QUICK_LEAGUES.map((lg) => {
            const href = `/simulation/live/${lg.code}`;
            const active = pathname === href;
            return (
              <Link
                key={lg.code}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors ${
                  active
                    ? "bg-accent-emerald-soft text-accent-emerald ring-1 ring-accent-emerald/40"
                    : "text-text-secondary hover:bg-elevated hover:text-text-primary"
                }`}
              >
                <LeagueBadge code={lg.code} compact />
                <span className="hidden sm:inline">{lg.label}</span>
              </Link>
            );
          })}
          <Link
            href="/simulation/live"
            className="ml-auto shrink-0 rounded-md px-2 py-0.5 text-[11px] font-semibold text-accent-emerald hover:underline"
          >
            All Leagues &rarr;
          </Link>
        </div>
      </div>
    </header>
  );
}
