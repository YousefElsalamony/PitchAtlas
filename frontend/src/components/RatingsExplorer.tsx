"use client";

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";
import { fmtInt, fmtNum } from "@/lib/format";

export interface ClubRatingRow {
  rank: number;
  team: string;
  league_code: string;
  elo: number;
  n_matches: number | null;
  last_match_date: string | null;
}

const TOP_FILTER_LEAGUES = ["ALL", "E0", "SP1", "D1", "I1", "F1", "N1", "P1", "BRA", "ARG", "T1", "E1"];

function computeMatchupProbs(homeElo: number, awayElo: number, neutral: boolean) {
  const hfa = neutral ? 0 : 58; // standard pure-football modern HFA in Elo points
  const diff = homeElo + hfa - awayElo;
  const expectedHome = 1 / (1 + Math.pow(10, -diff / 400));
  // Draw rate peaks around 0.275 for evenly matched clubs and tapers smoothly with Elo gap
  const drawProb = Math.max(0.11, 0.275 * Math.exp(-(diff * diff) / (2 * 245 * 245)));
  const homeWin = Math.max(0.02, expectedHome - drawProb / 2);
  const awayWin = Math.max(0.02, 1 - homeWin - drawProb);
  const sum = homeWin + drawProb + awayWin;
  return {
    home: homeWin / sum,
    draw: drawProb / sum,
    away: awayWin / sum,
  };
}

export default function RatingsExplorer({ clubs }: { clubs: ClubRatingRow[] }) {
  const searchParams = useSearchParams();
  const initialQ = searchParams.get("q") ?? "";

  const [query, setQuery] = useState(initialQ);
  const [leagueFilter, setLeagueFilter] = useState("ALL");
  const [sortKey, setSortKey] = useState<"rank" | "elo" | "n_matches">("rank");
  const [sortAsc, setSortAsc] = useState(true);
  const [limit, setLimit] = useState(100);

  const [homeClub, setHomeClub] = useState<ClubRatingRow | null>(clubs[0] ?? null);
  const [awayClub, setAwayClub] = useState<ClubRatingRow | null>(clubs[1] ?? null);
  const [neutralVenue, setNeutralVenue] = useState(false);

  useEffect(() => {
    const qParam = searchParams.get("q");
    if (qParam == null) return;
    const id = window.requestAnimationFrame(() => setQuery(qParam));
    return () => window.cancelAnimationFrame(id);
  }, [searchParams]);

  const { maxElo, minElo } = useMemo(() => {
    if (clubs.length === 0) return { maxElo: 2000, minElo: 1200 };
    let hi = -Infinity;
    let lo = Infinity;
    for (const c of clubs) {
      if (c.elo > hi) hi = c.elo;
      if (c.elo < lo) lo = c.elo;
    }
    return { maxElo: hi, minElo: lo };
  }, [clubs]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const arr = clubs.filter((c) => {
      if (leagueFilter !== "ALL" && c.league_code !== leagueFilter) return false;
      if (!q) return true;
      return (
        c.team.toLowerCase().includes(q) ||
        c.league_code.toLowerCase().includes(q)
      );
    });

    return [...arr].sort((a, b) => {
      const va = sortKey === "rank" ? a.rank : sortKey === "elo" ? a.elo : a.n_matches ?? 0;
      const vb = sortKey === "rank" ? b.rank : sortKey === "elo" ? b.elo : b.n_matches ?? 0;
      return sortAsc ? va - vb : vb - va;
    });
  }, [clubs, query, leagueFilter, sortKey, sortAsc]);

  const probs = useMemo(() => {
    if (!homeClub || !awayClub) return null;
    return computeMatchupProbs(homeClub.elo, awayClub.elo, neutralVenue);
  }, [homeClub, awayClub, neutralVenue]);

  const toggleSort = (k: "rank" | "elo" | "n_matches") => {
    if (sortKey === k) {
      setSortAsc((v) => !v);
    } else {
      setSortKey(k);
      setSortAsc(k === "rank");
    }
  };

  const sortIndicator = (k: "rank" | "elo" | "n_matches") =>
    sortKey === k ? (sortAsc ? "\u25B2" : "\u25BC") : "";

  return (
    <div className="space-y-6">
      {homeClub && awayClub && probs && (
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle bg-elevated px-4 py-3 sm:px-5">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-accent-emerald" aria-hidden="true" />
              <h2 className="font-display text-sm font-bold text-text-primary">
                Live Head-to-Head Matchup Simulator
              </h2>
              <span className="hidden text-xs text-text-muted sm:inline">
                Pick any club below to set the home and away sides.
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  const h = homeClub;
                  setHomeClub(awayClub);
                  setAwayClub(h);
                }}
                className="rounded-md border border-border-strong bg-surface px-2.5 py-1 text-[11px] font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
              >
                Swap Sides
              </button>
              <button
                type="button"
                aria-pressed={neutralVenue}
                onClick={() => setNeutralVenue((v) => !v)}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  neutralVenue
                    ? "bg-accent-gold text-on-accent-gold"
                    : "border border-border-strong bg-surface text-text-secondary hover:border-accent-gold hover:text-text-primary"
                }`}
              >
                {neutralVenue ? "Neutral Venue" : "Home Advantage (+58 Elo)"}
              </button>
            </div>
          </div>

          <div className="p-4 sm:p-5">
            <div className="grid items-center gap-4 md:grid-cols-[1fr_auto_1fr]">
              <div className="flex items-center gap-3">
                <ClubCrest name={homeClub.team} size={42} />
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-accent-emerald">
                      {neutralVenue ? "Club A" : "Home"}
                    </span>
                    <LeagueBadge code={homeClub.league_code} compact />
                  </div>
                  <div className="truncate font-display text-lg font-extrabold text-text-primary">
                    {homeClub.team}
                  </div>
                  <div className="num text-xs text-text-muted">
                    Rank #{homeClub.rank} · Elo <strong className="text-text-primary">{fmtNum(homeClub.elo, 1)}</strong>
                  </div>
                </div>
              </div>

              <div className="text-center">
                <div className="inline-flex items-center justify-center rounded-full border border-border-strong bg-elevated px-3.5 py-1.5 font-display text-xs font-extrabold tracking-widest text-text-muted">
                  VS
                </div>
                <div className="num mt-1 text-[11px] text-text-muted">
                  &Delta; {fmtNum(homeClub.elo - awayClub.elo, 1)} Elo
                </div>
              </div>

              <div className="flex items-center justify-start gap-3 md:justify-end md:text-right">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 md:justify-end">
                    <LeagueBadge code={awayClub.league_code} compact />
                    <span className="text-[10px] font-bold uppercase tracking-wider text-accent-sky">
                      {neutralVenue ? "Club B" : "Away"}
                    </span>
                  </div>
                  <div className="truncate font-display text-lg font-extrabold text-text-primary">
                    {awayClub.team}
                  </div>
                  <div className="num text-xs text-text-muted">
                    Rank #{awayClub.rank} · Elo <strong className="text-text-primary">{fmtNum(awayClub.elo, 1)}</strong>
                  </div>
                </div>
                <ClubCrest name={awayClub.team} size={42} />
              </div>
            </div>

            <div className="mt-5">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs font-bold">
                <span className="num text-accent-emerald">
                  {homeClub.team} {(probs.home * 100).toFixed(1)}%
                </span>
                <span className="num text-accent-gold">
                  Draw {(probs.draw * 100).toFixed(1)}%
                </span>
                <span className="num text-accent-sky">
                  {(probs.away * 100).toFixed(1)}% {awayClub.team}
                </span>
              </div>
              <div
                className="flex h-3 w-full overflow-hidden rounded-full bg-subtle"
                role="img"
                aria-label={`Win probabilities: ${homeClub.team} ${(probs.home * 100).toFixed(1)}%, draw ${(probs.draw * 100).toFixed(1)}%, ${awayClub.team} ${(probs.away * 100).toFixed(1)}%`}
              >
                <div
                  className="bg-accent-emerald transition-all duration-300"
                  style={{ width: `${probs.home * 100}%` }}
                />
                <div
                  className="bg-accent-gold transition-all duration-300"
                  style={{ width: `${probs.draw * 100}%` }}
                />
                <div
                  className="bg-accent-sky transition-all duration-300"
                  style={{ width: `${probs.away * 100}%` }}
                />
              </div>
            </div>
          </div>
        </section>
      )}

      <section className="studio-card overflow-hidden">
        <div className="space-y-3 border-b border-border-subtle p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-display text-base font-bold text-text-primary">
                Global Club Elo Rankings ({fmtInt(filtered.length)} Clubs)
              </h2>
              <p className="text-xs text-text-muted">
                Pure-football dynamic Elo ratings across 40 leagues built only from on-pitch results.
              </p>
            </div>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search club or league code..."
              aria-label="Search clubs or league codes"
              className="w-full max-w-xs rounded-lg border border-border-strong bg-elevated px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-accent-emerald"
            />
          </div>

          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by league">
            {TOP_FILTER_LEAGUES.map((code) => (
              <button
                key={code}
                type="button"
                aria-pressed={leagueFilter === code}
                onClick={() => {
                  setLeagueFilter(code);
                  setLimit(100);
                }}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  leagueFilter === code
                    ? "bg-accent-emerald text-on-accent-emerald"
                    : "border border-border-subtle bg-elevated text-text-secondary hover:border-accent-emerald"
                }`}
              >
                {code === "ALL" ? "All 38 Leagues" : code}
              </button>
            ))}
          </div>
        </div>

        <div className="custom-scrollbar overflow-x-auto">
          <table className="studio-table min-w-[760px]">
            <thead>
              <tr>
                <th
                  scope="col"
                  aria-sort={sortKey === "rank" ? (sortAsc ? "ascending" : "descending") : "none"}
                  className="w-16 text-left"
                >
                  <button
                    type="button"
                    onClick={() => toggleSort("rank")}
                    className="inline-flex items-center gap-1 font-mono text-[10px] font-semibold uppercase tracking-[0.08em] transition-colors hover:text-text-primary"
                  >
                    Rank <span aria-hidden="true">{sortIndicator("rank")}</span>
                  </button>
                </th>
                <th scope="col" className="text-left">Club</th>
                <th scope="col" className="text-left">League</th>
                <th
                  scope="col"
                  aria-sort={sortKey === "elo" ? (sortAsc ? "ascending" : "descending") : "none"}
                  className="text-right"
                >
                  <button
                    type="button"
                    onClick={() => toggleSort("elo")}
                    className="inline-flex items-center gap-1 font-mono text-[10px] font-semibold uppercase tracking-[0.08em] transition-colors hover:text-text-primary"
                  >
                    Elo Rating <span aria-hidden="true">{sortIndicator("elo")}</span>
                  </button>
                </th>
                <th scope="col" className="hidden text-left md:table-cell">Strength Index</th>
                <th
                  scope="col"
                  aria-sort={sortKey === "n_matches" ? (sortAsc ? "ascending" : "descending") : "none"}
                  className="text-right"
                >
                  <button
                    type="button"
                    onClick={() => toggleSort("n_matches")}
                    className="inline-flex items-center gap-1 font-mono text-[10px] font-semibold uppercase tracking-[0.08em] transition-colors hover:text-text-primary"
                  >
                    Matches <span aria-hidden="true">{sortIndicator("n_matches")}</span>
                  </button>
                </th>
                <th scope="col" className="text-right">H2H Compare</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-xs text-text-muted">
                    No clubs match the current search and league filter.
                  </td>
                </tr>
              ) : (
                filtered.slice(0, limit).map((c) => {
                  const barPct = Math.max(
                    6,
                    Math.min(100, ((c.elo - minElo) / Math.max(1, maxElo - minElo)) * 100)
                  );
                  const isHome = homeClub?.team === c.team;
                  const isAway = awayClub?.team === c.team;

                  return (
                    <tr key={`${c.rank}-${c.team}`}>
                      <td className="num font-bold text-text-muted">#{c.rank}</td>
                      <td>
                        <div className="flex items-center gap-2.5">
                          <ClubCrest name={c.team} size={26} />
                          <span className="font-semibold text-text-primary">{c.team}</span>
                        </div>
                      </td>
                      <td>
                        <LeagueBadge code={c.league_code} compact />
                      </td>
                      <td className="num text-right font-bold text-text-primary">
                        {fmtNum(c.elo, 1)}
                      </td>
                      <td className="hidden md:table-cell">
                        <div className="h-2 w-32 overflow-hidden rounded-full bg-subtle">
                          <div
                            className="h-full rounded-full bg-accent-emerald"
                            style={{ width: `${barPct}%` }}
                          />
                        </div>
                      </td>
                      <td className="num text-right text-text-muted">
                        {c.n_matches != null ? fmtInt(c.n_matches) : "-"}
                      </td>
                      <td className="text-right">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            aria-pressed={isHome}
                            aria-label={`Set ${c.team} as home club`}
                            onClick={() => setHomeClub(c)}
                            className={`rounded px-2 py-0.5 text-[10.5px] font-bold transition-colors ${
                              isHome
                                ? "bg-accent-emerald text-on-accent-emerald"
                                : "border border-border-strong text-text-secondary hover:border-accent-emerald hover:text-accent-emerald"
                            }`}
                          >
                            Home
                          </button>
                          <button
                            type="button"
                            aria-pressed={isAway}
                            aria-label={`Set ${c.team} as away club`}
                            onClick={() => setAwayClub(c)}
                            className={`rounded px-2 py-0.5 text-[10.5px] font-bold transition-colors ${
                              isAway
                                ? "bg-accent-sky text-on-accent-sky"
                                : "border border-border-strong text-text-secondary hover:border-accent-sky hover:text-accent-sky"
                            }`}
                          >
                            Away
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {filtered.length > limit && (
          <div className="border-t border-border-subtle p-3 text-center">
            <button
              type="button"
              onClick={() => setLimit((n) => n + 150)}
              className="rounded-md border border-border-strong bg-elevated px-4 py-1.5 text-xs font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
            >
              Load More Clubs ({fmtInt(filtered.length - limit)} remaining)
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
