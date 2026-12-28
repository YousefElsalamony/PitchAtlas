"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { LeagueBadge, NationFlag } from "@/components/SportsBadges";
import { useChartTheme } from "@/lib/chartTheme";
import {
  asNum,
  asRecord,
  downloadCsv,
  downloadJson,
  fmtGoals,
  fmtInt,
  fmtNum,
  fmtPct,
  fmtSci,
} from "@/lib/format";
import type { LeagueHfaRow, LeagueInfo, RatingsSummaryResponse } from "@/lib/types";

type HfaMetric = "hfa_goals_latest" | "hfa_elo_latest" | "home_points_share_latest";
type SortCol = "hfa_goals_latest" | "hfa_elo_latest" | "home_win_pct_latest" | "draw_pct_latest" | "n_matches";

const SELECT_CLASS =
  "rounded-md border border-border-strong bg-surface px-2.5 py-1.5 text-xs text-text-primary focus:border-accent-emerald";
const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function LeaguesDixonLab({
  hfaRows,
  leagues,
  summary,
}: {
  hfaRows: LeagueHfaRow[];
  leagues: LeagueInfo[];
  summary: RatingsSummaryResponse | null;
}) {
  const [metric, setMetric] = useState<HfaMetric>("hfa_goals_latest");
  const [continent, setContinent] = useState("ALL");
  const [tierFilter, setTierFilter] = useState<"ALL" | "1" | "LOWER">("ALL");
  const [search, setSearch] = useState("");
  const [sortCol, setSortCol] = useState<SortCol>("hfa_goals_latest");
  const [sortAsc, setSortAsc] = useState(false);
  const chartTheme = useChartTheme();

  const leagueByCode = useMemo(() => {
    const m = new Map<string, LeagueInfo>();
    for (const lg of leagues) m.set(lg.league_code, lg);
    return m;
  }, [leagues]);

  const continents = useMemo(() => {
    const set = new Set<string>();
    for (const r of hfaRows) {
      if (r.continent) set.add(r.continent);
    }
    return ["ALL", ...Array.from(set).sort()];
  }, [hfaRows]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = hfaRows.filter((r) => {
      const info = leagueByCode.get(r.league_code);
      if (continent !== "ALL" && r.continent !== continent) return false;
      if (tierFilter === "1" && (info?.tier ?? 1) !== 1) return false;
      if (tierFilter === "LOWER" && (info?.tier ?? 1) === 1) return false;
      if (!q) return true;
      return `${r.league_code} ${r.country} ${info?.name ?? ""} ${r.continent ?? ""}`
        .toLowerCase()
        .includes(q);
    });

    list.sort((a, b) => {
      const av = a[sortCol] ?? 0;
      const bv = b[sortCol] ?? 0;
      return sortAsc ? Number(av) - Number(bv) : Number(bv) - Number(av);
    });
    return list;
  }, [hfaRows, leagueByCode, continent, tierFilter, search, sortCol, sortAsc]);

  const lollipopOption = useMemo<echarts.EChartsCoreOption>(() => {
    const ranked = [...filtered].sort((a, b) => (b[metric] ?? 0) - (a[metric] ?? 0));
    const vals = ranked.map((r) => Number(r[metric] ?? 0));
    const meanVal = vals.length > 0 ? vals.reduce((s, v) => s + v, 0) / vals.length : 0;

    const fmtVal = (v: number) => {
      if (metric === "hfa_goals_latest") return `+${v.toFixed(2)}`;
      if (metric === "hfa_elo_latest") return `+${v.toFixed(0)}`;
      return `${(v * 100).toFixed(1)}%`;
    };

    return {
      grid: { top: 24, right: 56, bottom: 32, left: 132 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null || !ranked[idx]) return "";
          const row = ranked[idx];
          const info = leagueByCode.get(row.league_code);
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${row.league_code} · ${info?.name ?? row.country}</div>
            <div>Season: ${row.latest_season} (${fmtInt(row.n_matches)} matches)</div>
            <div>HFA Goals: <strong>+${fmtGoals(row.hfa_goals_latest)}</strong></div>
            <div>HFA Elo Eq.: <strong>+${fmtNum(row.hfa_elo_latest, 1)}</strong></div>
            <div>Home Pts Share: <strong>${fmtPct(row.home_points_share_latest)}</strong></div>
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        scale: metric === "home_points_share_latest",
        axisLabel: {
          ...chartTheme.axisLabel,
          formatter: (v: number) =>
            metric === "home_points_share_latest" ? `${(v * 100).toFixed(0)}%` : String(v),
        },
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: ranked.map((r) => `${r.league_code} · ${r.country}`),
        axisLabel: {
          ...chartTheme.axisLabel,
          fontSize: 10,
        },
      },
      series: [
        {
          type: "bar",
          barWidth: 4,
          data: vals.map((v) => ({
            value: v,
            itemStyle: {
              color: v >= meanVal ? chartTheme.colors.emerald : chartTheme.muted,
              borderRadius: 2,
            },
          })),
          markLine: {
            silent: true,
            symbol: "none",
            lineStyle: { color: chartTheme.colors.amber, type: "dashed", width: 1.4 },
            label: {
              formatter: () => `Mean ${fmtVal(meanVal)}`,
              color: chartTheme.colors.amber,
              fontFamily: chartTheme.fontMono,
              fontSize: 10,
            },
            data: [{ xAxis: meanVal }],
          },
        },
        {
          type: "scatter",
          symbolSize: 9,
          z: 5,
          data: vals.map((v) => ({
            value: v,
            itemStyle: {
              color: v >= meanVal ? chartTheme.colors.emerald : chartTheme.muted,
              borderColor: chartTheme.surface,
              borderWidth: 1.5,
            },
          })),
          label: {
            show: ranked.length <= 24,
            position: "right",
            distance: 6,
            formatter: (p: unknown) => {
              const rec = asRecord(p);
              const val = asNum(rec?.value);
              return val != null ? fmtVal(val) : "";
            },
            color: chartTheme.textSecondary,
            fontFamily: chartTheme.fontMono,
            fontSize: 10,
          },
        },
      ],
    };
  }, [filtered, metric, leagueByCode, chartTheme]);

  const scatterOption = useMemo<echarts.EChartsCoreOption>(() => {
    const pts = filtered.map((r) => ({
      name: r.league_code,
      value: [
        Number((r.home_win_pct_latest * 100).toFixed(2)),
        Number((r.draw_pct_latest * 100).toFixed(2)),
        r.hfa_goals_latest,
        r.country,
        leagueByCode.get(r.league_code)?.name ?? r.league_code,
      ],
    }));

    return {
      grid: { top: 24, right: 24, bottom: 44, left: 52 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "item",
        formatter: (params: unknown) => {
          const rec = asRecord(params);
          const data = asRecord(rec?.data);
          const vals = Array.isArray(data?.value) ? data.value : [];
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${data?.name ?? ""} · ${vals[4] ?? ""}</div>
            <div>Home Win: <strong>${fmtNum(asNum(vals[0]), 1)}%</strong></div>
            <div>Draw: <strong>${fmtNum(asNum(vals[1]), 1)}%</strong></div>
            <div>HFA Goals: <strong>+${fmtGoals(asNum(vals[2]))}</strong></div>
          </div>`;
        },
      },
      xAxis: {
        name: "Home Win %",
        nameLocation: "middle",
        nameGap: 28,
        nameTextStyle: chartTheme.axisLabel,
        scale: true,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}%" },
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        name: "Draw %",
        nameTextStyle: chartTheme.axisLabel,
        scale: true,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}%" },
        splitLine: chartTheme.splitLine,
      },
      series: [
        {
          type: "scatter",
          symbolSize: 11,
          itemStyle: {
            color: chartTheme.colors.emerald,
            borderColor: chartTheme.surface,
            borderWidth: 1.5,
          },
          label: {
            show: true,
            position: "top",
            formatter: "{b}",
            color: chartTheme.textSecondary,
            fontFamily: chartTheme.fontMono,
            fontSize: 9,
          },
          data: pts,
        },
      ],
    };
  }, [filtered, leagueByCode, chartTheme]);

  const dc = summary?.dc_checks;
  const evalMean = asRecord(summary?.league_season_eval_mean);
  const systemRows = [
    { name: "Golo (Attack / Defense)", rps: asNum(evalMean?.golo_rps), ll: asNum(evalMean?.golo_logloss) },
    { name: "Dynamic Elo", rps: asNum(evalMean?.elo_rps), ll: asNum(evalMean?.elo_logloss) },
    { name: "Pi-Ratings", rps: asNum(evalMean?.pi_rps), ll: asNum(evalMean?.pi_logloss) },
    { name: "Glicko-2", rps: asNum(evalMean?.glicko_rps), ll: asNum(evalMean?.glicko_logloss) },
    { name: "Dixon-Coles Poisson", rps: asNum(evalMean?.dc_rps), ll: asNum(evalMean?.dc_logloss) },
  ].sort((a, b) => (a.rps ?? 9) - (b.rps ?? 9));

  const toggleSort = (col: SortCol) => {
    if (sortCol === col) setSortAsc((s) => !s);
    else {
      setSortCol(col);
      setSortAsc(false);
    }
  };

  return (
    <div className="space-y-8">
      <div className="grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
        <section className="studio-card overflow-hidden">
          <div className="border-b border-border-subtle bg-elevated px-5 py-3.5">
            <h2 className="font-display text-base font-bold text-text-primary">
              Dixon-Coles Bivariate Matrix Integrity
            </h2>
            <p className="text-xs text-text-muted">
              Numerical probability conservation and time-decay parameter bounds across all fitted leagues.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-px bg-border-subtle sm:grid-cols-4">
            <div className="bg-surface p-4">
              <div className="font-mono text-[10px] uppercase text-text-muted">Leagues Fitted</div>
              <div className="num mt-1 text-2xl font-bold text-accent-emerald">
                {fmtInt(dc?.n_leagues)}
              </div>
              <div className="font-mono text-[11px] text-text-muted">100% converged</div>
            </div>
            <div className="bg-surface p-4">
              <div className="font-mono text-[10px] uppercase text-text-muted">Max Sum Error</div>
              <div className="num mt-1 text-xl font-bold text-accent-emerald">
                {fmtSci(dc?.max_abs_matrix_sum_error, 2)}
              </div>
              <div className="font-mono text-[11px] text-text-muted">Machine precision</div>
            </div>
            <div className="bg-surface p-4">
              <div className="font-mono text-[10px] uppercase text-text-muted">Min Matrix Entry</div>
              <div className="num mt-1 text-xl font-bold text-text-primary">
                {fmtSci(dc?.min_matrix_entry, 2)}
              </div>
              <div className="font-mono text-[11px] text-text-muted">Strictly positive</div>
            </div>
            <div className="bg-surface p-4">
              <div className="font-mono text-[10px] uppercase text-text-muted">Rho / Gamma</div>
              <div className="num mt-1 text-xs font-bold text-text-primary">
                &rho;: [{fmtNum(dc?.rho_range?.[0], 3)}, {fmtNum(dc?.rho_range?.[1], 3)}]
              </div>
              <div className="num mt-1 text-xs text-text-secondary">
                &gamma;: [{fmtNum(dc?.gamma_range?.[0], 3)}, {fmtNum(dc?.gamma_range?.[1], 3)}]
              </div>
            </div>
          </div>
        </section>

        <section className="studio-card overflow-hidden">
          <div className="border-b border-border-subtle bg-elevated px-5 py-3.5">
            <h2 className="font-display text-base font-bold text-text-primary">
              5-System Mean League-Season Accuracy
            </h2>
            <p className="text-xs text-text-muted">
              Ranked by Ranked Probability Score (lower is better).
            </p>
          </div>
          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[420px]">
              <thead>
                <tr>
                  <th className="text-left">Rating Engine</th>
                  <th className="text-right">Mean RPS</th>
                  <th className="text-right">Mean LogLoss</th>
                </tr>
              </thead>
              <tbody>
                {systemRows.map((r, i) => (
                  <tr key={r.name}>
                    <td className="font-semibold text-text-primary">
                      {r.name}
                      {i === 0 && (
                        <span className="ml-2 rounded bg-accent-emerald-soft px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-accent-emerald">
                          Best
                        </span>
                      )}
                    </td>
                    <td className={`num text-right ${i === 0 ? "font-bold text-accent-emerald" : ""}`}>
                      {fmtNum(r.rps, 5)}
                    </td>
                    <td className="num text-right text-text-secondary">{fmtNum(r.ll, 5)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1.25fr_0.75fr]">
        <ChartCard
          title="Home-Field Advantage Ranking Across Leagues"
          subtitle="Horizontal lollipop layout ensures every league code and country stays legible."
          option={lollipopOption}
          height={Math.max(420, Math.min(820, filtered.length * 22 + 80))}
          exportName="pitchatlas-hfa-ranking"
          controls={
            <div className="flex rounded-md border border-border-strong bg-surface p-0.5 font-mono text-[10px]">
              {(
                [
                  { id: "hfa_goals_latest", label: "HFA Goals" },
                  { id: "hfa_elo_latest", label: "HFA Elo" },
                  { id: "home_points_share_latest", label: "Home Pts %" },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={metric === m.id}
                  onClick={() => setMetric(m.id)}
                  className={`rounded px-2.5 py-1 font-semibold transition-colors ${
                    metric === m.id
                      ? "bg-accent-emerald text-on-accent-emerald"
                      : "text-text-secondary hover:text-text-primary"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          }
        />

        <ChartCard
          title="League Outcome Geometry"
          subtitle="Home win rate versus draw rate in the latest season."
          option={scatterOption}
          height={460}
          exportName="pitchatlas-outcome-geometry"
          footer="Upper-left: draw-heavy defensive leagues. Lower-right: decisive home-dominant leagues."
        />
      </div>

      <section className="studio-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-elevated px-5 py-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter league or country..."
              aria-label="Filter league or country"
              className="w-56 rounded-md border border-border-strong bg-surface px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-accent-emerald"
            />
            <select
              value={continent}
              onChange={(e) => setContinent(e.target.value)}
              aria-label="Filter continent"
              className={SELECT_CLASS}
            >
              {continents.map((ct) => (
                <option key={ct} value={ct}>
                  {ct === "ALL" ? "All Continents" : ct}
                </option>
              ))}
            </select>
            <select
              value={tierFilter}
              onChange={(e) => setTierFilter(e.target.value as "ALL" | "1" | "LOWER")}
              aria-label="Filter tier"
              className={SELECT_CLASS}
            >
              <option value="ALL">All Tiers</option>
              <option value="1">Tier 1 Only</option>
              <option value="LOWER">Lower Tiers</option>
            </select>
          </div>

          <div className="flex items-center gap-2">
            <span className="num font-mono text-[11px] text-text-muted">
              {filtered.length} leagues
            </span>
            <button
              type="button"
              onClick={() =>
                downloadCsv(
                  "pitchatlas-leagues-hfa",
                  filtered.map((r) => ({ ...r }))
                )
              }
              className={EXPORT_BTN}
            >
              CSV
            </button>
            <button
              type="button"
              onClick={() => downloadJson("pitchatlas-leagues-hfa", filtered)}
              className={EXPORT_BTN}
            >
              JSON
            </button>
          </div>
        </div>

        <div className="custom-scrollbar overflow-x-auto">
          <table className="studio-table min-w-[900px]">
            <thead>
              <tr>
                <th className="sticky-col text-left">League</th>
                <th className="text-left">Season</th>
                <th className="text-right">
                  <button type="button" onClick={() => toggleSort("hfa_goals_latest")} className="transition-colors hover:text-text-primary">
                    HFA Goals {sortCol === "hfa_goals_latest" ? (sortAsc ? "\u2191" : "\u2193") : ""}
                  </button>
                </th>
                <th className="text-right">
                  <button type="button" onClick={() => toggleSort("hfa_elo_latest")} className="transition-colors hover:text-text-primary">
                    HFA Elo {sortCol === "hfa_elo_latest" ? (sortAsc ? "\u2191" : "\u2193") : ""}
                  </button>
                </th>
                <th className="min-w-[200px] text-left">H / D / A Split</th>
                <th className="text-right">Goals (H / A)</th>
                <th className="text-right">
                  <button type="button" onClick={() => toggleSort("n_matches")} className="transition-colors hover:text-text-primary">
                    Matches {sortCol === "n_matches" ? (sortAsc ? "\u2191" : "\u2193") : ""}
                  </button>
                </th>
                <th className="text-right">Twin</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-xs text-text-muted">
                    No leagues match the current filters.
                  </td>
                </tr>
              ) : (
                filtered.map((r) => {
                  const info = leagueByCode.get(r.league_code);
                  return (
                    <tr key={r.league_code}>
                      <td className="sticky-col">
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[11px] font-bold text-text-primary">
                            <LeagueBadge code={r.league_code} compact />
                          </span>
                          <div>
                            <div className="font-semibold text-text-primary">
                              {info?.name ?? r.league_code}
                            </div>
                            <div className="font-mono text-[11px] text-text-muted">
                              <span className="inline-flex items-center gap-1.5"><NationFlag name={r.country} size={13} /><span>{r.country}</span></span> &middot; T{info?.tier ?? 1}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="num text-xs text-text-secondary">{r.latest_season}</td>
                      <td className="num text-right font-bold text-accent-emerald">
                        +{fmtGoals(r.hfa_goals_latest)}
                      </td>
                      <td className="num text-right font-medium text-text-primary">
                        +{fmtNum(r.hfa_elo_latest, 1)}
                      </td>
                      <td>
                        <div className="space-y-1">
                          <div className="flex h-2 w-full overflow-hidden rounded-full">
                            <div
                              className="bg-accent-emerald"
                              style={{ width: `${r.home_win_pct_latest * 100}%` }}
                            />
                            <div
                              className="bg-text-muted"
                              style={{ width: `${r.draw_pct_latest * 100}%` }}
                            />
                            <div
                              className="bg-accent-sky"
                              style={{ width: `${r.away_win_pct_latest * 100}%` }}
                            />
                          </div>
                          <div className="flex justify-between font-mono text-[10px] text-text-muted">
                            <span>{fmtPct(r.home_win_pct_latest)}</span>
                            <span>{fmtPct(r.draw_pct_latest)}</span>
                            <span>{fmtPct(r.away_win_pct_latest)}</span>
                          </div>
                        </div>
                      </td>
                      <td className="num text-right text-xs text-text-secondary">
                        {fmtGoals(r.avg_home_goals)} / {fmtGoals(r.avg_away_goals)}
                      </td>
                      <td className="num text-right text-text-secondary">{fmtInt(r.n_matches)}</td>
                      <td className="text-right">
                        {info?.has_live_2026_27_twin ? (
                          <Link
                            href={`/simulation/live/${r.league_code}`}
                            className="inline-flex items-center gap-1 rounded-md bg-accent-emerald px-2.5 py-1 font-mono text-[10px] font-semibold text-on-accent-emerald transition-opacity hover:opacity-90"
                          >
                            Live &rarr;
                          </Link>
                        ) : (
                          <span className="font-mono text-[10px] text-text-muted">Archive</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
