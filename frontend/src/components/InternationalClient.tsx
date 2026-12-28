"use client";

import { NationFlag, resolveNationBadgeUrl } from "@/components/SportsBadges";
/* eslint-disable @next/next/no-img-element */

import { useMemo, useState } from "react";

export interface NationRankRow {
  rank: number;
  team: string;
  elo: number;
  peak_elo: number;
  peak_date: string;
  matches: number;
  wins: number;
  draws: number;
  losses: number;
  last_seen: string;
}

export interface InternationalAtlasData {
  generated_at: string;
  n_matches: number;
  date_min: string;
  date_max: string;
  n_nations: number;
  n_tournaments: number;
  world_cup_matches: number;
  afcon_matches: number;
  euro_matches: number;
  top_tournaments: { name: string; matches: number }[];
  rankings: NationRankRow[];
  egypt_rank: NationRankRow | null;
  saudi_rank: NationRankRow | null;
}

const NATION_ISO2: Record<string, string> = {
  Spain: "es", Argentina: "ar", France: "fr", England: "gb-eng", Brazil: "br",
  Portugal: "pt", Netherlands: "nl", Colombia: "co", Germany: "de", Italy: "it",
  Uruguay: "uy", Croatia: "hr", Belgium: "be", Switzerland: "ch", Denmark: "dk",
  Japan: "jp", Morocco: "ma", Senegal: "sn", Austria: "at", Ecuador: "ec",
  "United States": "us", Mexico: "mx", "South Korea": "kr", Iran: "ir",
  Australia: "au", Norway: "no", Turkey: "tr", Ukraine: "ua", Serbia: "rs",
  Sweden: "se", Poland: "pl", Egypt: "eg", "Saudi Arabia": "sa", Nigeria: "ng",
  Algeria: "dz", Tunisia: "tn", Cameroon: "cm", "Ivory Coast": "ci", Ghana: "gh",
  Qatar: "qa", Iraq: "iq", Jordan: "jo", "United Arab Emirates": "ae",
  "South Africa": "za", Mali: "ml", "DR Congo": "cd", Greece: "gr",
  Scotland: "gb-sct", Wales: "gb-wls", Hungary: "hu", "Czech Republic": "cz",
  Canada: "ca", Chile: "cl", Peru: "pe", Paraguay: "py", Venezuela: "ve",
  Russia: "ru", Romania: "ro", Slovakia: "sk", Slovenia: "si",
  "Costa Rica": "cr", Panama: "pa", Jamaica: "jm", Uzbekistan: "uz",
  Bahrain: "bh", Oman: "om", Palestine: "ps", Syria: "sy", Libya: "ly",
  "New Zealand": "nz", "Northern Ireland": "gb-nir", "Republic of Ireland": "ie",
  Finland: "fi", Iceland: "is", Georgia: "ge", Albania: "al", Bosnia: "ba",
  "Bosnia and Herzegovina": "ba", Bolivia: "bo",
};

function nationFlag(name: string): string | null {
  const local = resolveNationBadgeUrl(name);
  if (local) return local;
  const code = NATION_ISO2[name];
  return code ? `https://flagcdn.com/w40/${code}.png` : null;
}

function poissonPmf(k: number, lam: number): number {
  let fact = 1;
  for (let i = 2; i <= k; i++) fact *= i;
  return (Math.exp(-lam) * Math.pow(lam, k)) / fact;
}

export default function InternationalClient({
  data,
}: {
  data: InternationalAtlasData;
}) {
  const [search, setSearch] = useState("");
  const [teamA, setTeamA] = useState("Egypt");
  const [teamB, setTeamB] = useState("Saudi Arabia");
  const [neutralVenue, setNeutralVenue] = useState(true);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return data.rankings;
    return data.rankings.filter((r) => r.team.toLowerCase().includes(q));
  }, [data.rankings, search]);

  const rowA = useMemo(
    () => data.rankings.find((r) => r.team === teamA) ?? data.rankings[0],
    [data.rankings, teamA]
  );
  const rowB = useMemo(
    () => data.rankings.find((r) => r.team === teamB) ?? data.rankings[1],
    [data.rankings, teamB]
  );

  const sim = useMemo(() => {
    if (!rowA || !rowB) return null;
    const hfa = neutralVenue ? 0 : 85;
    const diff = rowA.elo + hfa - rowB.elo;
    const lamA = Math.max(0.25, Math.min(3.8, 1.28 * Math.exp(diff / 540)));
    const lamB = Math.max(0.25, Math.min(3.8, 1.28 * Math.exp(-diff / 540)));
    let pH = 0;
    let pD = 0;
    let pA = 0;
    const matrix: number[][] = [];
    for (let i = 0; i <= 4; i++) {
      const row: number[] = [];
      for (let j = 0; j <= 4; j++) {
        const p = poissonPmf(i, lamA) * poissonPmf(j, lamB);
        row.push(p);
        if (i > j) pH += p;
        else if (i === j) pD += p;
        else pA += p;
      }
      matrix.push(row);
    }
    const tot = pH + pD + pA || 1;
    return {
      lamA,
      lamB,
      pH: (pH / tot) * 100,
      pD: (pD / tot) * 100,
      pA: (pA / tot) * 100,
      matrix,
    };
  }, [rowA, rowB, neutralVenue]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-8 px-4 py-8 md:px-6">
      {/* Header Banner */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-border-subtle pb-6">
        <div>
          <div className="font-mono text-[10.5px] font-semibold uppercase tracking-[0.18em] text-text-muted">
            International Football Universe &middot; {data.date_min.slice(0, 4)}&ndash;{data.date_max.slice(0, 4)}
          </div>
          <h1 className="mt-1 font-display text-3xl font-bold tracking-tight text-text-primary">
            World Nations &amp; Major Tournaments Atlas
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-text-secondary">
            Separate national-team Elo pool calibrated across{" "}
            <strong className="text-text-primary">{data.n_matches.toLocaleString("en-US")}</strong> official
            internationals (World Cup, AFCON, UEFA Euro, Copa America, AFC Asian Cup &amp; qualifiers) with
            tournament K-weighting and neutral-venue controls.
          </p>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 font-mono">
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5">
            <div className="text-[10px] uppercase text-text-muted">Total Matches</div>
            <div className="num mt-0.5 text-lg font-bold text-text-primary">{data.n_matches.toLocaleString("en-US")}</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5">
            <div className="text-[10px] uppercase text-text-muted">World Cup</div>
            <div className="num mt-0.5 text-lg font-bold text-text-primary">{data.world_cup_matches.toLocaleString("en-US")}</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5">
            <div className="text-[10px] uppercase text-text-muted">AFCON</div>
            <div className="num mt-0.5 text-lg font-bold text-text-primary">{data.afcon_matches.toLocaleString("en-US")}</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5">
            <div className="text-[10px] uppercase text-text-muted">UEFA Euro</div>
            <div className="num mt-0.5 text-lg font-bold text-text-primary">{data.euro_matches.toLocaleString("en-US")}</div>
          </div>
        </div>
      </div>

      {/* MENA National Teams Spotlight + Interactive International Matchup Sandbox */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left 7 cols: Interactive Nations Matchup Simulator */}
        <div className="rounded-xl border border-border-subtle bg-surface p-5 lg:col-span-7">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-mono text-[10px] uppercase tracking-[0.16em] text-text-muted">
                Tournament &amp; Neutral-Venue Engine
              </div>
              <h2 className="font-display text-lg font-bold text-text-primary">
                National Team Matchup Simulator
              </h2>
            </div>
            <button
              type="button"
              onClick={() => setNeutralVenue((v) => !v)}
              className={`rounded-md border px-2.5 py-1 font-mono text-[10.5px] font-semibold transition-colors ${
                neutralVenue
                  ? "border-text-primary bg-text-primary text-text-inverse"
                  : "border-border-strong bg-canvas text-text-secondary"
              }`}
            >
              {neutralVenue ? "Neutral Venue (World Cup / AFCON)" : "Home Advantage (+85 Elo)"}
            </button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <label className="block font-mono text-[10px] uppercase text-text-muted">Nation A</label>
              <select
                value={teamA}
                onChange={(e) => setTeamA(e.target.value)}
                className="mt-1 w-full rounded border border-border-subtle bg-surface px-2 py-1.5 text-xs font-semibold text-text-primary"
              >
                {data.rankings.map((r) => (
                  <option key={r.team} value={r.team}>
                    #{r.rank} {r.team} ({r.elo.toFixed(0)} Elo)
                  </option>
                ))}
              </select>
            </div>
            <div className="rounded-lg border border-border-subtle bg-canvas p-3">
              <label className="block font-mono text-[10px] uppercase text-text-muted">Nation B</label>
              <select
                value={teamB}
                onChange={(e) => setTeamB(e.target.value)}
                className="mt-1 w-full rounded border border-border-subtle bg-surface px-2 py-1.5 text-xs font-semibold text-text-primary"
              >
                {data.rankings.map((r) => (
                  <option key={r.team} value={r.team}>
                    #{r.rank} {r.team} ({r.elo.toFixed(0)} Elo)
                  </option>
                ))}
              </select>
            </div>
          </div>

          {sim && rowA && rowB && (
            <div className="mt-4 space-y-4">
              <div className="grid grid-cols-3 gap-2 text-center font-mono">
                <div className="rounded-lg border border-border-subtle bg-canvas p-2.5">
                  <div className="inline-flex items-center gap-1.5 text-[10px] text-text-muted"><NationFlag name={rowA.team} size={14} /><span>{rowA.team} Win</span></div>
                  <div className="num text-lg font-bold text-text-primary">{sim.pH.toFixed(1)}%</div>
                  <div className="text-[10px] text-text-muted">xG {sim.lamA.toFixed(2)}</div>
                </div>
                <div className="rounded-lg border border-border-subtle bg-canvas p-2.5">
                  <div className="text-[10px] text-text-muted">Draw (90&apos;)</div>
                  <div className="num text-lg font-bold text-text-secondary">{sim.pD.toFixed(1)}%</div>
                  <div className="text-[10px] text-text-muted">&Delta;Elo {(rowA.elo - rowB.elo).toFixed(0)}</div>
                </div>
                <div className="rounded-lg border border-border-subtle bg-canvas p-2.5">
                  <div className="inline-flex items-center gap-1.5 text-[10px] text-text-muted"><NationFlag name={rowB.team} size={14} /><span>{rowB.team} Win</span></div>
                  <div className="num text-lg font-bold text-text-primary">{sim.pA.toFixed(1)}%</div>
                  <div className="text-[10px] text-text-muted">xG {sim.lamB.toFixed(2)}</div>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse font-mono text-[11px]">
                  <thead>
                    <tr>
                      <th className="py-1 text-left text-[10px] text-text-muted">A \ B</th>
                      {[0, 1, 2, 3, 4].map((g) => (
                        <th key={g} className="py-1 text-center text-[10px] text-text-muted">{g}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {sim.matrix.map((row, i) => (
                      <tr key={i}>
                        <td className="py-1 font-bold text-text-muted">{i}</td>
                        {row.map((p, j) => {
                          const pct = p * 100;
                          const strong = pct >= 10;
                          return (
                            <td key={j} className="p-0.5">
                              <div
                                className={`rounded py-1.5 text-center num ${
                                  strong
                                    ? "bg-text-primary font-bold text-text-inverse"
                                    : "bg-canvas text-text-secondary"
                                }`}
                              >
                                {pct.toFixed(1)}%
                              </div>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        {/* Right 5 cols: Egypt & Saudi Spotlight + Major Tournaments */}
        <div className="space-y-4 lg:col-span-5">
          <div className="grid gap-3 sm:grid-cols-2">
            {[data.egypt_rank, data.saudi_rank].filter((x): x is NationRankRow => x !== null).map((n) => {
              const fl = nationFlag(n.team);
              return (
                <div key={n.team} className="rounded-xl border border-border-subtle bg-surface p-4">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-2 font-display text-base font-bold text-text-primary">
                      {fl && <img src={fl} alt={n.team} width={22} height={15} className="h-[15px] w-[22px] rounded-[2px] object-cover" />}
                      {n.team}
                    </span>
                    <span className="rounded bg-text-primary px-2 py-0.5 font-mono text-xs font-bold text-text-inverse">
                      #{n.rank}
                    </span>
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs">
                    <div className="rounded bg-canvas p-2">
                      <div className="text-[10px] text-text-muted">World Elo</div>
                      <div className="num font-bold text-text-primary">{n.elo.toFixed(1)}</div>
                    </div>
                    <div className="rounded bg-canvas p-2">
                      <div className="text-[10px] text-text-muted">Peak Elo</div>
                      <div className="num font-bold text-text-primary">{n.peak_elo.toFixed(0)}</div>
                    </div>
                  </div>
                  <div className="mt-2 font-mono text-[10.5px] text-text-muted">
                    {n.matches} matches &middot; {n.wins}W-{n.draws}D-{n.losses}L
                  </div>
                </div>
              );
            })}
          </div>

          <div className="rounded-xl border border-border-subtle bg-surface p-4">
            <div className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-text-muted">
              Archive Coverage by Competition
            </div>
            <div className="space-y-1.5">
              {data.top_tournaments.slice(0, 8).map((t) => (
                <div key={t.name} className="flex items-center justify-between text-xs">
                  <span className="truncate text-text-primary">{t.name}</span>
                  <span className="num font-mono font-semibold text-text-secondary">
                    {t.matches.toLocaleString("en-US")}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Full Searchable World Nations Elo Table */}
      <div className="rounded-xl border border-border-subtle bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle p-4">
          <div>
            <h2 className="font-display text-lg font-bold text-text-primary">
              Global National Team Elo Power Rankings
            </h2>
            <p className="font-mono text-[11px] text-text-muted">
              Active nations ({data.rankings.length} shown) &middot; Updated through {data.date_max}
            </p>
          </div>
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter nation (Egypt, Spain, Brazil...)"
            className="w-64 rounded-md border border-border-strong bg-canvas px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted"
          />
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-border-subtle bg-canvas font-mono text-[10px] uppercase tracking-wider text-text-muted">
                <th className="px-4 py-2.5 text-left">Rank</th>
                <th className="px-4 py-2.5 text-left">Nation</th>
                <th className="px-4 py-2.5 text-right">World Elo</th>
                <th className="px-4 py-2.5 text-right">Peak Elo</th>
                <th className="px-4 py-2.5 text-right">Peak Date</th>
                <th className="px-4 py-2.5 text-right">Matches</th>
                <th className="px-4 py-2.5 text-right">W-D-L</th>
                <th className="px-4 py-2.5 text-right">Last Match</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {filtered.map((r) => {
                const fl = nationFlag(r.team);
                return (
                  <tr key={r.team} className="hover:bg-elevated/50">
                    <td className="num px-4 py-2.5 font-mono font-bold text-text-muted">#{r.rank}</td>
                    <td className="px-4 py-2.5 font-semibold text-text-primary">
                      <span className="inline-flex items-center gap-2">
                        {fl ? (
                          <img src={fl} alt={r.team} width={20} height={13} className="h-[13px] w-[20px] rounded-[2px] object-cover ring-1 ring-border-subtle" />
                        ) : (
                          <span className="inline-block h-[13px] w-[20px] rounded-[2px] bg-elevated" />
                        )}
                        <span>{r.team}</span>
                      </span>
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono font-bold text-text-primary">
                      {r.elo.toFixed(1)}
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono text-text-secondary">
                      {r.peak_elo.toFixed(1)}
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono text-text-muted">
                      {r.peak_date}
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono text-text-secondary">
                      {r.matches.toLocaleString("en-US")}
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono text-text-secondary">
                      {r.wins}-{r.draws}-{r.losses}
                    </td>
                    <td className="num px-4 py-2.5 text-right font-mono text-text-muted">
                      {r.last_seen}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
