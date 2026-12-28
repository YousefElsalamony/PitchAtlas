"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";
import type { LeagueHfaRow, LeagueInfo } from "@/lib/types";

export interface AtStakeItem {
  league_code: string;
  date?: string | null;
  home_team: string;
  away_team: string;
  objective?: string | null;
  leverage: number;
  team?: string | null;
  swing_pct?: number | null;
}

export default function ObservatoryQuantDock({
  leagues,
  hfaRows,
  atStake,
}: {
  leagues: LeagueInfo[];
  hfaRows: LeagueHfaRow[];
  atStake: AtStakeItem[];
}) {
  const [leagueA, setLeagueA] = useState<string>(
    leagues.find((l) => l.league_code === "E0")?.league_code ?? leagues[0]?.league_code ?? "E0"
  );
  const [leagueB, setLeagueB] = useState<string>(
    leagues.find((l) => l.league_code === "D1")?.league_code ?? leagues[1]?.league_code ?? "D1"
  );
  const [stakeFilter, setStakeFilter] = useState<string>("ALL");

  const hfaMap = useMemo(() => {
    const m = new Map<string, LeagueHfaRow>();
    for (const r of hfaRows) m.set(r.league_code, r);
    return m;
  }, [hfaRows]);

  const infoA = useMemo(
    () => leagues.find((l) => l.league_code === leagueA) ?? leagues[0],
    [leagues, leagueA]
  );
  const infoB = useMemo(
    () => leagues.find((l) => l.league_code === leagueB) ?? leagues[1] ?? leagues[0],
    [leagues, leagueB]
  );

  const hfaA = infoA ? hfaMap.get(infoA.league_code) : undefined;
  const hfaB = infoB ? hfaMap.get(infoB.league_code) : undefined;

  const stakeLeagues = useMemo(() => {
    const s = new Set<string>();
    for (const row of atStake) if (row.league_code) s.add(row.league_code);
    return ["ALL", ...Array.from(s).sort()];
  }, [atStake]);

  const filteredStake = useMemo(() => {
    const rows = stakeFilter === "ALL" ? atStake : atStake.filter((r) => r.league_code === stakeFilter);
    return rows.slice(0, 8);
  }, [atStake, stakeFilter]);

  const matchesA = hfaA?.n_matches ?? 0;
  const matchesB = hfaB?.n_matches ?? 0;
  const hfaGoalsA = hfaA?.hfa_goals_latest ?? 0;
  const hfaGoalsB = hfaB?.hfa_goals_latest ?? 0;
  const homeWinA = (hfaA?.home_win_pct_latest ?? 0) * 100;
  const homeWinB = (hfaB?.home_win_pct_latest ?? 0) * 100;
  const goalsPerGameA = (hfaA?.avg_home_goals ?? 0) + (hfaA?.avg_away_goals ?? 0);
  const goalsPerGameB = (hfaB?.avg_home_goals ?? 0) + (hfaB?.avg_away_goals ?? 0);

  const maxMatches = Math.max(matchesA, matchesB, 1);
  const maxHfa = Math.max(Math.abs(hfaGoalsA), Math.abs(hfaGoalsB), 0.5);
  const maxGpg = Math.max(goalsPerGameA, goalsPerGameB, 3.2);

  return (
    <section className="mx-auto max-w-[1440px] px-4 pb-16 pt-8 md:px-6">
      <div className="grid gap-8 lg:grid-cols-2">
        <div className="rounded-xl border border-border-subtle bg-surface p-5">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-text-muted">
                Structural League Econometrics
              </div>
              <h2 className="mt-0.5 font-display text-lg font-bold text-text-primary">
                Head-to-Head League Comparator
              </h2>
            </div>
            <span className="rounded border border-border-subtle bg-canvas px-2 py-0.5 font-mono text-[10px] text-text-muted">
              {leagues.length} DIVISIONS
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Division A</span>
                {infoA && <LeagueBadge code={infoA.league_code} compact />}
              </div>
              <select
                aria-label="Select Division A"
                value={leagueA}
                onChange={(e) => setLeagueA(e.target.value)}
                className="w-full rounded border border-border-subtle bg-surface px-2 py-1.5 text-xs font-semibold text-text-primary focus:border-border-focus focus:outline-none"
              >
                {leagues.map((l) => (
                  <option key={l.league_code} value={l.league_code}>
                    {l.league_code} — {l.name} ({l.country})
                  </option>
                ))}
              </select>
            </div>

            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Division B</span>
                {infoB && <LeagueBadge code={infoB.league_code} compact />}
              </div>
              <select
                aria-label="Select Division B"
                value={leagueB}
                onChange={(e) => setLeagueB(e.target.value)}
                className="w-full rounded border border-border-subtle bg-surface px-2 py-1.5 text-xs font-semibold text-text-primary focus:border-border-focus focus:outline-none"
              >
                {leagues.map((l) => (
                  <option key={l.league_code} value={l.league_code}>
                    {l.league_code} — {l.name} ({l.country})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {infoA && infoB && (
            <div className="mt-5 space-y-4">
              <div>
                <div className="mb-1 flex justify-between font-mono text-[11px]">
                  <span className="num font-bold text-text-primary">{matchesA.toLocaleString("en-US")}</span>
                  <span className="text-[10px] uppercase tracking-wider text-text-muted">Season Sample Matches</span>
                  <span className="num font-bold text-text-primary">{matchesB.toLocaleString("en-US")}</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <div className="flex justify-end rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-primary" style={{ width: `${Math.max(8, (matchesA / maxMatches) * 100)}%` }} />
                  </div>
                  <div className="flex justify-start rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-secondary" style={{ width: `${Math.max(8, (matchesB / maxMatches) * 100)}%` }} />
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-1 flex justify-between font-mono text-[11px]">
                  <span className="num font-bold text-text-primary">+{hfaGoalsA.toFixed(3)} g</span>
                  <span className="text-[10px] uppercase tracking-wider text-text-muted">Home Advantage (Goals/Match)</span>
                  <span className="num font-bold text-text-primary">+{hfaGoalsB.toFixed(3)} g</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <div className="flex justify-end rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-primary" style={{ width: `${Math.max(8, (Math.abs(hfaGoalsA) / maxHfa) * 100)}%` }} />
                  </div>
                  <div className="flex justify-start rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-secondary" style={{ width: `${Math.max(8, (Math.abs(hfaGoalsB) / maxHfa) * 100)}%` }} />
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-1 flex justify-between font-mono text-[11px]">
                  <span className="num font-bold text-text-primary">{goalsPerGameA.toFixed(2)} g</span>
                  <span className="text-[10px] uppercase tracking-wider text-text-muted">Avg Total Goals / Match</span>
                  <span className="num font-bold text-text-primary">{goalsPerGameB.toFixed(2)} g</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <div className="flex justify-end rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-primary" style={{ width: `${Math.max(8, (goalsPerGameA / maxGpg) * 100)}%` }} />
                  </div>
                  <div className="flex justify-start rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-secondary" style={{ width: `${Math.max(8, (goalsPerGameB / maxGpg) * 100)}%` }} />
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-1 flex justify-between font-mono text-[11px]">
                  <span className="num font-bold text-text-primary">{homeWinA.toFixed(1)}%</span>
                  <span className="text-[10px] uppercase tracking-wider text-text-muted">Home Win Share</span>
                  <span className="num font-bold text-text-primary">{homeWinB.toFixed(1)}%</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <div className="flex justify-end rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-primary" style={{ width: `${Math.max(8, homeWinA)}%` }} />
                  </div>
                  <div className="flex justify-start rounded bg-canvas p-0.5">
                    <div className="h-2 rounded-md bg-text-secondary" style={{ width: `${Math.max(8, homeWinB)}%` }} />
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle pt-3 font-mono text-[11px]">
                <div className="flex items-center gap-3">
                  <Link href={`/ratings?q=${encodeURIComponent(infoA.league_code)}`} className="font-semibold text-text-primary hover:underline">
                    {infoA.league_code} Clubs &rarr;
                  </Link>
                  {infoA.has_live_2026_27_twin && (
                    <Link href={`/simulation/live/${infoA.league_code}`} className="text-text-secondary hover:text-text-primary hover:underline">
                      Live Twin
                    </Link>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  {infoB.has_live_2026_27_twin && (
                    <Link href={`/simulation/live/${infoB.league_code}`} className="text-text-secondary hover:text-text-primary hover:underline">
                      Live Twin
                    </Link>
                  )}
                  <Link href={`/ratings?q=${encodeURIComponent(infoB.league_code)}`} className="font-semibold text-text-primary hover:underline">
                    {infoB.league_code} Clubs &rarr;
                  </Link>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-border-subtle bg-surface p-5">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-text-muted">
                Monte Carlo Decision Leverage
              </div>
              <h2 className="mt-0.5 font-display text-lg font-bold text-text-primary">
                Highest At-Stake Fixtures (2026/27 Twins)
              </h2>
            </div>
            <Link href="/simulation/live" className="font-mono text-[11px] font-semibold text-text-primary hover:underline">
              All Twins &rarr;
            </Link>
          </div>

          <div className="mb-3 flex flex-wrap gap-1.5">
            {stakeLeagues.map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setStakeFilter(code)}
                className={`rounded border px-2 py-0.5 font-mono text-[10.5px] font-semibold transition-colors ${
                  stakeFilter === code
                    ? "border-text-primary bg-text-primary text-text-inverse"
                    : "border-border-subtle bg-canvas text-text-secondary hover:border-border-strong hover:text-text-primary"
                }`}
              >
                {code}
              </button>
            ))}
          </div>

          {filteredStake.length === 0 ? (
            <div className="rounded-lg border border-border-subtle bg-canvas p-6 text-center text-xs text-text-muted">
              No live at-stake leverage rows available for this filter.
            </div>
          ) : (
            <div className="divide-y divide-border-subtle/70 rounded-lg border border-border-subtle bg-canvas">
              {filteredStake.map((m, idx) => {
                const swing = m.swing_pct ?? m.leverage * 100;
                return (
                  <div
                    key={`${m.league_code}-${m.home_team}-${m.away_team}-${idx}`}
                    className="flex items-center justify-between gap-3 px-3 py-2.5 text-xs transition-colors hover:bg-surface"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <LeagueBadge code={m.league_code} compact />
                        <span className="inline-flex items-center gap-1 font-semibold text-text-primary">
                          <ClubCrest name={m.home_team} size={17} />
                          <span className="truncate">{m.home_team}</span>
                        </span>
                        <span className="font-mono text-[10px] text-text-muted">vs</span>
                        <span className="inline-flex items-center gap-1 font-semibold text-text-primary">
                          <ClubCrest name={m.away_team} size={17} />
                          <span className="truncate">{m.away_team}</span>
                        </span>
                      </div>
                      <div className="mt-1 flex items-center gap-2 font-mono text-[10px] text-text-muted">
                        <span className="uppercase">{m.objective ?? "title"}</span>
                        {m.team && <span>&middot; Focus: {m.team}</span>}
                        {m.date && <span>&middot; {m.date.slice(0, 10)}</span>}
                      </div>
                    </div>

                    <div className="shrink-0 text-right font-mono">
                      <div className="num text-xs font-bold text-text-primary">
                        &plusmn;{swing.toFixed(1)}%
                      </div>
                      <div className="text-[9.5px] uppercase tracking-wider text-text-muted">
                        Prob Swing
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
