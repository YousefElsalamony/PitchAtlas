"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";
import { useChartTheme } from "@/lib/chartTheme";
import {
  asNum,
  asRecord,
  downloadCsv,
  downloadJson,
  fmtDate,
  fmtInt,
  fmtNum,
  fmtPct,
} from "@/lib/format";
import type { LeagueInfo } from "@/lib/types";

export interface LiveLeagueRow {
  league_code: string;
  as_of_date: string;
  played_matches: number;
  n_remaining: number;
  title_favourite: string;
  title_favourite_prob: number;
  second_favourite?: string | null;
  second_favourite_prob?: number | null;
}

export interface AtStakeFixture {
  league_code: string;
  date: string | null;
  home_team: string;
  away_team: string;
  focus_team: string;
  objective: string;
  prob_if_win: number | null;
  prob_if_draw: number | null;
  prob_if_loss: number | null;
  leverage: number;
}

function normProb(v: number | null): number | null {
  if (v == null || !Number.isFinite(v)) return null;
  return v > 1.001 ? v / 100 : v;
}

export function fmtObjectiveLabel(raw: string): string {
  const key = raw.toLowerCase().trim();
  const dict: Record<string, string> = {
    title: "Title",
    champion: "Title",
    top_k: "Top-K",
    top_k_alt: "Top-K (Alt)",
    topk: "Top-K",
    top_half: "Top Half",
    top4: "Top 4",
    top_4: "Top 4",
    europe: "Europe",
    relegation: "Relegation",
    survival: "Survival",
    promotion: "Promotion",
  };
  if (dict[key]) return dict[key];
  return raw.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

const SELECT_CLASS =
  "rounded-md border border-border-strong bg-surface px-2.5 py-1 text-xs text-text-primary focus:border-accent-emerald";
const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function LiveSimulationDesk({
  leagues,
  leagueInfo,
  atStake,
}: {
  leagues: LiveLeagueRow[];
  leagueInfo: LeagueInfo[];
  atStake: AtStakeFixture[];
}) {
  const [leagueFilter, setLeagueFilter] = useState("ALL");
  const [objectiveFilter, setObjectiveFilter] = useState("ALL");
  const chartTheme = useChartTheme();

  const infoByCode = useMemo(() => {
    const m = new Map<string, LeagueInfo>();
    for (const lg of leagueInfo) m.set(lg.league_code, lg);
    return m;
  }, [leagueInfo]);

  const sortedLeagues = useMemo(
    () => [...leagues].sort((a, b) => a.title_favourite_prob - b.title_favourite_prob),
    [leagues]
  );

  const objectives = useMemo(() => {
    const set = new Set<string>();
    for (const m of atStake) set.add(m.objective);
    return ["ALL", ...Array.from(set).sort()];
  }, [atStake]);

  const filteredStake = useMemo(() => {
    return atStake
      .filter((m) => {
        if (leagueFilter !== "ALL" && m.league_code !== leagueFilter) return false;
        if (objectiveFilter !== "ALL" && m.objective !== objectiveFilter) return false;
        return true;
      })
      .sort((a, b) => b.leverage - a.leverage)
      .slice(0, 40);
  }, [atStake, leagueFilter, objectiveFilter]);

  const raceOption = useMemo<echarts.EChartsCoreOption>(() => {
    const fav = sortedLeagues.map((l) => Number((l.title_favourite_prob * 100).toFixed(1)));
    const sec = sortedLeagues.map((l) =>
      Number(((l.second_favourite_prob ?? 0) * 100).toFixed(1))
    );
    const rest = sortedLeagues.map((_, i) =>
      Number(Math.max(0, 100 - fav[i] - sec[i]).toFixed(1))
    );

    return {
      grid: { top: 28, right: 24, bottom: 34, left: 132 },
      legend: {
        top: 0,
        right: 8,
        textStyle: chartTheme.legendText,
      },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null || !sortedLeagues[idx]) return "";
          const row = sortedLeagues[idx];
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${row.league_code} · ${infoByCode.get(row.league_code)?.name ?? row.league_code}</div>
            <div>Favourite: <strong>${row.title_favourite}</strong> (${fmtPct(row.title_favourite_prob)})</div>
            ${row.second_favourite ? `<div>Chaser: <strong>${row.second_favourite}</strong> (${fmtPct(row.second_favourite_prob)})</div>` : ""}
            <div>Remaining fixtures: ${fmtInt(row.n_remaining)}</div>
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        max: 100,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}%" },
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: sortedLeagues.map(
          (l) => `${l.league_code} · ${infoByCode.get(l.league_code)?.country ?? l.league_code}`
        ),
        axisLabel: chartTheme.axisLabel,
      },
      series: [
        {
          name: "Favourite",
          type: "bar",
          stack: "race",
          barWidth: 16,
          itemStyle: { color: chartTheme.colors.emerald },
          data: fav,
        },
        {
          name: "Runner-Up",
          type: "bar",
          stack: "race",
          barWidth: 16,
          itemStyle: { color: chartTheme.colors.amber },
          data: sec,
        },
        {
          name: "Field",
          type: "bar",
          stack: "race",
          barWidth: 16,
          itemStyle: { color: chartTheme.border },
          data: rest,
        },
      ],
    };
  }, [sortedLeagues, infoByCode, chartTheme]);

  return (
    <div className="space-y-8">
      <div className="grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
        <section className="studio-card overflow-hidden">
          <div className="flex items-center justify-between border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-text-primary">
                Active 2026/27 League Twins ({sortedLeagues.length})
              </h2>
              <p className="text-xs text-text-muted">
                Sorted from tightest title race to largest lead. Select any league for full standings and fixture leverage.
              </p>
            </div>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[820px]">
              <thead>
                <tr>
                  <th className="sticky-col text-left">League</th>
                  <th className="text-left">Favourite</th>
                  <th className="text-right">Title %</th>
                  <th className="text-left">Chaser</th>
                  <th className="text-right">Played / Left</th>
                  <th className="text-right">As Of</th>
                  <th className="text-right">Twin</th>
                </tr>
              </thead>
              <tbody>
                {sortedLeagues.map((row) => {
                  const info = infoByCode.get(row.league_code);
                  return (
                    <tr key={row.league_code}>
                      <td className="sticky-col">
                        <div className="font-mono text-xs font-bold text-text-primary">
                          {row.league_code}
                        </div>
                        <div className="text-[11px] text-text-muted">
                          {info?.name ?? row.league_code}
                        </div>
                      </td>
                      <td className="font-semibold text-text-primary">{row.title_favourite}</td>
                      <td className="num text-right font-bold text-accent-emerald">
                        {fmtPct(row.title_favourite_prob)}
                      </td>
                      <td className="text-xs text-text-secondary">
                        {row.second_favourite ?? "-"}
                        {row.second_favourite_prob != null && (
                          <span className="num ml-1.5 text-text-muted">
                            ({fmtPct(row.second_favourite_prob)})
                          </span>
                        )}
                      </td>
                      <td className="num text-right text-xs text-text-secondary">
                        {fmtInt(row.played_matches)} / {fmtInt(row.n_remaining)}
                      </td>
                      <td className="num text-right text-xs text-text-muted">
                        {fmtDate(row.as_of_date)}
                      </td>
                      <td className="text-right">
                        <Link
                          href={`/simulation/live/${row.league_code}`}
                          className="inline-block rounded-md bg-accent-emerald px-2.5 py-1 font-mono text-[10px] font-semibold text-on-accent-emerald transition-opacity hover:opacity-90"
                        >
                          Inspect &rarr;
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <ChartCard
          title="Title Probability Concentration"
          subtitle="Share of 10,000 Monte Carlo seasons won by favourite, runner-up, and remaining clubs."
          option={raceOption}
          height={340}
          exportName="pitchatlas-live-title-races"
        />
      </div>

      {atStake.length > 0 && (
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-text-primary">
                Highest-Leverage Upcoming Fixtures (At-Stake)
              </h2>
              <p className="text-xs text-text-muted">
                Probability swing (Win minus Loss) in percentage points for a club&apos;s season objective.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={leagueFilter}
                onChange={(e) => setLeagueFilter(e.target.value)}
                aria-label="Filter league"
                className={SELECT_CLASS}
              >
                <option value="ALL">All Live Leagues</option>
                {sortedLeagues.map((l) => (
                  <option key={l.league_code} value={l.league_code}>
                    {l.league_code} — {infoByCode.get(l.league_code)?.name ?? l.league_code}
                  </option>
                ))}
              </select>

              <select
                value={objectiveFilter}
                onChange={(e) => setObjectiveFilter(e.target.value)}
                aria-label="Filter objective"
                className={SELECT_CLASS}
              >
                {objectives.map((o) => (
                  <option key={o} value={o}>
                    {o === "ALL" ? "All Objectives" : fmtObjectiveLabel(o)}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() =>
                  downloadCsv(
                    "pitchatlas-live-at-stake",
                    filteredStake.map((r) => ({ ...r }))
                  )
                }
                title="Download filtered at-stake fixtures as CSV"
                className={EXPORT_BTN}
              >
                CSV
              </button>
              <button
                type="button"
                onClick={() => downloadJson("pitchatlas-live-at-stake", filteredStake)}
                title="Download filtered at-stake fixtures as JSON"
                className={EXPORT_BTN}
              >
                JSON
              </button>
            </div>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[960px]">
              <thead>
                <tr>
                  <th className="sticky-col text-left">League</th>
                  <th className="text-left">Fixture</th>
                  <th className="text-left">Focus Club</th>
                  <th className="text-left">Objective</th>
                  <th className="text-right">If Win</th>
                  <th className="text-right">If Draw</th>
                  <th className="text-right">If Loss</th>
                  <th className="min-w-[150px] text-right">Swing (pp)</th>
                </tr>
              </thead>
              <tbody>
                {filteredStake.map((m, idx) => {
                  const pW = normProb(m.prob_if_win);
                  const pD = normProb(m.prob_if_draw);
                  const pL = normProb(m.prob_if_loss);
                  const lev = normProb(m.leverage) ?? 0;
                  const swingPp = lev * 100;
                  return (
                    <tr key={`${m.league_code}-${m.home_team}-${m.away_team}-${m.objective}-${idx}`}>
                      <td className="sticky-col whitespace-nowrap">
                        <Link
                          href={`/simulation/live/${m.league_code}`}
                          className="font-mono text-xs font-bold text-accent-emerald hover:underline"
                        >
                          <LeagueBadge code={m.league_code} compact />
                        </Link>
                        {m.date && (
                          <div className="num text-[10px] text-text-muted">{fmtDate(m.date)}</div>
                        )}
                      </td>
                      <td className="text-xs text-text-primary">
                        <span className="inline-flex flex-wrap items-center gap-1.5"><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.home_team} size={16} /><span>{m.home_team}</span></span><span className="font-mono text-[10px] uppercase text-text-muted">vs</span><span className="inline-flex items-center gap-1.5 font-medium"><ClubCrest name={m.away_team} size={16} /><span>{m.away_team}</span></span></span>
                      </td>
                      <td className="font-semibold text-text-primary"><span className="inline-flex items-center gap-1.5"><ClubCrest name={m.focus_team} size={16} /><span>{m.focus_team}</span></span></td>
                      <td>
                        <span className="inline-block rounded border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-secondary">
                          {fmtObjectiveLabel(m.objective)}
                        </span>
                      </td>
                      <td className="num text-right text-accent-emerald">
                        {pW != null ? fmtPct(pW) : "-"}
                      </td>
                      <td className="num text-right text-text-secondary">
                        {pD != null ? fmtPct(pD) : "-"}
                      </td>
                      <td className="num text-right text-accent-rose">
                        {pL != null ? fmtPct(pL) : "-"}
                      </td>
                      <td>
                        <div className="flex items-center justify-end gap-2">
                          <div className="h-1.5 w-20 overflow-hidden rounded-full bg-subtle">
                            <div
                              className="h-full bg-accent-emerald"
                              style={{ width: `${Math.min(100, swingPp)}%` }}
                            />
                          </div>
                          <span className="num w-14 text-right font-bold text-text-primary">
                            +{fmtNum(swingPp, 1)}pp
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
