"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ClubCrest, LeagueBadge, getLeagueInfo } from "@/components/SportsBadges";
import { fmtInt, fmtNum, fmtPct } from "@/lib/format";

export interface ContenderRow {
  team: string;
  titleProb: number | null;
  expPts: number | null;
  top4Prob: number | null;
  relegProb: number | null;
}

export interface LiveLeagueCardData {
  code: string;
  name: string;
  nSims: number;
  nTeams: number;
  remainingFixtures: number | null;
  asOfDate: string | null;
  favorite: ContenderRow | null;
  contenders: ContenderRow[];
}

export default function LiveLeaguesGrid({
  leagues,
}: {
  leagues: LiveLeagueCardData[];
}) {
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<"tightest" | "dominant" | "fixtures">("tightest");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = leagues.filter((lg) => {
      if (!q) return true;
      return (
        lg.code.toLowerCase().includes(q) ||
        lg.name.toLowerCase().includes(q) ||
        (lg.favorite?.team.toLowerCase().includes(q) ?? false) ||
        lg.contenders.some((c) => c.team.toLowerCase().includes(q))
      );
    });

    return [...list].sort((a, b) => {
      const pa = a.favorite?.titleProb ?? 0;
      const pb = b.favorite?.titleProb ?? 0;
      if (sortBy === "tightest") return pa - pb;
      if (sortBy === "dominant") return pb - pa;
      return (b.remainingFixtures ?? 0) - (a.remainingFixtures ?? 0);
    });
  }, [leagues, search, sortBy]);

  return (
    <div className="space-y-5">
      <div className="studio-card flex flex-wrap items-center justify-between gap-3 p-3.5">
        <div className="relative min-w-[220px] max-w-md flex-1">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter leagues or title contenders (Arsenal, Bayern, Real Madrid...)"
            aria-label="Filter live leagues or title contenders"
            className="w-full rounded-lg border border-border-strong bg-elevated px-3.5 py-2 text-xs text-text-primary placeholder:text-text-muted focus:border-accent-emerald"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Sort live leagues">
          <span className="mr-1 text-[11px] font-semibold text-text-muted">Sort:</span>
          {[
            { id: "tightest", label: "Tightest Title Race" },
            { id: "dominant", label: "Strongest Favorite" },
            { id: "fixtures", label: "Most Fixtures Left" },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={sortBy === opt.id}
              onClick={() => setSortBy(opt.id as "tightest" | "dominant" | "fixtures")}
              className={`rounded-md px-2.5 py-1.5 text-[11px] font-semibold transition-colors ${
                sortBy === opt.id
                  ? "bg-accent-emerald text-on-accent-emerald"
                  : "border border-border-subtle bg-elevated text-text-secondary hover:border-accent-emerald hover:text-text-primary"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="studio-card p-8 text-center">
          <p className="text-sm text-text-secondary">
            No live league twins match &ldquo;{search}&rdquo;.
          </p>
          <button
            type="button"
            onClick={() => setSearch("")}
            className="mt-3 rounded-md border border-border-strong bg-elevated px-3 py-1.5 text-xs font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
          >
            Clear filter
          </button>
        </div>
      ) : (
        <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((lg) => {
            const info = getLeagueInfo(lg.code);
            const fav = lg.favorite;
            const favPct = Math.max(0, Math.min(100, (fav?.titleProb ?? 0) * 100));

            return (
              <Link
                key={lg.code}
                href={`/simulation/live/${lg.code}`}
                className="studio-card group flex flex-col justify-between overflow-hidden transition-colors hover:border-accent-emerald"
              >
                <div>
                  <div className="h-1 w-full" style={{ backgroundColor: info.bg }} />

                  <div className="p-5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <LeagueBadge code={lg.code} compact />
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                            {info.country}
                          </span>
                        </div>
                        <h3 className="font-display text-lg font-bold text-text-primary transition-colors group-hover:text-accent-emerald">
                          {lg.name}
                        </h3>
                      </div>

                      <div className="text-right">
                        <span className="inline-block rounded-md bg-elevated px-2 py-1 text-[10.5px] font-semibold text-text-secondary">
                          {lg.remainingFixtures != null
                            ? `${fmtInt(lg.remainingFixtures)} matches left`
                            : `${fmtInt(lg.nTeams)} clubs`}
                        </span>
                      </div>
                    </div>

                    {fav ? (
                      <div className="mt-4 rounded-lg border border-border-subtle bg-elevated p-3.5">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-2.5">
                            <ClubCrest name={fav.team} size={32} />
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-wider text-accent-emerald">
                                Title Favorite
                              </div>
                              <div className="truncate text-sm font-bold text-text-primary">
                                {fav.team}
                              </div>
                            </div>
                          </div>

                          <div className="text-right">
                            <div className="num text-lg font-extrabold text-accent-emerald">
                              {fmtPct(fav.titleProb)}
                            </div>
                            <div className="num text-[11px] font-medium text-text-muted">
                              {fav.expPts != null ? `${fmtNum(fav.expPts, 1)} xPts` : "Title Prob"}
                            </div>
                          </div>
                        </div>

                        <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                          <div
                            className="h-full rounded-full bg-accent-emerald"
                            style={{ width: `${Math.max(4, favPct)}%` }}
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="mt-4 rounded-lg border border-border-subtle bg-elevated p-3 text-xs text-text-muted">
                        Open the full {lg.name} Monte Carlo simulation table.
                      </div>
                    )}

                    {lg.contenders.length > 1 && (
                      <div className="mt-4 space-y-2">
                        <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-text-muted">
                          <span>Top Title Contenders</span>
                          <span>Title % · xPts</span>
                        </div>
                        {lg.contenders.slice(0, 3).map((c, idx) => (
                          <div
                            key={c.team}
                            className="flex items-center justify-between gap-2 text-xs"
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <span className="num w-4 text-[11px] font-bold text-text-muted">
                                {idx + 1}.
                              </span>
                              <ClubCrest name={c.team} size={20} />
                              <span className="truncate font-medium text-text-primary">
                                {c.team}
                              </span>
                            </div>
                            <div className="num shrink-0 font-semibold text-text-secondary">
                              <span className="text-accent-emerald">{fmtPct(c.titleProb)}</span>
                              {c.expPts != null && (
                                <span className="ml-2 text-text-muted">
                                  {fmtNum(c.expPts, 1)}
                                </span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center justify-between border-t border-border-subtle bg-elevated px-5 py-2.5 text-[11px] font-semibold">
                  <span className="text-text-muted">
                    {fmtInt(lg.nSims)} Monte Carlo sims
                    {lg.asOfDate ? ` · ${lg.asOfDate}` : ""}
                  </span>
                  <span className="text-accent-emerald transition-transform group-hover:translate-x-0.5">
                    Full Table &rarr;
                  </span>
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
