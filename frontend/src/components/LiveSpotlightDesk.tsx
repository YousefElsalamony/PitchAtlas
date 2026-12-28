"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { ClubCrest, LeagueBadge } from "@/components/SportsBadges";
import { fmtObjectiveLabel } from "@/components/LiveSimulationDesk";
import { useChartTheme } from "@/lib/chartTheme";
import { apiUrl } from "@/lib/config";
import { getLeagueInfo } from "@/lib/leagueMeta";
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

export interface SummaryLeagueRow {
  league_code: string;
  as_of_date: string | null;
  played_matches: number;
  n_remaining: number;
  teams: number;
  title_favourite: string;
  title_favourite_prob: number;
  second_favourite: string | null;
  second_favourite_prob: number | null;
  n_sims: number;
}

export interface SpotlightFixtureRow {
  league_code: string;
  season_label?: string | null;
  as_of_date?: string | null;
  match_id?: string | null;
  home_team: string;
  away_team: string;
  side?: string | null;
  team: string;
  opponent?: string | null;
  objective: string;
  p_objective_unconditional?: number | null;
  p_obj_if_win: number | null;
  p_obj_if_draw: number | null;
  p_obj_if_loss: number | null;
  leverage: number;
  leverage_draw_abs?: number | null;
  n_sims?: number | null;
}

export interface SpotlightPayload {
  total_rows: number;
  n_leagues: number;
  n_sims: number;
  latest_as_of_date: string | null;
  title: SpotlightFixtureRow[];
  relegation: SpotlightFixtureRow[];
  top_k: SpotlightFixtureRow[];
  overall: SpotlightFixtureRow[];
}

function normProb(v: number | null | undefined): number | null {
  if (v == null || !Number.isFinite(v)) return null;
  return v > 1.001 ? v / 100 : Math.max(0, Math.min(1, v));
}

function SwingTrack({
  pLoss,
  pDraw,
  pWin,
  pBase,
  accent,
}: {
  pLoss: number | null;
  pDraw: number | null;
  pWin: number | null;
  pBase?: number | null;
  accent: "emerald" | "rose" | "sky";
}) {
  const w = normProb(pWin);
  const d = normProb(pDraw);
  const l = normProb(pLoss);
  const b = normProb(pBase);
  if (w == null && l == null) {
    return <div className="h-2 w-full rounded-full bg-subtle" />;
  }
  const pts = [w, d, l].filter((x): x is number => x != null);
  const lo = Math.min(...pts) * 100;
  const hi = Math.max(...pts) * 100;
  const trackColor =
    accent === "rose"
      ? "bg-rose-500/40"
      : accent === "sky"
        ? "bg-sky-500/40"
        : "bg-emerald-500/45";
  const winDot =
    accent === "rose"
      ? "bg-rose-500"
      : accent === "sky"
        ? "bg-sky-500"
        : "bg-emerald-500";

  return (
    <div className="relative h-4 w-full">
      <div className="absolute inset-x-0 top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-subtle" />
      <div
        className={`absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full ${trackColor}`}
        style={{ left: `${lo}%`, width: `${Math.max(1.5, hi - lo)}%` }}
      />
      {b != null && (
        <span
          className="absolute top-1/2 h-3.5 w-[2px] -translate-x-1/2 -translate-y-1/2 bg-text-primary/70"
          style={{ left: `${b * 100}%` }}
          title={`Unconditional baseline: ${fmtPct(b)}`}
        />
      )}
      {l != null && (
        <span
          className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-surface bg-rose-500"
          style={{ left: `${l * 100}%` }}
          title={`If Loss: ${fmtPct(l)}`}
        />
      )}
      {d != null && (
        <span
          className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-surface bg-slate-400"
          style={{ left: `${d * 100}%` }}
          title={`If Draw: ${fmtPct(d)}`}
        />
      )}
      {w != null && (
        <span
          className={`absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-surface ${winDot}`}
          style={{ left: `${w * 100}%` }}
          title={`If Win: ${fmtPct(w)}`}
        />
      )}
    </div>
  );
}

function normalizeFixtureRow(raw: unknown): SpotlightFixtureRow | null {
  const r = asRecord(raw);
  if (!r || typeof r.league_code !== "string") return null;
  const home = typeof r.home_team === "string" ? r.home_team : "";
  const away = typeof r.away_team === "string" ? r.away_team : "";
  const team =
    typeof r.team === "string"
      ? r.team
      : typeof r.focus_team === "string"
        ? r.focus_team
        : home;
  if (!home || !away || !team) return null;
  return {
    league_code: r.league_code.toUpperCase(),
    season_label: typeof r.season_label === "string" ? r.season_label : null,
    as_of_date:
      typeof r.as_of_date === "string"
        ? r.as_of_date
        : typeof r.date === "string"
          ? r.date
          : null,
    match_id: typeof r.match_id === "string" ? r.match_id : null,
    home_team: home,
    away_team: away,
    side: typeof r.side === "string" ? r.side : null,
    team,
    opponent: typeof r.opponent === "string" ? r.opponent : null,
    objective: typeof r.objective === "string" ? r.objective : "title",
    p_objective_unconditional: asNum(r.p_objective_unconditional),
    p_obj_if_win: asNum(r.p_obj_if_win ?? r.prob_if_win),
    p_obj_if_draw: asNum(r.p_obj_if_draw ?? r.prob_if_draw),
    p_obj_if_loss: asNum(r.p_obj_if_loss ?? r.prob_if_loss),
    leverage: asNum(r.leverage) ?? 0,
    leverage_draw_abs: asNum(r.leverage_draw_abs),
    n_sims: asNum(r.n_sims),
  };
}

function deriveSpotlightFromRows(rows: SpotlightFixtureRow[]): SpotlightPayload {
  const sorted = [...rows].sort((a, b) => b.leverage - a.leverage);
  const pickUnique = (sub: SpotlightFixtureRow[]) => {
    const seen = new Set<string>();
    const out: SpotlightFixtureRow[] = [];
    for (const r of sub) {
      const key = r.match_id ?? `${r.league_code}:${r.home_team}:${r.away_team}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(r);
      if (out.length >= 3) break;
    }
    return out;
  };
  const leagues = new Set(rows.map((r) => r.league_code));
  const dates = rows.map((r) => r.as_of_date).filter((d): d is string => Boolean(d)).sort();
  return {
    total_rows: rows.length,
    n_leagues: leagues.size,
    n_sims: Math.max(0, ...rows.map((r) => r.n_sims ?? 0)),
    latest_as_of_date: dates.length ? dates[dates.length - 1] : null,
    title: pickUnique(sorted.filter((r) => r.objective.toLowerCase() === "title")),
    relegation: pickUnique(sorted.filter((r) => r.objective.toLowerCase() === "relegation")),
    top_k: pickUnique(
      sorted.filter((r) => ["top_k", "top_k_alt"].includes(r.objective.toLowerCase()))
    ),
    overall: pickUnique(sorted),
  };
}

const SELECT_CLS =
  "rounded-md border border-border-strong bg-surface px-2.5 py-1.5 text-xs text-text-primary focus:border-accent-emerald";
const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function LiveSpotlightDesk({
  leagues,
  initialSpotlight,
  initialAtStake,
}: {
  leagues: SummaryLeagueRow[];
  initialSpotlight: SpotlightPayload | null;
  initialAtStake: SpotlightFixtureRow[];
}) {
  const chartTheme = useChartTheme();
  const [spotlight, setSpotlight] = useState<SpotlightPayload | null>(initialSpotlight);
  const [atStake, setAtStake] = useState<SpotlightFixtureRow[]>(initialAtStake);
  const [leagueFilter, setLeagueFilter] = useState("ALL");
  const [objectiveFilter, setObjectiveFilter] = useState("ALL");
  const [raceTierFilter, setRaceTierFilter] = useState<"ALL" | "OPEN" | "CONTESTED" | "RUNAWAY">("ALL");
  const [query, setQuery] = useState("");
  const [showTable, setShowTable] = useState(true);

  useEffect(() => {
    if (initialAtStake.length > 0 && initialSpotlight) return;
    const ctrl = new AbortController();
    (async () => {
      try {
        const [asRes, spRes] = await Promise.all([
          fetch(apiUrl("/simulation/live/at-stake?limit=240"), { signal: ctrl.signal }),
          fetch(apiUrl("/simulation/live/spotlight"), { signal: ctrl.signal }),
        ]);
        let loadedRows: SpotlightFixtureRow[] = initialAtStake;
        if (asRes.ok) {
          const json = (await asRes.json()) as unknown;
          const arr = Array.isArray(json) ? json : [];
          loadedRows = arr
            .map(normalizeFixtureRow)
            .filter((x): x is SpotlightFixtureRow => x !== null);
          setAtStake(loadedRows);
        }
        if (spRes.ok) {
          const spJson = (await spRes.json()) as SpotlightPayload;
          setSpotlight(spJson);
        } else if (loadedRows.length > 0) {
          setSpotlight(deriveSpotlightFromRows(loadedRows));
        }
      } catch {
        // Silent abort or offline backend
      }
    })();
    return () => ctrl.abort();
  }, [initialAtStake, initialSpotlight]);

  const effectiveSpotlight = useMemo(() => {
    if (spotlight && (spotlight.title.length > 0 || spotlight.overall.length > 0)) {
      return spotlight;
    }
    return atStake.length > 0 ? deriveSpotlightFromRows(atStake) : null;
  }, [spotlight, atStake]);

  const leagueMetrics = useMemo(() => {
    return leagues.map((l) => {
      const total = Math.max(1, l.played_matches + l.n_remaining);
      const progressPct = (l.played_matches / total) * 100;
      const favPct = (normProb(l.title_favourite_prob) ?? 0) * 100;
      const secPct = (normProb(l.second_favourite_prob) ?? 0) * 100;
      const marginPp = Math.max(0, favPct - secPct);
      const tier: "OPEN" | "CONTESTED" | "RUNAWAY" =
        marginPp < 20 ? "OPEN" : marginPp < 50 ? "CONTESTED" : "RUNAWAY";
      return { ...l, progressPct, favPct, secPct, marginPp, tier };
    });
  }, [leagues]);

  const filteredLeagues = useMemo(() => {
    return leagueMetrics.filter((l) => {
      if (leagueFilter !== "ALL" && l.league_code !== leagueFilter) return false;
      if (raceTierFilter !== "ALL" && l.tier !== raceTierFilter) return false;
      if (query.trim()) {
        const q = query.trim().toLowerCase();
        const info = getLeagueInfo(l.league_code);
        const hay = `${l.league_code} ${info.name} ${info.country} ${l.title_favourite} ${l.second_favourite ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [leagueMetrics, leagueFilter, raceTierFilter, query]);

  const objectives = useMemo(() => {
    const s = new Set<string>();
    for (const r of atStake) s.add(r.objective);
    return ["ALL", ...Array.from(s).sort()];
  }, [atStake]);

  const filteredStake = useMemo(() => {
    const q = query.trim().toLowerCase();
    return atStake
      .filter((r) => {
        if (leagueFilter !== "ALL" && r.league_code !== leagueFilter) return false;
        if (objectiveFilter !== "ALL" && r.objective !== objectiveFilter) return false;
        if (q) {
          const info = getLeagueInfo(r.league_code);
          const hay = `${r.league_code} ${info.name} ${r.home_team} ${r.away_team} ${r.team}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => b.leverage - a.leverage)
      .slice(0, 40);
  }, [atStake, leagueFilter, objectiveFilter, query]);

  const dynamicKpis = useMemo(() => {
    const totalRem = filteredLeagues.reduce((acc, l) => acc + l.n_remaining, 0);
    const openCount = filteredLeagues.filter((l) => l.tier === "OPEN").length;
    const margins = filteredLeagues.map((l) => l.marginPp).sort((a, b) => a - b);
    const medianMargin =
      margins.length > 0 ? margins[Math.floor(margins.length / 2)] : null;
    const peakSwing = filteredStake.length > 0 ? (normProb(filteredStake[0].leverage) ?? 0) * 100 : null;
    return {
      count: filteredLeagues.length,
      totalRem,
      openCount,
      medianMargin,
      peakSwing,
      peakRow: filteredStake[0] ?? null,
    };
  }, [filteredLeagues, filteredStake]);

  const scatterOption = useMemo<echarts.EChartsCoreOption>(() => {
    const makeSeriesData = (tier: "OPEN" | "CONTESTED" | "RUNAWAY") =>
      filteredLeagues
        .filter((l) => l.tier === tier)
        .map((l) => ({
          name: l.league_code,
          value: [
            Number(l.progressPct.toFixed(1)),
            Number(l.marginPp.toFixed(1)),
            l.n_remaining,
          ],
          meta: l,
        }));

    return {
      grid: { top: 38, right: 26, bottom: 42, left: 52 },
      legend: {
        top: 2,
        right: 8,
        textStyle: chartTheme.legendText,
      },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "item",
        formatter: (params: unknown) => {
          const p = asRecord(params);
          const d = asRecord(p?.data);
          const m = d?.meta as (typeof leagueMetrics)[number] | undefined;
          if (!m) return "";
          const info = getLeagueInfo(m.league_code);
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${m.league_code} · ${info.name} (${info.country})</div>
            <div>Favourite: <strong>${m.title_favourite}</strong> (${fmtNum(m.favPct, 1)}%)</div>
            ${m.second_favourite ? `<div>Chaser: <strong>${m.second_favourite}</strong> (${fmtNum(m.secPct, 1)}%)</div>` : ""}
            <div>Title Lead Margin: <strong>${fmtNum(m.marginPp, 1)} pp</strong></div>
            <div>Season Progress: <strong>${fmtNum(m.progressPct, 1)}%</strong> (${fmtInt(m.played_matches)} played / ${fmtInt(m.n_remaining)} left)</div>
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        name: "Season Progress (%)",
        nameLocation: "middle",
        nameGap: 26,
        min: 0,
        max: 100,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}%" },
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "value",
        name: "Title Lead (pp)",
        min: 0,
        max: 100,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}" },
        splitLine: chartTheme.splitLine,
      },
      series: [
        {
          name: "Wide Open (<20pp)",
          type: "scatter",
          itemStyle: { color: "#10b981", opacity: 0.88 },
          symbolSize: (val: number[]) => Math.max(10, Math.min(30, Math.sqrt(val[2] ?? 100) * 1.45)),
          label: {
            show: true,
            position: "top",
            formatter: "{b}",
            fontSize: 9,
            fontFamily: chartTheme.fontMono,
            color: chartTheme.textSecondary,
          },
          data: makeSeriesData("OPEN"),
        },
        {
          name: "Contested (20–50pp)",
          type: "scatter",
          itemStyle: { color: "#f59e0b", opacity: 0.82 },
          symbolSize: (val: number[]) => Math.max(10, Math.min(30, Math.sqrt(val[2] ?? 100) * 1.45)),
          label: {
            show: true,
            position: "top",
            formatter: "{b}",
            fontSize: 9,
            fontFamily: chartTheme.fontMono,
            color: chartTheme.textSecondary,
          },
          data: makeSeriesData("CONTESTED"),
        },
        {
          name: "Runaway (≥50pp)",
          type: "scatter",
          itemStyle: { color: "#64748b", opacity: 0.72 },
          symbolSize: (val: number[]) => Math.max(10, Math.min(30, Math.sqrt(val[2] ?? 100) * 1.45)),
          label: {
            show: true,
            position: "top",
            formatter: "{b}",
            fontSize: 9,
            fontFamily: chartTheme.fontMono,
            color: chartTheme.muted,
          },
          data: makeSeriesData("RUNAWAY"),
        },
      ],
    };
  }, [filteredLeagues, chartTheme]);

  const spotlightCards: Array<{
    key: string;
    label: string;
    badge: string;
    accent: "emerald" | "rose" | "sky";
    ringClass: string;
    accentText: string;
    row: SpotlightFixtureRow | null;
    runnerUps: SpotlightFixtureRow[];
  }> = [
    {
      key: "title",
      label: "Biggest Title Swing",
      badge: "TITLE",
      accent: "emerald",
      ringClass: "border-emerald-500/35",
      accentText: "text-accent-emerald",
      row: effectiveSpotlight?.title[0] ?? null,
      runnerUps: effectiveSpotlight?.title.slice(1, 3) ?? [],
    },
    {
      key: "relegation",
      label: "Biggest Survival Swing",
      badge: "RELEGATION",
      accent: "rose",
      ringClass: "border-rose-500/35",
      accentText: "text-accent-rose",
      row: effectiveSpotlight?.relegation[0] ?? null,
      runnerUps: effectiveSpotlight?.relegation.slice(1, 3) ?? [],
    },
    {
      key: "overall",
      label: "Highest Overall Swing",
      badge: "TOP-K / ALL",
      accent: "sky",
      ringClass: "border-sky-500/35",
      accentText: "text-accent-sky",
      row: effectiveSpotlight?.overall[0] ?? effectiveSpotlight?.top_k[0] ?? null,
      runnerUps: (effectiveSpotlight?.overall ?? []).slice(1, 3),
    },
  ];

  return (
    <section className="space-y-6">
      {/* Weekend Leverage Spotlight Cards */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-text-primary">
              Weekend Leverage Spotlight
            </h2>
            <p className="text-xs text-text-muted">
              Highest-impact upcoming fixtures across {effectiveSpotlight?.n_leagues ?? leagues.length} active leagues from{" "}
              <span className="font-mono">{fmtInt(effectiveSpotlight?.total_rows ?? atStake.length)}</span>{" "}
              evaluated fixture-club pairs
              {effectiveSpotlight?.n_sims ? ` (${fmtInt(effectiveSpotlight.n_sims)} conditional sims each)` : ""}.
            </p>
          </div>
          {effectiveSpotlight?.latest_as_of_date && (
            <span className="rounded-md border border-border-subtle bg-surface px-2.5 py-1 font-mono text-[10.5px] text-text-secondary">
              Cutoff {fmtDate(effectiveSpotlight.latest_as_of_date)}
            </span>
          )}
        </div>

        <div className="grid gap-4 lg:grid-cols-3">
          {spotlightCards.map((card) => {
            const r = card.row;
            const swingPp = r ? (normProb(r.leverage) ?? 0) * 100 : 0;
            return (
              <div
                key={card.key}
                className={`studio-card flex flex-col justify-between gap-4 border p-4 ${card.ringClass}`}
              >
                {r ? (
                  <>
                    <div className="space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <LeagueBadge code={r.league_code} compact />
                          <span className={`font-mono text-[10px] font-bold uppercase tracking-wider ${card.accentText}`}>
                            {card.label}
                          </span>
                        </div>
                        <span className={`num rounded-md border border-border-subtle bg-elevated px-2 py-0.5 font-mono text-xs font-bold ${card.accentText}`}>
                          +{fmtNum(swingPp, 1)}pp
                        </span>
                      </div>

                      <div className="rounded-lg border border-border-subtle bg-canvas/70 px-3 py-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <ClubCrest name={r.home_team} size={22} />
                            <span className="truncate text-sm font-bold text-text-primary">{r.home_team}</span>
                          </div>
                          <span className="shrink-0 font-mono text-[10px] uppercase text-text-muted">vs</span>
                          <div className="flex min-w-0 items-center justify-end gap-1.5">
                            <span className="truncate text-right text-sm font-bold text-text-primary">{r.away_team}</span>
                            <ClubCrest name={r.away_team} size={22} />
                          </div>
                        </div>
                        <div className="mt-1.5 flex items-center justify-between text-[11px] text-text-muted">
                          <span className="inline-flex items-center gap-1">
                            Focus: <ClubCrest name={r.team} size={13} />
                            <strong className="text-text-primary">{r.team}</strong>
                          </span>
                          <span className="font-mono text-[10px] uppercase">
                            {fmtObjectiveLabel(r.objective)}
                          </span>
                        </div>
                      </div>

                      <div className="space-y-1">
                        <SwingTrack
                          pLoss={r.p_obj_if_loss}
                          pDraw={r.p_obj_if_draw}
                          pWin={r.p_obj_if_win}
                          pBase={r.p_objective_unconditional}
                          accent={card.accent}
                        />
                        <div className="grid grid-cols-3 text-[11px]">
                          <div className="text-left">
                            <div className="text-[9.5px] uppercase text-text-muted">If Loss</div>
                            <div className="num font-mono font-semibold text-accent-rose">
                              {r.p_obj_if_loss != null ? fmtPct(normProb(r.p_obj_if_loss) ?? 0) : "-"}
                            </div>
                          </div>
                          <div className="text-center">
                            <div className="text-[9.5px] uppercase text-text-muted">If Draw</div>
                            <div className="num font-mono font-semibold text-text-secondary">
                              {r.p_obj_if_draw != null ? fmtPct(normProb(r.p_obj_if_draw) ?? 0) : "-"}
                            </div>
                          </div>
                          <div className="text-right">
                            <div className="text-[9.5px] uppercase text-text-muted">If Win</div>
                            <div className="num font-mono font-semibold text-accent-emerald">
                              {r.p_obj_if_win != null ? fmtPct(normProb(r.p_obj_if_win) ?? 0) : "-"}
                            </div>
                          </div>
                        </div>
                      </div>

                      {card.runnerUps.length > 0 && (
                        <div className="space-y-1 border-t border-border-subtle pt-2">
                          {card.runnerUps.map((ru, i) => (
                            <Link
                              key={`${card.key}-ru-${i}`}
                              href={`/simulation/live/${ru.league_code}`}
                              className="flex items-center justify-between gap-2 rounded-md px-1.5 py-1 text-[11px] text-text-secondary transition hover:bg-elevated hover:text-text-primary"
                            >
                              <span className="inline-flex min-w-0 items-center gap-1.5 truncate">
                                <span className="font-mono text-[10px] text-text-muted">{ru.league_code}</span>
                                <span className="truncate">{ru.home_team} vs {ru.away_team}</span>
                              </span>
                              <span className="num shrink-0 font-mono text-[10.5px] font-semibold text-text-primary">
                                +{fmtNum((normProb(ru.leverage) ?? 0) * 100, 1)}pp
                              </span>
                            </Link>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="flex items-center justify-between border-t border-border-subtle pt-2.5 text-[11px]">
                      <span className="font-mono text-[10px] text-text-muted">
                        Base: {r.p_objective_unconditional != null ? fmtPct(normProb(r.p_objective_unconditional) ?? 0) : "-"}
                        {r.n_sims ? ` · ${fmtInt(r.n_sims)} sims` : ""}
                      </span>
                      <Link
                        href={`/simulation/live/${r.league_code}`}
                        className="rounded-md bg-accent-emerald px-2.5 py-1 font-mono text-[10px] font-semibold text-on-accent-emerald transition-opacity hover:opacity-90"
                      >
                        Open {r.league_code} Twin &rarr;
                      </Link>
                    </div>
                  </>
                ) : (
                  <div className="py-6 text-center text-xs text-text-muted">
                    Restart FastAPI to load spotlight rows for {card.label.toLowerCase()}.
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Dynamic Filters + Live Recalculated KPI Strip */}
      <div className="studio-card space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            {(["ALL", "OPEN", "CONTESTED", "RUNAWAY"] as const).map((tier) => (
              <button
                key={tier}
                type="button"
                onClick={() => setRaceTierFilter(tier)}
                className={`rounded-md border px-2.5 py-1 font-mono text-[10.5px] font-semibold uppercase tracking-wide transition-colors ${
                  raceTierFilter === tier
                    ? "border-accent-emerald bg-accent-emerald text-on-accent-emerald"
                    : "border-border-subtle bg-canvas text-text-secondary hover:border-border-strong hover:text-text-primary"
                }`}
              >
                {tier === "ALL"
                  ? "All Races"
                  : tier === "OPEN"
                    ? "Open (<20pp)"
                    : tier === "CONTESTED"
                      ? "Contested"
                      : "Runaway"}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search league or club..."
              className="w-48 rounded-md border border-border-strong bg-canvas px-2.5 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-accent-emerald"
            />
            <select
              value={leagueFilter}
              onChange={(e) => setLeagueFilter(e.target.value)}
              aria-label="Filter league"
              className={SELECT_CLS}
            >
              <option value="ALL">All Leagues ({leagues.length})</option>
              {[...leagues]
                .sort((a, b) => a.league_code.localeCompare(b.league_code))
                .map((l) => (
                  <option key={l.league_code} value={l.league_code}>
                    {l.league_code} — {getLeagueInfo(l.league_code).name}
                  </option>
                ))}
            </select>
            <select
              value={objectiveFilter}
              onChange={(e) => setObjectiveFilter(e.target.value)}
              aria-label="Filter objective"
              className={SELECT_CLS}
            >
              {objectives.map((o) => (
                <option key={o} value={o}>
                  {o === "ALL" ? "All Objectives" : fmtObjectiveLabel(o)}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Filtered Leagues</div>
            <div className="num mt-1 text-xl font-bold text-text-primary">{fmtInt(dynamicKpis.count)}</div>
            <div className="text-[11px] text-text-muted">{fmtInt(dynamicKpis.openCount)} wide-open title races (&lt;20pp)</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Fixtures Remaining</div>
            <div className="num mt-1 text-xl font-bold text-accent-sky">{fmtInt(dynamicKpis.totalRem)}</div>
            <div className="text-[11px] text-text-muted">Across selected divisions</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Median Title Margin</div>
            <div className="num mt-1 text-xl font-bold text-text-primary">
              {dynamicKpis.medianMargin != null ? `${fmtNum(dynamicKpis.medianMargin, 1)} pp` : "-"}
            </div>
            <div className="text-[11px] text-text-muted">Favourite minus runner-up</div>
          </div>
          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Peak Fixture Swing</div>
            <div className="num mt-1 text-xl font-bold text-accent-emerald">
              {dynamicKpis.peakSwing != null ? `+${fmtNum(dynamicKpis.peakSwing, 1)} pp` : "-"}
            </div>
            <div className="truncate text-[11px] text-text-muted">
              {dynamicKpis.peakRow
                ? `${dynamicKpis.peakRow.league_code}: ${dynamicKpis.peakRow.home_team} vs ${dynamicKpis.peakRow.away_team}`
                : "No matching fixtures"}
            </div>
          </div>
        </div>
      </div>

      {/* Competitiveness vs Season Progress Scatter */}
      {filteredLeagues.length > 0 && (
        <ChartCard
          title="Title Race Tightness vs Season Progress"
          subtitle="Bubble size scales with remaining fixtures. Lower-right = late-season nail-biters."
          option={scatterOption}
          height={340}
          exportName="pitchatlas-live-competitiveness"
        />
      )}

      {/* Filterable Cross-League At-Stake Leverage Desk */}
      {atStake.length > 0 && (
        <div className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h3 className="text-sm font-bold text-text-primary">
                Top Leverage Fixtures ({filteredStake.length})
              </h3>
              <p className="text-xs text-text-muted">
                Visual track maps <span className="text-accent-rose">Loss</span> &rarr;{" "}
                <span className="text-text-secondary">Draw</span> &rarr;{" "}
                <span className="text-accent-emerald">Win</span> probability with vertical baseline tick.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowTable((v) => !v)}
                className={EXPORT_BTN}
              >
                {showTable ? "Collapse" : "Expand"}
              </button>
              <button
                type="button"
                onClick={() =>
                  downloadCsv(
                    "pitchatlas-spotlight-at-stake",
                    filteredStake.map((r) => ({ ...r }))
                  )
                }
                className={EXPORT_BTN}
              >
                CSV
              </button>
              <button
                type="button"
                onClick={() => downloadJson("pitchatlas-spotlight-at-stake", filteredStake)}
                className={EXPORT_BTN}
              >
                JSON
              </button>
            </div>
          </div>

          {showTable && (
            <div className="custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[960px]">
                <thead>
                  <tr>
                    <th className="sticky-col text-left">League</th>
                    <th className="text-left">Fixture</th>
                    <th className="text-left">Focus Club</th>
                    <th className="text-left">Objective</th>
                    <th className="min-w-[160px] text-center">Loss &rarr; Draw &rarr; Win</th>
                    <th className="text-right">Win</th>
                    <th className="text-right">Loss</th>
                    <th className="text-right">Swing</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredStake.map((m, idx) => {
                    const swingPp = (normProb(m.leverage) ?? 0) * 100;
                    const objLow = m.objective.toLowerCase();
                    const accent: "emerald" | "rose" | "sky" =
                      objLow === "relegation" ? "rose" : objLow === "title" ? "emerald" : "sky";
                    return (
                      <tr key={`${m.match_id ?? idx}-${m.team}-${m.objective}`}>
                        <td className="sticky-col whitespace-nowrap">
                          <Link href={`/simulation/live/${m.league_code}`} className="inline-flex hover:opacity-80">
                            <LeagueBadge code={m.league_code} compact />
                          </Link>
                          {m.as_of_date && (
                            <div className="num mt-0.5 text-[10px] text-text-muted">{fmtDate(m.as_of_date)}</div>
                          )}
                        </td>
                        <td className="text-xs text-text-primary">
                          <span className="inline-flex flex-wrap items-center gap-1.5">
                            <span className="inline-flex items-center gap-1.5 font-medium">
                              <ClubCrest name={m.home_team} size={16} />
                              <span>{m.home_team}</span>
                            </span>
                            <span className="font-mono text-[10px] uppercase text-text-muted">vs</span>
                            <span className="inline-flex items-center gap-1.5 font-medium">
                              <ClubCrest name={m.away_team} size={16} />
                              <span>{m.away_team}</span>
                            </span>
                          </span>
                        </td>
                        <td className="font-semibold text-text-primary">
                          <span className="inline-flex items-center gap-1.5">
                            <ClubCrest name={m.team} size={16} />
                            <span>{m.team}</span>
                          </span>
                        </td>
                        <td>
                          <span className="inline-block rounded-md border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-secondary">
                            {fmtObjectiveLabel(m.objective)}
                          </span>
                        </td>
                        <td>
                          <SwingTrack
                            pLoss={m.p_obj_if_loss}
                            pDraw={m.p_obj_if_draw}
                            pWin={m.p_obj_if_win}
                            pBase={m.p_objective_unconditional}
                            accent={accent}
                          />
                        </td>
                        <td className="num text-right text-accent-emerald">
                          {m.p_obj_if_win != null ? fmtPct(normProb(m.p_obj_if_win) ?? 0) : "-"}
                        </td>
                        <td className="num text-right text-accent-rose">
                          {m.p_obj_if_loss != null ? fmtPct(normProb(m.p_obj_if_loss) ?? 0) : "-"}
                        </td>
                        <td className="num text-right font-mono font-bold text-text-primary">
                          +{fmtNum(swingPp, 1)}pp
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
