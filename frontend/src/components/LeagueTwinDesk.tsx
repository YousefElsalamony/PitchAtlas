"use client";

import { useEffect, useMemo, useState } from "react";
import type * as echarts from "echarts";
import ChartCard from "@/components/ChartCard";
import { ClubCrest } from "@/components/SportsBadges";
import { fmtObjectiveLabel, type AtStakeFixture } from "@/components/LiveSimulationDesk";
import { useChartTheme } from "@/lib/chartTheme";
import { apiUrl } from "@/lib/config";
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

export interface ProjectedClubRow {
  team: string;
  current_points: number | null;
  played: number | null;
  expected_points: number;
  points_sd?: number | null;
  base_gd?: number | null;
  base_gf?: number | null;
  base_ga?: number | null;
  expected_gd?: number | null;
  title_prob: number;
  top_k_prob: number | null;
  top_k_alt_prob?: number | null;
  top_half_prob?: number | null;
  relegation_prob: number | null;
  expected_rank: number | null;
  n_sims?: number | null;
  n_remaining_fixtures?: number | null;
  top_k?: number | null;
  n_releg?: number | null;
  as_of_date?: string | null;
}

interface PositionDistRow {
  team: string;
  final_position: number;
  probability: number;
}

interface DcParamRow {
  team: string;
  attack: number;
  defence_weakness: number;
  gamma: number;
  rho: number;
  xi: number;
  n_matches: number;
  train_start?: string | null;
  train_end?: string | null;
}

interface RemainingFixtureRow {
  match_id: string;
  home_team: string;
  away_team: string;
  lambda_home: number;
  lambda_away: number;
}

interface NormalizedStakeRow {
  match_id?: string | null;
  date: string | null;
  home_team: string;
  away_team: string;
  focus_team: string;
  objective: string;
  prob_uncond: number | null;
  prob_if_win: number | null;
  prob_if_draw: number | null;
  prob_if_loss: number | null;
  leverage: number;
  n_sims: number | null;
}

type ZoneFilter = "ALL" | "TITLE" | "TOP_K" | "MID" | "RELEG";

function normProb(v: number | null | undefined): number | null {
  if (v == null || !Number.isFinite(v)) return null;
  return v > 1.001 ? v / 100 : Math.max(0, Math.min(1, v));
}

function poissonPmf(k: number, lam: number): number {
  let res = Math.exp(-Math.max(0.001, lam));
  for (let i = 1; i <= k; i++) res = (res * lam) / i;
  return res;
}

function dcMatchProbs(lh: number, la: number, rho: number): { pH: number; pD: number; pA: number } {
  const MAX_G = 8;
  const pHome = Array.from({ length: MAX_G + 1 }, (_, g) => poissonPmf(g, lh));
  const pAway = Array.from({ length: MAX_G + 1 }, (_, g) => poissonPmf(g, la));
  let sH = 0;
  let sD = 0;
  let sA = 0;
  for (let h = 0; h <= MAX_G; h++) {
    for (let a = 0; a <= MAX_G; a++) {
      let tau = 1;
      if (h === 0 && a === 0) tau = 1 - lh * la * rho;
      else if (h === 0 && a === 1) tau = 1 + lh * rho;
      else if (h === 1 && a === 0) tau = 1 + la * rho;
      else if (h === 1 && a === 1) tau = 1 - rho;
      const p = Math.max(0, pHome[h] * pAway[a] * tau);
      if (h > a) sH += p;
      else if (h === a) sD += p;
      else sA += p;
    }
  }
  const tot = sH + sD + sA || 1;
  return { pH: sH / tot, pD: sD / tot, pA: sA / tot };
}

function heatCellStyle(prob: number, zone: "TITLE" | "TOP_K" | "MID" | "RELEG"): React.CSSProperties {
  if (prob <= 0.0005) return {};
  const alpha = Math.min(0.92, Math.max(0.08, Math.pow(prob, 0.58) * 0.95));
  if (zone === "RELEG") {
    return {
      backgroundColor: `rgba(225, 29, 72, ${alpha.toFixed(3)})`,
      color: alpha > 0.45 ? "#ffffff" : undefined,
    };
  }
  if (zone === "TITLE") {
    return {
      backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})`,
      color: alpha > 0.45 ? "#ffffff" : undefined,
    };
  }
  if (zone === "TOP_K") {
    return {
      backgroundColor: `rgba(14, 165, 233, ${(alpha * 0.88).toFixed(3)})`,
      color: alpha > 0.48 ? "#ffffff" : undefined,
    };
  }
  return {
    backgroundColor: `rgba(100, 116, 139, ${(alpha * 0.72).toFixed(3)})`,
    color: alpha > 0.58 ? "#ffffff" : undefined,
  };
}

function normalizeStakeList(rawList: unknown[]): NormalizedStakeRow[] {
  return rawList
    .map((item): NormalizedStakeRow | null => {
      const r = asRecord(item);
      if (!r) return null;
      const home = typeof r.home_team === "string" ? r.home_team : "";
      const away = typeof r.away_team === "string" ? r.away_team : "";
      const focus =
        typeof r.focus_team === "string"
          ? r.focus_team
          : typeof r.team === "string"
            ? r.team
            : home;
      if (!home || !away) return null;
      return {
        match_id: typeof r.match_id === "string" ? r.match_id : null,
        date:
          typeof r.date === "string"
            ? r.date
            : typeof r.as_of_date === "string"
              ? r.as_of_date
              : null,
        home_team: home,
        away_team: away,
        focus_team: focus,
        objective: typeof r.objective === "string" ? r.objective : "title",
        prob_uncond: asNum(r.p_objective_unconditional),
        prob_if_win: asNum(r.prob_if_win ?? r.p_obj_if_win),
        prob_if_draw: asNum(r.prob_if_draw ?? r.p_obj_if_draw),
        prob_if_loss: asNum(r.prob_if_loss ?? r.p_obj_if_loss),
        leverage: asNum(r.leverage) ?? 0,
        n_sims: asNum(r.n_sims),
      };
    })
    .filter((x): x is NormalizedStakeRow => x !== null)
    .sort((a, b) => b.leverage - a.leverage);
}

const EXPORT_BTN =
  "rounded-md border border-border-strong bg-surface px-2 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-text-secondary transition-colors hover:border-accent-emerald hover:text-accent-emerald";

export default function LeagueTwinDesk({
  leagueCode,
  table,
  atStake,
}: {
  leagueCode: string;
  table: ProjectedClubRow[];
  atStake: AtStakeFixture[];
}) {
  const chartTheme = useChartTheme();
  const [zoneFilter, setZoneFilter] = useState<ZoneFilter>("ALL");
  const [objectiveFilter, setObjectiveFilter] = useState("ALL");
  const [hydratedTable, setHydratedTable] = useState<ProjectedClubRow[]>(table);
  const [hydratedStake, setHydratedStake] = useState<NormalizedStakeRow[]>(() =>
    normalizeStakeList(atStake)
  );
  const [positions, setPositions] = useState<PositionDistRow[]>([]);
  const [dcParams, setDcParams] = useState<DcParamRow[]>([]);
  const [fixtures, setFixtures] = useState<RemainingFixtureRow[]>([]);
  const [loadingExtra, setLoadingExtra] = useState(true);
  const [extraNote, setExtraNote] = useState<string | null>(null);
  const [selectedClub, setSelectedClub] = useState<string | null>(null);
  const [fixtureTab, setFixtureTab] = useState<"CLUB" | "LEVERAGE">("CLUB");

  useEffect(() => {
    setHydratedTable(table);
    setHydratedStake(normalizeStakeList(atStake));
  }, [leagueCode, table, atStake]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoadingExtra(true);
    setExtraNote(null);

    (async () => {
      try {
        const res = await fetch(apiUrl(`/simulation/live/${encodeURIComponent(leagueCode)}`), {
          signal: ctrl.signal,
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = asRecord(await res.json());
        if (!d) return;

        // Hydrate full standings row metadata (base_gf, base_ga, expected_gd, top_k, n_releg, etc.)
        if (Array.isArray(d.table) && d.table.length > 0) {
          const parsedTable: ProjectedClubRow[] = d.table
            .map((raw): ProjectedClubRow | null => {
              const r = asRecord(raw);
              if (!r || typeof r.team !== "string") return null;
              return {
                team: r.team,
                current_points: asNum(r.base_points ?? r.current_points ?? r.points),
                played: asNum(r.played ?? r.matches_played),
                expected_points: asNum(r.expected_points ?? r.exp_points) ?? 0,
                points_sd: asNum(r.points_sd),
                base_gd: asNum(r.base_gd),
                base_gf: asNum(r.base_gf),
                base_ga: asNum(r.base_ga),
                expected_gd: asNum(r.expected_gd),
                title_prob: asNum(r.title_prob ?? r.p_title) ?? 0,
                top_k_prob: asNum(r.top_k_prob ?? r.p_top_k),
                top_k_alt_prob: asNum(r.top_k_alt_prob),
                top_half_prob: asNum(r.top_half_prob),
                relegation_prob: asNum(r.relegation_prob ?? r.p_relegation),
                expected_rank: asNum(r.expected_rank),
                n_sims: asNum(r.n_sims),
                n_remaining_fixtures: asNum(r.n_remaining_fixtures),
                top_k: asNum(r.top_k),
                n_releg: asNum(r.n_releg),
                as_of_date: typeof r.as_of_date === "string" ? r.as_of_date : null,
              };
            })
            .filter((x): x is ProjectedClubRow => x !== null);
          if (parsedTable.length > 0) setHydratedTable(parsedTable);
        }

        if (Array.isArray(d.at_stake) && d.at_stake.length > 0) {
          setHydratedStake(normalizeStakeList(d.at_stake));
        }

        // Pull dedicated arrays (with graceful fallback to standalone routes if API not yet restarted)
        let posArr: unknown[] = Array.isArray(d.positions) ? d.positions : [];
        let dcArr: unknown[] = Array.isArray(d.dc_params) ? d.dc_params : [];
        let fxArr: unknown[] = Array.isArray(d.remaining_fixtures) ? d.remaining_fixtures : [];

        if (posArr.length === 0 || dcArr.length === 0 || fxArr.length === 0) {
          const [pRes, dRes, fRes] = await Promise.all([
            posArr.length === 0
              ? fetch(apiUrl(`/simulation/live/positions/${encodeURIComponent(leagueCode)}`), { signal: ctrl.signal }).catch(() => null)
              : null,
            dcArr.length === 0
              ? fetch(apiUrl(`/simulation/live/dc-params/${encodeURIComponent(leagueCode)}`), { signal: ctrl.signal }).catch(() => null)
              : null,
            fxArr.length === 0
              ? fetch(apiUrl(`/simulation/live/fixtures/${encodeURIComponent(leagueCode)}`), { signal: ctrl.signal }).catch(() => null)
              : null,
          ]);
          if (pRes?.ok) posArr = (await pRes.json()) as unknown[];
          if (dRes?.ok) dcArr = (await dRes.json()) as unknown[];
          if (fRes?.ok) fxArr = (await fRes.json()) as unknown[];
          if (posArr.length === 0 && dcArr.length === 0 && fxArr.length === 0) {
            setExtraNote("Restart FastAPI to activate the Position Heatmap, Dixon-Coles Quadrant, and Fixture Predictor endpoints.");
          }
        }

        setPositions(
          posArr
            .map((raw): PositionDistRow | null => {
              const r = asRecord(raw);
              if (!r || typeof r.team !== "string") return null;
              const fp = asNum(r.final_position);
              const prob = asNum(r.probability);
              if (fp == null || prob == null) return null;
              return { team: r.team, final_position: fp, probability: prob };
            })
            .filter((x): x is PositionDistRow => x !== null)
        );

        setDcParams(
          dcArr
            .map((raw): DcParamRow | null => {
              const r = asRecord(raw);
              if (!r || typeof r.team !== "string") return null;
              const att = asNum(r.attack);
              const defW = asNum(r.defence_weakness);
              if (att == null || defW == null) return null;
              return {
                team: r.team,
                attack: att,
                defence_weakness: defW,
                gamma: asNum(r.gamma) ?? 0,
                rho: asNum(r.rho) ?? 0,
                xi: asNum(r.xi) ?? 0,
                n_matches: asNum(r.n_matches) ?? 0,
                train_start: typeof r.train_start === "string" ? r.train_start : null,
                train_end: typeof r.train_end === "string" ? r.train_end : null,
              };
            })
            .filter((x): x is DcParamRow => x !== null)
        );

        setFixtures(
          fxArr
            .map((raw): RemainingFixtureRow | null => {
              const r = asRecord(raw);
              if (!r || typeof r.home_team !== "string" || typeof r.away_team !== "string") return null;
              const lh = asNum(r.lambda_home);
              const la = asNum(r.lambda_away);
              if (lh == null || la == null) return null;
              return {
                match_id: typeof r.match_id === "string" ? r.match_id : `${r.home_team}-${r.away_team}`,
                home_team: r.home_team,
                away_team: r.away_team,
                lambda_home: lh,
                lambda_away: la,
              };
            })
            .filter((x): x is RemainingFixtureRow => x !== null)
        );
      } catch {
        // Keep SSR table/stake visible
      } finally {
        if (!ctrl.signal.aborted) setLoadingExtra(false);
      }
    })();

    return () => ctrl.abort();
  }, [leagueCode]);

  const sortedAll = useMemo(
    () => [...hydratedTable].sort((a, b) => b.expected_points - a.expected_points),
    [hydratedTable]
  );

  const nTeams = sortedAll.length;
  const topK = sortedAll[0]?.top_k ?? 4;
  const nReleg = sortedAll[0]?.n_releg ?? 3;
  const rho = dcParams[0]?.rho ?? -0.07;

  const activeClub = useMemo(() => {
    if (selectedClub && sortedAll.some((r) => r.team === selectedClub)) return selectedClub;
    return sortedAll[0]?.team ?? null;
  }, [selectedClub, sortedAll]);

  const filteredClubs = useMemo(() => {
    return sortedAll.filter((r, idx) => {
      if (zoneFilter === "TITLE") return r.title_prob >= 0.05 || idx < 3;
      if (zoneFilter === "TOP_K") return idx < Math.max(topK + 2, 6) || (r.top_k_prob ?? 0) >= 0.15;
      if (zoneFilter === "MID") return r.title_prob < 0.05 && (r.relegation_prob ?? 0) < 0.1;
      if (zoneFilter === "RELEG") return (r.relegation_prob ?? 0) >= 0.05 || idx >= nTeams - Math.max(nReleg + 2, 5);
      return true;
    });
  }, [sortedAll, zoneFilter, topK, nReleg, nTeams]);

  const zoneKpis = useMemo(() => {
    const focus = sortedAll.find((r) => r.team === activeClub) ?? sortedAll[0];
    const avgXpts =
      filteredClubs.length > 0
        ? filteredClubs.reduce((a, r) => a + r.expected_points, 0) / filteredClubs.length
        : 0;
    const avgSd =
      filteredClubs.length > 0
        ? filteredClubs.reduce((a, r) => a + (r.points_sd ?? 0), 0) / filteredClubs.length
        : 0;
    const sumTitle = filteredClubs.reduce((a, r) => a + r.title_prob, 0);
    const totalRem = sortedAll[0]?.n_remaining_fixtures ?? fixtures.length;
    return { focus, avgXpts, avgSd, sumTitle, totalRem };
  }, [sortedAll, activeClub, filteredClubs, fixtures.length]);

  // Expected Points Ladder with drawn ±1 SD whiskers + banked current-points marker dot
  const pointsOption = useMemo<echarts.EChartsCoreOption>(() => {
    const rows = filteredClubs;
    const allRefVals: number[] = [];
    for (const r of rows) {
      const sd = r.points_sd ?? 0;
      allRefVals.push(r.expected_points - sd, r.expected_points + sd);
      if (r.current_points != null) allRefVals.push(r.current_points);
    }
    const minVal = allRefVals.length ? Math.min(...allRefVals) : 0;
    const maxVal = allRefVals.length ? Math.max(...allRefVals) : 100;

    return {
      grid: { top: 28, right: 86, bottom: 38, left: 150 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null || !rows[idx]) return "";
          const r = rows[idx];
          const sdTxt = r.points_sd != null ? ` ± ${fmtNum(r.points_sd, 1)}` : "";
          const rangeTxt =
            r.points_sd != null
              ? `${fmtNum(r.expected_points - r.points_sd, 1)} – ${fmtNum(r.expected_points + r.points_sd, 1)}`
              : "-";
          const gainTxt =
            r.current_points != null ? `+${fmtNum(r.expected_points - r.current_points, 1)} projected` : "";
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${r.team}</div>
            <div>Current Pts (dot): <strong>${r.current_points != null ? fmtInt(r.current_points) : "-"}</strong> ${r.played != null ? `(${fmtInt(r.played)} played)` : ""}</div>
            <div>Expected Pts: <strong>${fmtNum(r.expected_points, 1)}${sdTxt}</strong> ${gainTxt ? `<span style="opacity:.75">(${gainTxt})</span>` : ""}</div>
            <div>±1 SD Band: <strong>${rangeTxt}</strong></div>
            <div>Title: <strong>${fmtPct(r.title_prob)}</strong> · Releg: <strong>${r.relegation_prob != null ? fmtPct(r.relegation_prob) : "-"}</strong></div>
          </div>`;
        },
      },
      legend: {
        top: 0,
        right: 8,
        textStyle: chartTheme.legendText,
        data: ["Expected Pts", "±1 SD Whisker & Banked Pts"],
      },
      xAxis: {
        type: "value",
        min: Math.max(0, Math.floor(minVal - 3)),
        max: Math.ceil(maxVal + 4),
        name: "Points (dot = banked, bar = xPts, whisker = ±1 SD)",
        nameLocation: "middle",
        nameGap: 24,
        nameTextStyle: { ...chartTheme.axisLabel, fontSize: 10 },
        axisLabel: chartTheme.axisLabel,
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "category",
        inverse: true,
        data: rows.map((r) => {
          const rank = sortedAll.findIndex((x) => x.team === r.team) + 1;
          return `${rank}. ${r.team}`;
        }),
        axisLabel: { ...chartTheme.axisLabel, fontSize: 10 },
      },
      series: [
        {
          name: "Expected Pts",
          type: "bar",
          barWidth: 12,
          z: 2,
          data: rows.map((r) => {
            const isSel = r.team === activeClub;
            const baseColor =
              r.title_prob >= 0.15
                ? "#10b981"
                : (r.relegation_prob ?? 0) >= 0.25
                  ? "#e11d48"
                  : "#64748b";
            return {
              value: Number(r.expected_points.toFixed(1)),
              itemStyle: {
                borderRadius: [0, 4, 4, 0],
                color: baseColor,
                opacity: activeClub && !isSel ? 0.72 : 1,
                borderColor: isSel ? chartTheme.text : "transparent",
                borderWidth: isSel ? 1.5 : 0,
              },
            };
          }),
        },
        {
          name: "±1 SD Whisker & Banked Pts",
          type: "custom",
          z: 4,
          renderItem: (
            _params: unknown,
            api: {
              value: (dim: number) => number;
              coord: (val: [number, number]) => [number, number];
            }
          ) => {
            const yIdx = api.value(0);
            const lo = api.value(1);
            const hi = api.value(2);
            const cur = api.value(3);
            const mean = api.value(4);
            const sd = api.value(5);
            const loPt = api.coord([lo, yIdx]);
            const hiPt = api.coord([hi, yIdx]);
            const children: Record<string, unknown>[] = [];

            if (sd > 0.01) {
              children.push(
                {
                  type: "line",
                  shape: { x1: loPt[0], y1: loPt[1], x2: hiPt[0], y2: hiPt[1] },
                  style: { stroke: chartTheme.text, lineWidth: 1.5, opacity: 0.82 },
                },
                {
                  type: "line",
                  shape: { x1: loPt[0], y1: loPt[1] - 4, x2: loPt[0], y2: loPt[1] + 4 },
                  style: { stroke: chartTheme.text, lineWidth: 1.5, opacity: 0.82 },
                },
                {
                  type: "line",
                  shape: { x1: hiPt[0], y1: hiPt[1] - 4, x2: hiPt[0], y2: hiPt[1] + 4 },
                  style: { stroke: chartTheme.text, lineWidth: 1.5, opacity: 0.82 },
                }
              );
            }

            if (Number.isFinite(cur) && cur >= 0) {
              const curPt = api.coord([cur, yIdx]);
              children.push({
                type: "circle",
                shape: { cx: curPt[0], cy: curPt[1], r: 3.8 },
                style: {
                  fill: "#ffffff",
                  stroke: "#0f172a",
                  lineWidth: 1.8,
                },
              });
            }

            const lbl = sd > 0.01 ? `${mean.toFixed(1)} ± ${sd.toFixed(1)}` : mean.toFixed(1);
            children.push({
              type: "text",
              style: {
                text: lbl,
                x: hiPt[0] + 7,
                y: hiPt[1],
                textVerticalAlign: "middle",
                fill: chartTheme.text,
                fontFamily: chartTheme.fontMono,
                fontSize: 9.5,
              },
            });

            return { type: "group", children };
          },
          data: rows.map((r, idx) => {
            const sd = r.points_sd ?? 0;
            return [
              idx,
              Number((r.expected_points - sd).toFixed(2)),
              Number((r.expected_points + sd).toFixed(2)),
              r.current_points != null ? Number(r.current_points) : NaN,
              Number(r.expected_points.toFixed(2)),
              Number(sd.toFixed(2)),
            ];
          }),
        },
      ],
    };
  }, [filteredClubs, sortedAll, activeClub, chartTheme]);

  // Position Probability Matrix Map
  const posMap = useMemo(() => {
    const m = new Map<string, Map<number, number>>();
    for (const p of positions) {
      let inner = m.get(p.team);
      if (!inner) {
        inner = new Map<number, number>();
        m.set(p.team, inner);
      }
      inner.set(p.final_position, p.probability);
    }
    return m;
  }, [positions]);

  const maxPos = useMemo(() => {
    const mp = positions.reduce((acc, p) => Math.max(acc, p.final_position), 0);
    return mp > 0 ? mp : nTeams;
  }, [positions, nTeams]);

  const posColumns = useMemo(
    () => Array.from({ length: maxPos }, (_, i) => i + 1),
    [maxPos]
  );

  // Focus Club Exact Finish-Position Distribution Bar Chart
  const focusPosOption = useMemo<echarts.EChartsCoreOption>(() => {
    const inner = activeClub ? posMap.get(activeClub) : undefined;
    const vals = posColumns.map((pos) => Number((((inner?.get(pos) ?? 0) * 100)).toFixed(2)));
    return {
      grid: { top: 20, right: 18, bottom: 38, left: 46 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [];
          const first = asRecord(arr[0]);
          const idx = asNum(first?.dataIndex);
          if (idx == null) return "";
          const pos = posColumns[idx];
          const p = inner?.get(pos) ?? 0;
          return `<div><strong>${activeClub} — Finish #${pos}</strong><br/>Probability: <strong>${fmtPct(p)}</strong></div>`;
        },
      },
      xAxis: {
        type: "category",
        data: posColumns.map((p) => `#${p}`),
        name: "Final League Position",
        nameLocation: "middle",
        nameGap: 24,
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: { ...chartTheme.axisLabel, fontSize: 10 },
      },
      yAxis: {
        type: "value",
        name: "Prob (%)",
        nameTextStyle: chartTheme.axisLabel,
        axisLabel: { ...chartTheme.axisLabel, formatter: "{value}%" },
        splitLine: chartTheme.splitLine,
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 26,
          data: vals.map((v, i) => {
            const pos = posColumns[i];
            const color =
              pos === 1
                ? "#10b981"
                : pos <= topK
                  ? "#0ea5e9"
                  : pos > maxPos - nReleg
                    ? "#e11d48"
                    : "#64748b";
            return {
              value: v,
              itemStyle: { color, borderRadius: [4, 4, 0, 0] },
            };
          }),
          label: {
            show: true,
            position: "top",
            formatter: (p: { value: number }) => (p.value >= 3 ? `${p.value.toFixed(0)}%` : ""),
            color: chartTheme.textSecondary,
            fontFamily: chartTheme.fontMono,
            fontSize: 9,
          },
        },
      ],
    };
  }, [activeClub, posMap, posColumns, topK, maxPos, nReleg, chartTheme]);

  // Dixon-Coles Attack vs Defensive Strength Quadrant (invert defence_weakness so Up = Stronger Defence!)
  const dcActiveRows = useMemo(() => {
    const activeNames = new Set(sortedAll.map((r) => r.team));
    const filtered = dcParams.filter((d) => activeNames.has(d.team));
    return filtered.length > 0 ? filtered : dcParams;
  }, [dcParams, sortedAll]);

  const dcOption = useMemo<echarts.EChartsCoreOption>(() => {
    const maxAbsX = Math.max(
      0.35,
      ...dcActiveRows.map((d) => Math.abs(d.attack))
    );
    const maxAbsY = Math.max(
      0.35,
      ...dcActiveRows.map((d) => Math.abs(d.defence_weakness))
    );
    const padX = Number((maxAbsX * 1.18).toFixed(2));
    const padY = Number((maxAbsY * 1.18).toFixed(2));

    const clubByName = new Map(sortedAll.map((r) => [r.team, r]));

    return {
      grid: { top: 28, right: 26, bottom: 44, left: 56 },
      tooltip: {
        ...chartTheme.tooltip,
        trigger: "item",
        formatter: (params: unknown) => {
          const p = asRecord(params);
          const d = asRecord(p?.data);
          const row = d?.meta as DcParamRow | undefined;
          if (!row) return "";
          const st = clubByName.get(row.team);
          return `<div style="line-height:1.6">
            <div style="font-weight:700;color:${chartTheme.text}">${row.team}</div>
            <div>Attack (&alpha;): <strong>${row.attack >= 0 ? "+" : ""}${fmtNum(row.attack, 3)}</strong></div>
            <div>Defensive Strength (&minus;&delta;): <strong>${-row.defence_weakness >= 0 ? "+" : ""}${fmtNum(-row.defence_weakness, 3)}</strong></div>
            <div>Home Adv (&gamma;): ${fmtNum(row.gamma, 3)} · Low-score (&rho;): ${fmtNum(row.rho, 3)}</div>
            ${st ? `<div>Projected xPts: <strong>${fmtNum(st.expected_points, 1)}</strong> · Title: <strong>${fmtPct(st.title_prob)}</strong></div>` : ""}
            <div style="opacity:.75;font-size:10px">Fit: ${row.train_start ?? ""} &rarr; ${row.train_end ?? ""} (${fmtInt(row.n_matches)} matches)</div>
          </div>`;
        },
      },
      xAxis: {
        type: "value",
        name: "Attack Rating (α — right is stronger)",
        nameLocation: "middle",
        nameGap: 26,
        min: -padX,
        max: padX,
        nameTextStyle: { ...chartTheme.axisLabel, fontSize: 10 },
        axisLabel: chartTheme.axisLabel,
        splitLine: chartTheme.splitLine,
      },
      yAxis: {
        type: "value",
        name: "Defence (−δ)",
        min: -padY,
        max: padY,
        nameTextStyle: { ...chartTheme.axisLabel, fontSize: 10 },
        axisLabel: chartTheme.axisLabel,
        splitLine: chartTheme.splitLine,
      },
      series: [
        {
          type: "scatter",
          symbolSize: (val: number[], params: { data?: { meta?: DcParamRow } }) =>
            params?.data?.meta?.team === activeClub ? 18 : 11,
          markLine: {
            silent: true,
            symbol: "none",
            lineStyle: { type: "dashed", color: chartTheme.border, width: 1 },
            data: [{ xAxis: 0 }, { yAxis: 0 }],
          },
          label: {
            show: true,
            position: "top",
            formatter: (p: { data?: { meta?: DcParamRow } }) => p?.data?.meta?.team ?? "",
            color: chartTheme.textSecondary,
            fontSize: 9,
          },
          data: dcActiveRows.map((row) => {
            const st = clubByName.get(row.team);
            const isSel = row.team === activeClub;
            const color = isSel
              ? "#f59e0b"
              : (st?.title_prob ?? 0) >= 0.15
                ? "#10b981"
                : (st?.relegation_prob ?? 0) >= 0.25
                  ? "#e11d48"
                  : row.attack >= 0 && -row.defence_weakness >= 0
                    ? "#0ea5e9"
                    : "#64748b";
            return {
              value: [Number(row.attack.toFixed(3)), Number((-row.defence_weakness).toFixed(3))],
              itemStyle: {
                color,
                borderColor: isSel ? chartTheme.text : "transparent",
                borderWidth: isSel ? 2 : 0,
                opacity: isSel ? 1 : 0.88,
              },
              meta: row,
            };
          }),
        },
      ],
    };
  }, [dcActiveRows, sortedAll, activeClub, chartTheme]);

  // Focus Club Upcoming Fixtures with exact Dixon-Coles Poisson 1X2
  const clubFixtures = useMemo(() => {
    if (!activeClub) return [];
    return fixtures
      .filter((f) => f.home_team === activeClub || f.away_team === activeClub)
      .map((f) => {
        const isHome = f.home_team === activeClub;
        const opponent = isHome ? f.away_team : f.home_team;
        const { pH, pD, pA } = dcMatchProbs(f.lambda_home, f.lambda_away, rho);
        const pWin = isHome ? pH : pA;
        const pLoss = isHome ? pA : pH;
        const xPts = 3 * pWin + pD;
        const xgFor = isHome ? f.lambda_home : f.lambda_away;
        const xgAg = isHome ? f.lambda_away : f.lambda_home;
        return { ...f, isHome, opponent, pWin, pDraw: pD, pLoss, xPts, xgFor, xgAg };
      });
  }, [activeClub, fixtures, rho]);

  const clubSosAvg = useMemo(() => {
    if (clubFixtures.length === 0) return null;
    return clubFixtures.reduce((acc, f) => acc + f.xPts, 0) / clubFixtures.length;
  }, [clubFixtures]);

  const objectives = useMemo(() => {
    const s = new Set<string>();
    for (const r of hydratedStake) s.add(r.objective);
    return ["ALL", ...Array.from(s).sort()];
  }, [hydratedStake]);

  const filteredStake = useMemo(() => {
    return hydratedStake
      .filter((m) => objectiveFilter === "ALL" || m.objective === objectiveFilter)
      .sort((a, b) => b.leverage - a.leverage);
  }, [hydratedStake, objectiveFilter]);

  const focusRow = zoneKpis.focus;
  const focusPosInner = activeClub ? posMap.get(activeClub) : undefined;
  const focusPeakPos = useMemo(() => {
    if (!focusPosInner || focusPosInner.size === 0) return null;
    let bestPos = 1;
    let bestP = -1;
    focusPosInner.forEach((p, pos) => {
      if (p > bestP) {
        bestP = p;
        bestPos = pos;
      }
    });
    return { pos: bestPos, prob: bestP };
  }, [focusPosInner]);

  return (
    <div className="space-y-8">
      {/* Dynamic Zone Filters + Active Focus Club KPI Strip */}
      <section className="studio-card space-y-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ["ALL", `All Clubs (${nTeams})`],
                ["TITLE", "Title Race"],
                ["TOP_K", `Top-${topK} Zone`],
                ["MID", "Mid-Table"],
                ["RELEG", `Relegation (B${nReleg})`],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setZoneFilter(k)}
                className={`rounded-md border px-2.5 py-1 font-mono text-[10.5px] font-semibold uppercase tracking-wide transition-colors ${
                  zoneFilter === k
                    ? "border-accent-emerald bg-accent-emerald text-on-accent-emerald"
                    : "border-border-subtle bg-canvas text-text-secondary hover:border-border-strong hover:text-text-primary"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
            {focusRow?.as_of_date && (
              <span className="rounded-md border border-border-subtle bg-canvas px-2 py-0.5 font-mono">
                As of {fmtDate(focusRow.as_of_date)}
              </span>
            )}
            {focusRow?.n_sims && (
              <span className="rounded-md border border-border-subtle bg-canvas px-2 py-0.5 font-mono">
                {fmtInt(focusRow.n_sims)} season sims
              </span>
            )}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="rounded-lg border border-border-subtle bg-canvas p-3 lg:col-span-2">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">
              Selected Focus Club (click any row below)
            </div>
            {focusRow ? (
              <div className="mt-1.5 flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2.5">
                  <ClubCrest name={focusRow.team} size={30} />
                  <div className="min-w-0">
                    <div className="truncate text-base font-bold text-text-primary">{focusRow.team}</div>
                    <div className="num text-[11px] text-text-muted">
                      {focusRow.current_points != null ? `${fmtInt(focusRow.current_points)} pts` : "-"} ·{" "}
                      {focusRow.played != null ? `${fmtInt(focusRow.played)} pl` : "-"}
                      {focusRow.base_gf != null && focusRow.base_ga != null
                        ? ` · GF/GA ${fmtInt(focusRow.base_gf)}:${fmtInt(focusRow.base_ga)}`
                        : ""}
                    </div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="num font-mono text-lg font-bold text-accent-emerald">
                    {fmtNum(focusRow.expected_points, 1)}
                    {focusRow.points_sd != null && (
                      <span className="text-xs font-normal text-text-muted"> ±{fmtNum(focusRow.points_sd, 1)}</span>
                    )}
                  </div>
                  <div className="text-[10px] text-text-muted">
                    xRank {focusRow.expected_rank != null ? `#${fmtNum(focusRow.expected_rank, 1)}` : "-"}
                  </div>
                </div>
              </div>
            ) : (
              <div className="mt-2 text-xs text-text-muted">No clubs loaded.</div>
            )}
          </div>

          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Zone Avg xPts</div>
            <div className="num mt-1 text-xl font-bold text-text-primary">
              {fmtNum(zoneKpis.avgXpts, 1)}
            </div>
            <div className="num text-[11px] text-text-muted">Avg ±{fmtNum(zoneKpis.avgSd, 1)} SD spread</div>
          </div>

          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Focus Mode Finish</div>
            <div className="num mt-1 text-xl font-bold text-accent-sky">
              {focusPeakPos ? `#${focusPeakPos.pos}` : focusRow?.expected_rank != null ? `#${Math.round(focusRow.expected_rank)}` : "-"}
            </div>
            <div className="num text-[11px] text-text-muted">
              {focusPeakPos ? `${fmtPct(focusPeakPos.prob)} modal prob` : "Loading dist..."}
            </div>
          </div>

          <div className="rounded-lg border border-border-subtle bg-canvas p-3">
            <div className="font-mono text-[10px] uppercase tracking-wider text-text-muted">Focus Run-In xPts/G</div>
            <div className="num mt-1 text-xl font-bold text-text-primary">
              {clubSosAvg != null ? fmtNum(clubSosAvg, 2) : "-"}
            </div>
            <div className="num text-[11px] text-text-muted">
              {clubFixtures.length > 0 ? `${clubFixtures.length} fixtures left` : `${fmtInt(zoneKpis.totalRem)} league left`}
            </div>
          </div>
        </div>

        {extraNote && (
          <div className="rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-text-primary">
            {extraNote}
          </div>
        )}
      </section>

      {/* Standings Table + Expected Points Ladder with ±1 SD Whiskers */}
      <div className="grid gap-6 lg:grid-cols-[1.18fr_0.82fr]">
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-text-primary">
                Projected Final Standings ({leagueCode})
              </h2>
              <p className="text-xs text-text-muted">
                Click any club row to inspect its exact finish curve, DC profile, and run-in fixtures.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  downloadCsv(
                    `pitchatlas-live-${leagueCode}`,
                    sortedAll.map((r, i) => ({ rank: i + 1, ...r }))
                  )
                }
                className={EXPORT_BTN}
              >
                CSV
              </button>
              <button
                type="button"
                onClick={() => downloadJson(`pitchatlas-live-${leagueCode}`, sortedAll)}
                className={EXPORT_BTN}
              >
                JSON
              </button>
            </div>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="studio-table min-w-[740px]">
              <thead>
                <tr>
                  <th className="w-10 text-left">#</th>
                  <th className="sticky-col text-left">Club</th>
                  <th className="text-right">Cur</th>
                  <th className="text-right">GD</th>
                  <th className="text-right">xPts ± SD</th>
                  <th className="min-w-[125px] text-right">Title %</th>
                  <th className="text-right">Top-{topK} %</th>
                  <th className="text-right">Releg %</th>
                </tr>
              </thead>
              <tbody>
                {filteredClubs.map((r) => {
                  const fullRank = sortedAll.findIndex((x) => x.team === r.team) + 1;
                  const isSel = r.team === activeClub;
                  return (
                    <tr
                      key={r.team}
                      onClick={() => setSelectedClub(r.team)}
                      className={`cursor-pointer transition-colors ${
                        isSel ? "bg-emerald-500/10" : "hover:bg-elevated/60"
                      }`}
                    >
                      <td className="num text-xs text-text-muted">{fullRank}</td>
                      <td className="sticky-col font-semibold text-text-primary">
                        <span className="inline-flex items-center gap-2">
                          <ClubCrest name={r.team} size={18} />
                          <span className="truncate">{r.team}</span>
                        </span>
                      </td>
                      <td className="num text-right text-xs text-text-muted">
                        {r.current_points != null ? fmtInt(r.current_points) : "-"}
                      </td>
                      <td className="num text-right text-xs text-text-secondary">
                        {r.base_gd != null
                          ? `${r.base_gd > 0 ? "+" : ""}${fmtInt(r.base_gd)}`
                          : "-"}
                      </td>
                      <td className="num text-right font-bold text-text-primary">
                        {fmtNum(r.expected_points, 1)}
                        {r.points_sd != null && (
                          <span className="ml-1 text-[10.5px] font-normal text-text-muted">
                            ±{fmtNum(r.points_sd, 1)}
                          </span>
                        )}
                      </td>
                      <td>
                        <div className="flex items-center justify-end gap-2">
                          <div className="h-1.5 w-14 overflow-hidden rounded-full bg-subtle">
                            <div
                              className={`h-full rounded-full ${r.title_prob >= 0.15 ? "bg-emerald-500" : "bg-text-primary"}`}
                              style={{ width: `${Math.min(100, r.title_prob * 100)}%` }}
                            />
                          </div>
                          <span
                            className={`num w-11 text-right font-semibold ${
                              r.title_prob >= 0.05 ? "text-accent-emerald" : "text-text-muted"
                            }`}
                          >
                            {fmtPct(r.title_prob)}
                          </span>
                        </div>
                      </td>
                      <td className="num text-right text-accent-sky">
                        {r.top_k_prob != null ? fmtPct(r.top_k_prob) : "-"}
                      </td>
                      <td
                        className={`num text-right ${
                          (r.relegation_prob ?? 0) >= 0.15
                            ? "font-semibold text-accent-rose"
                            : "text-text-muted"
                        }`}
                      >
                        {r.relegation_prob != null ? fmtPct(r.relegation_prob) : "-"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <ChartCard
          title="Expected Points Ladder (±1 SD Whiskers)"
          subtitle="White dot = banked points. Bar = mean xPts. Whisker = ±1 SD uncertainty band."
          option={pointsOption}
          height={Math.max(380, filteredClubs.length * 26 + 76)}
          exportName={`pitchatlas-xpts-whiskers-${leagueCode}`}
        />
      </div>

      {/* Position-Probability Heatmap Matrix */}
      {positions.length > 0 && (
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div>
              <h2 className="text-sm font-bold text-text-primary">
                Position-Probability Heatmap Matrix ({leagueCode})
              </h2>
              <p className="text-xs text-text-muted">
                Exact finish probabilities <span className="font-mono">P(1st…{maxPos}th)</span> from{" "}
                <span className="font-mono">{fmtInt(positions.length)}</span> club-position cells.
                Dashed lines mark Top-{topK} and Relegation (bottom {nReleg}) cutoffs.
              </p>
            </div>
            <div className="flex items-center gap-3 font-mono text-[10px] text-text-muted">
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" /> #1 Title
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-sky-500" /> Top-{topK}
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-slate-500" /> Mid
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-2.5 w-2.5 rounded-sm bg-rose-500" /> Releg
              </span>
              <button
                type="button"
                onClick={() => downloadCsv(`pitchatlas-pos-matrix-${leagueCode}`, positions.map((r) => ({ ...r })))}
                className={EXPORT_BTN}
              >
                CSV
              </button>
            </div>
          </div>

          <div className="custom-scrollbar overflow-x-auto">
            <table className="w-full min-w-[820px] border-collapse text-[10.5px]">
              <thead>
                <tr className="border-b border-border-subtle bg-elevated/50">
                  <th className="sticky left-0 z-10 min-w-[165px] bg-elevated px-3 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-text-muted">
                    Club
                  </th>
                  {posColumns.map((pos) => (
                    <th
                      key={pos}
                      className={`min-w-[34px] px-1 py-2 text-center font-mono text-[10px] ${
                        pos === 1
                          ? "font-bold text-accent-emerald"
                          : pos <= topK
                            ? "text-accent-sky"
                            : pos > maxPos - nReleg
                              ? "text-accent-rose"
                              : "text-text-muted"
                      } ${
                        pos === topK
                          ? "border-r-2 border-dashed border-sky-500/60"
                          : pos === maxPos - nReleg
                            ? "border-r-2 border-dashed border-rose-500/60"
                            : ""
                      }`}
                    >
                      {pos}
                    </th>
                  ))}
                  <th className="px-2.5 py-2 text-right font-mono text-[10px] text-text-muted">xRk</th>
                </tr>
              </thead>
              <tbody>
                {filteredClubs.map((r) => {
                  const rowMap = posMap.get(r.team);
                  const isSel = r.team === activeClub;
                  return (
                    <tr
                      key={r.team}
                      onClick={() => setSelectedClub(r.team)}
                      className={`cursor-pointer border-b border-border-subtle/60 transition ${
                        isSel ? "ring-1 ring-inset ring-emerald-500/60" : "hover:bg-elevated/40"
                      }`}
                    >
                      <td
                        className={`sticky left-0 z-10 whitespace-nowrap px-3 py-1.5 font-semibold text-text-primary ${
                          isSel ? "bg-elevated" : "bg-surface"
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          <ClubCrest name={r.team} size={16} />
                          <span className="truncate">{r.team}</span>
                        </span>
                      </td>
                      {posColumns.map((pos) => {
                        const p = rowMap?.get(pos) ?? 0;
                        const zone: "TITLE" | "TOP_K" | "MID" | "RELEG" =
                          pos === 1
                            ? "TITLE"
                            : pos <= topK
                              ? "TOP_K"
                              : pos > maxPos - nReleg
                                ? "RELEG"
                                : "MID";
                        const txt =
                          p >= 0.0095
                            ? `${Math.round(p * 100)}`
                            : p >= 0.002
                              ? "<1"
                              : "";
                        return (
                          <td
                            key={pos}
                            title={`${r.team} finishing #${pos}: ${fmtPct(p)}`}
                            style={heatCellStyle(p, zone)}
                            className={`num px-0.5 py-1.5 text-center font-mono text-[10px] tabular-nums ${
                              pos === topK
                                ? "border-r-2 border-dashed border-sky-500/50"
                                : pos === maxPos - nReleg
                                  ? "border-r-2 border-dashed border-rose-500/50"
                                  : "border-r border-border-subtle/20"
                            }`}
                          >
                            {txt}
                          </td>
                        );
                      })}
                      <td className="num px-2.5 py-1.5 text-right font-mono text-[10.5px] font-semibold text-text-secondary">
                        {r.expected_rank != null ? fmtNum(r.expected_rank, 1) : "-"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Focus Club Finish Distribution + Dixon-Coles Attack vs Defence Quadrant */}
      {(positions.length > 0 || dcActiveRows.length > 0) && (
        <div className="grid gap-6 lg:grid-cols-2">
          {positions.length > 0 && activeClub && (
            <ChartCard
              title={`${activeClub} — Exact Finish Distribution`}
              subtitle="Click any club in the standings or heatmap matrix to switch focus club."
              option={focusPosOption}
              height={320}
              exportName={`pitchatlas-finish-dist-${leagueCode}-${activeClub.replace(/\s+/g, "-")}`}
            />
          )}
          {dcActiveRows.length > 0 && (
            <ChartCard
              title={`Dixon-Coles Attack vs Defence (${leagueCode})`}
              subtitle={`Top-right = elite attack & stingy defence. γ=${fmtNum(dcActiveRows[0]?.gamma ?? 0, 3)}, ρ=${fmtNum(dcActiveRows[0]?.rho ?? 0, 3)} (${fmtInt(dcActiveRows[0]?.n_matches ?? 0)} matches).`}
              option={dcOption}
              height={320}
              exportName={`pitchatlas-dc-quadrant-${leagueCode}`}
            />
          )}
        </div>
      )}

      {/* Run-In Fixtures (DC-Poisson 1X2) & High-Leverage Fixtures Toggle */}
      {(clubFixtures.length > 0 || filteredStake.length > 0) && (
        <section className="studio-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setFixtureTab("LEVERAGE")}
                className={`rounded-md border px-2.5 py-1 font-mono text-[10.5px] font-semibold uppercase tracking-wide transition-colors ${
                  fixtureTab === "LEVERAGE"
                    ? "border-accent-emerald bg-accent-emerald text-on-accent-emerald"
                    : "border-border-subtle bg-canvas text-text-secondary hover:text-text-primary"
                }`}
              >
                High-Leverage ({filteredStake.length})
              </button>
              {clubFixtures.length > 0 && activeClub && (
                <button
                  type="button"
                  onClick={() => setFixtureTab("CLUB")}
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[10.5px] font-semibold uppercase tracking-wide transition-colors ${
                    fixtureTab === "CLUB"
                      ? "border-accent-emerald bg-accent-emerald text-on-accent-emerald"
                      : "border-border-subtle bg-canvas text-text-secondary hover:text-text-primary"
                  }`}
                >
                  <ClubCrest name={activeClub} size={13} />
                  <span>{activeClub} Run-In ({clubFixtures.length})</span>
                </button>
              )}
            </div>

            {fixtureTab === "LEVERAGE" ? (
              <div className="flex items-center gap-2">
                <select
                  value={objectiveFilter}
                  onChange={(e) => setObjectiveFilter(e.target.value)}
                  aria-label="Filter objective"
                  className="rounded-md border border-border-strong bg-surface px-2.5 py-1 text-xs text-text-primary"
                >
                  {objectives.map((o) => (
                    <option key={o} value={o}>
                      {o === "ALL" ? "All Objectives" : fmtObjectiveLabel(o)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => downloadCsv(`pitchatlas-stake-${leagueCode}`, filteredStake.map((r) => ({ ...r })))}
                  className={EXPORT_BTN}
                >
                  CSV
                </button>
              </div>
            ) : (
              <div className="font-mono text-[10.5px] text-text-muted">
                Dixon-Coles Poisson 1X2 (ρ={fmtNum(rho, 3)}) · Expected xPts/game:{" "}
                <strong className="text-text-primary">
                  {clubSosAvg != null ? fmtNum(clubSosAvg, 2) : "-"}
                </strong>
              </div>
            )}
          </div>

          {fixtureTab === "CLUB" && clubFixtures.length > 0 && activeClub ? (
            <div className="custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[760px]">
                <thead>
                  <tr>
                    <th className="text-left">ID</th>
                    <th className="text-left">Venue</th>
                    <th className="text-left">Opponent</th>
                    <th className="text-right">xG For / Ag</th>
                    <th className="min-w-[160px] text-center">Win / Draw / Loss</th>
                    <th className="text-right">xPts</th>
                  </tr>
                </thead>
                <tbody>
                  {clubFixtures.map((f) => (
                    <tr key={f.match_id}>
                      <td className="num font-mono text-[10.5px] text-text-muted">
                        {f.match_id.split("_").pop()}
                      </td>
                      <td>
                        <span
                          className={`rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                            f.isHome
                              ? "border-emerald-500/40 bg-emerald-500/10 text-accent-emerald"
                              : "border-border-subtle bg-subtle text-text-secondary"
                          }`}
                        >
                          {f.isHome ? "HOME" : "AWAY"}
                        </span>
                      </td>
                      <td className="font-semibold text-text-primary">
                        <button
                          type="button"
                          onClick={() => setSelectedClub(f.opponent)}
                          className="inline-flex items-center gap-2 hover:underline"
                          title={`Switch focus to ${f.opponent}`}
                        >
                          <ClubCrest name={f.opponent} size={17} />
                          <span>{f.opponent}</span>
                        </button>
                      </td>
                      <td className="num text-right font-mono text-xs text-text-secondary">
                        {fmtNum(f.xgFor, 2)} &ndash; {fmtNum(f.xgAg, 2)}
                      </td>
                      <td>
                        <div className="space-y-1">
                          <div className="flex h-2 w-full overflow-hidden rounded-full">
                            <div className="bg-emerald-500" style={{ width: `${f.pWin * 100}%` }} />
                            <div className="bg-slate-400" style={{ width: `${f.pDraw * 100}%` }} />
                            <div className="bg-rose-500" style={{ width: `${f.pLoss * 100}%` }} />
                          </div>
                          <div className="num flex justify-between font-mono text-[10px] text-text-muted">
                            <span className="text-accent-emerald">{fmtPct(f.pWin)}</span>
                            <span>{fmtPct(f.pDraw)}</span>
                            <span className="text-accent-rose">{fmtPct(f.pLoss)}</span>
                          </div>
                        </div>
                      </td>
                      <td className="num text-right font-mono font-bold text-text-primary">
                        {fmtNum(f.xPts, 2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="custom-scrollbar overflow-x-auto">
              <table className="studio-table min-w-[900px]">
                <thead>
                  <tr>
                    <th className="text-left">Date</th>
                    <th className="text-left">Fixture</th>
                    <th className="text-left">Focus Club</th>
                    <th className="text-left">Objective</th>
                    <th className="text-right">If Win</th>
                    <th className="text-right">If Draw</th>
                    <th className="text-right">If Loss</th>
                    <th className="min-w-[140px] text-right">Swing (pp)</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredStake.map((m, idx) => {
                    const pW = normProb(m.prob_if_win);
                    const pD = normProb(m.prob_if_draw);
                    const pL = normProb(m.prob_if_loss);
                    const swingPp = (normProb(m.leverage) ?? 0) * 100;
                    return (
                      <tr key={`${m.match_id ?? idx}-${m.focus_team}-${m.objective}`}>
                        <td className="num text-xs text-text-muted">
                          {m.date ? fmtDate(m.date) : "-"}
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
                          <button
                            type="button"
                            onClick={() => setSelectedClub(m.focus_team)}
                            className="inline-flex items-center gap-1.5 hover:underline"
                          >
                            <ClubCrest name={m.focus_team} size={16} />
                            <span>{m.focus_team}</span>
                          </button>
                        </td>
                        <td>
                          <span className="inline-block rounded-md border border-border-subtle bg-subtle px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-secondary">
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
                            <div className="h-1.5 w-16 overflow-hidden rounded-full bg-subtle">
                              <div
                                className="h-full rounded-full bg-accent-emerald"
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
          )}
        </section>
      )}

      {loadingExtra && (
        <div className="text-center font-mono text-[11px] text-text-muted">
          Hydrating position distributions, Dixon-Coles ratings, and remaining fixtures...
        </div>
      )}
    </div>
  );
}
