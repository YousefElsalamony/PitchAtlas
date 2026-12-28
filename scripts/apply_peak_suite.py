from __future__ import annotations

import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
BAK = ROOT / "artifacts" / "backups"

backups: dict[Path, str | None] = {}


def backup(p: Path) -> None:
    if p in backups:
        return
    if p.exists():
        backups[p] = p.read_text(encoding="utf-8")
        dst = BAK / p.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(p, dst)
    else:
        backups[p] = None


def write_file(p: Path, content: str, label: str) -> bool:
    if p.exists() and p.read_text(encoding="utf-8") == content:
        print(f"  [SKIP] {label}: already up to date")
        return False
    backup(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="\n")
    print(f"  [OK]   {label}: written")
    return True


def rollback_all() -> None:
    print("  [ROLLBACK] Reverting all changes from this run...")
    for p, orig in backups.items():
        if orig is None:
            if p.exists():
                p.unlink()
        else:
            p.write_text(orig, encoding="utf-8")


# =============================================================================
# [1/7] app/api.py — 4 new live endpoints + sorted & enriched /simulation/live/{code}
# =============================================================================
print("=== [1/7] Upgrading app/api.py ===")
api_path = ROOT / "app" / "api.py"
api_txt = api_path.read_text(encoding="utf-8")

NEW_ROUTES_MARKER = 'def simulation_live_spotlight('
NEW_ROUTES = '''@app.get("/simulation/live/spotlight", tags=["Season Twin & Simulation"], summary="Cross-league weekend leverage spotlight")
def simulation_live_spotlight(
    per_category: Annotated[int, Query(ge=1, le=10, description="Unique matches per objective bucket")] = 3,
) -> dict[str, Any]:
    df = _df("simulation/live_at_stake.parquet")
    if df.empty:
        return {
            "total_rows": 0,
            "n_leagues": 0,
            "n_sims": 0,
            "latest_as_of_date": None,
            "title": [],
            "relegation": [],
            "top_k": [],
            "overall": [],
        }

    ranked = df.sort_values("leverage", ascending=False)

    def _top_unique(sub: Any) -> list[dict[str, Any]]:
        if "match_id" in sub.columns:
            sub = sub.drop_duplicates(subset=["match_id"], keep="first")
        return _records(sub.head(per_category))

    obj_series = ranked["objective"].astype(str).str.lower()
    title_rows = _top_unique(ranked[obj_series == "title"])
    releg_rows = _top_unique(ranked[obj_series == "relegation"])
    topk_rows = _top_unique(ranked[obj_series.isin(["top_k", "top_k_alt"])])
    overall_rows = _top_unique(ranked)

    latest_date = None
    if "as_of_date" in df.columns:
        valid_dates = df["as_of_date"].dropna().astype(str)
        if not valid_dates.empty:
            latest_date = valid_dates.max()

    n_sims_val = int(df["n_sims"].max()) if "n_sims" in df.columns and not df["n_sims"].dropna().empty else 0
    return {
        "total_rows": int(len(df)),
        "n_leagues": int(df["league_code"].nunique()) if "league_code" in df.columns else 0,
        "n_sims": n_sims_val,
        "latest_as_of_date": latest_date,
        "title": title_rows,
        "relegation": releg_rows,
        "top_k": topk_rows,
        "overall": overall_rows,
    }


@app.get("/simulation/live/positions/{league_code}", tags=["Season Twin & Simulation"], summary="Exact finish-position probabilities for a live league")
def simulation_live_positions(league_code: str) -> list[dict[str, Any]]:
    code = league_code.strip().upper()
    df = _df("simulation/live_position_distributions.parquet")
    g = df[df["league_code"].astype(str).str.upper() == code]
    if g.empty:
        known = sorted(df["league_code"].astype(str).str.upper().unique().tolist())
        raise HTTPException(
            status_code=404,
            detail=f"no position distributions for league '{league_code}'. Available: {', '.join(known)}",
        )
    g = g.sort_values(["team", "final_position"], ascending=[True, True])
    return _records(g)


@app.get("/simulation/live/dc-params/{league_code}", tags=["Season Twin & Simulation"], summary="Dixon-Coles attack/defence parameters for a live league")
def simulation_live_dc_params(league_code: str) -> list[dict[str, Any]]:
    code = league_code.strip().upper()
    df = _df("simulation/live_dc_params.parquet")
    g = df[df["league_code"].astype(str).str.upper() == code].copy()
    if g.empty:
        known = sorted(df["league_code"].astype(str).str.upper().unique().tolist())
        raise HTTPException(
            status_code=404,
            detail=f"no Dixon-Coles params for league '{league_code}'. Available: {', '.join(known)}",
        )
    if "ref_date" in g.columns:
        g["ref_date"] = g["ref_date"].astype(str).str.slice(0, 10)
    g = g.sort_values(["attack", "defence_weakness"], ascending=[False, True])
    return _records(g)


@app.get("/simulation/live/fixtures/{league_code}", tags=["Season Twin & Simulation"], summary="Remaining fixtures with expected goals for a live league")
def simulation_live_fixtures(
    league_code: str,
    team: Annotated[Optional[str], Query(description="Filter fixtures involving this club")] = None,
) -> list[dict[str, Any]]:
    code = league_code.strip().upper()
    df = _df("simulation/live_remaining_fixtures.parquet")
    g = df[df["league_code"].astype(str).str.upper() == code]
    if g.empty:
        known = sorted(df["league_code"].astype(str).str.upper().unique().tolist())
        raise HTTPException(
            status_code=404,
            detail=f"no remaining fixtures for league '{league_code}'. Available: {', '.join(known)}",
        )
    if team:
        t_low = team.strip().lower()
        g = g[
            (g["home_team"].astype(str).str.lower() == t_low)
            | (g["away_team"].astype(str).str.lower() == t_low)
        ]
    if "match_id" in g.columns:
        g = g.sort_values("match_id")
    return _records(g)


'''

OLD_DETAIL = '''@app.get("/simulation/live/{league_code}", tags=["Season Twin & Simulation"], summary="Combined live twin detail for a league")
def simulation_live_detail(league_code: str) -> dict[str, Any]:
    code = league_code.strip().upper()
    rows = simulation_live_table(code)
    at_stake_df = _df("simulation/live_at_stake.parquet")
    at_stake_col = "league_code" if "league_code" in at_stake_df.columns else "league"
    at_stake_rows = _records(at_stake_df[at_stake_df[at_stake_col].astype(str).str.upper() == code].head(40))
    meta = next((r for r in _live_leagues() if str(r.get("league_code", "")).upper() == code), {})
    return {
        **meta,
        "league_code": code,
        "table": rows,
        "standings": rows,
        "rows": rows,
        "at_stake": at_stake_rows,
    }'''

NEW_DETAIL = '''@app.get("/simulation/live/{league_code}", tags=["Season Twin & Simulation"], summary="Combined live twin detail for a league")
def simulation_live_detail(league_code: str) -> dict[str, Any]:
    code = league_code.strip().upper()
    rows = simulation_live_table(code)

    at_stake_df = _df("simulation/live_at_stake.parquet")
    at_stake_col = "league_code" if "league_code" in at_stake_df.columns else "league"
    as_g = at_stake_df[at_stake_df[at_stake_col].astype(str).str.upper() == code]
    if "leverage" in as_g.columns:
        as_g = as_g.sort_values("leverage", ascending=False)
    at_stake_rows = _records(as_g.head(60))

    pos_rows: list[dict[str, Any]] = []
    try:
        pos_df = _df("simulation/live_position_distributions.parquet")
        pg = pos_df[pos_df["league_code"].astype(str).str.upper() == code]
        if not pg.empty:
            pos_rows = _records(pg.sort_values(["team", "final_position"]))
    except Exception:
        pos_rows = []

    dc_rows: list[dict[str, Any]] = []
    try:
        dc_df = _df("simulation/live_dc_params.parquet")
        dg = dc_df[dc_df["league_code"].astype(str).str.upper() == code].copy()
        if not dg.empty:
            if "ref_date" in dg.columns:
                dg["ref_date"] = dg["ref_date"].astype(str).str.slice(0, 10)
            dc_rows = _records(dg.sort_values(["attack", "defence_weakness"], ascending=[False, True]))
    except Exception:
        dc_rows = []

    fix_rows: list[dict[str, Any]] = []
    try:
        fx_df = _df("simulation/live_remaining_fixtures.parquet")
        fg = fx_df[fx_df["league_code"].astype(str).str.upper() == code]
        if not fg.empty:
            if "match_id" in fg.columns:
                fg = fg.sort_values("match_id")
            fix_rows = _records(fg)
    except Exception:
        fix_rows = []

    meta = next((r for r in _live_leagues() if str(r.get("league_code", "")).upper() == code), {})
    return {
        **meta,
        "league_code": code,
        "table": rows,
        "standings": rows,
        "rows": rows,
        "at_stake": at_stake_rows,
        "positions": pos_rows,
        "dc_params": dc_rows,
        "remaining_fixtures": fix_rows,
    }'''

api_new = api_txt
if NEW_ROUTES_MARKER not in api_new:
    if OLD_DETAIL not in api_new:
        raise RuntimeError("Could not find exact simulation_live_detail block in app/api.py")
    api_new = api_new.replace(OLD_DETAIL, NEW_ROUTES + NEW_DETAIL, 1)
write_file(api_path, api_new, "app/api.py")

# =============================================================================
# [2/7] LiveSimulationDesk.tsx — add top_k_alt objective label
# =============================================================================
print("\n=== [2/7] Patching LiveSimulationDesk.tsx objective labels ===")
lsd_path = SRC / "components" / "LiveSimulationDesk.tsx"
lsd_new = lsd_path.read_text(encoding="utf-8")
if 'top_k_alt:' not in lsd_new:
    lsd_new = lsd_new.replace(
        '    top_k: "Top-K",\n',
        '    top_k: "Top-K",\n    top_k_alt: "Top-K (Alt)",\n',
        1,
    )
write_file(lsd_path, lsd_new, "LiveSimulationDesk.tsx")

# =============================================================================
# [3/7] LiveSpotlightDesk.tsx (NEW) — Weekend Leverage Spotlight + Dynamic KPIs + Competitiveness Scatter + Filterable At-Stake Desk
# =============================================================================
print("\n=== [3/7] Creating LiveSpotlightDesk.tsx ===")
spotlight_code = '''"use client";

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
'''
write_file(SRC / "components" / "LiveSpotlightDesk.tsx", spotlight_code, "LiveSpotlightDesk.tsx")

# =============================================================================
# [4/7] app/simulation/live/page.tsx — wire LiveSpotlightDesk above LiveLeaguesGrid
# =============================================================================
print("\n=== [4/7] Updating app/simulation/live/page.tsx ===")
slp_path = SRC / "app" / "simulation" / "live" / "page.tsx"
slp_txt = slp_path.read_text(encoding="utf-8")
slp_new = slp_txt

if "LiveSpotlightDesk" not in slp_new:
    slp_new = slp_new.replace(
        '''import LiveLeaguesGrid, {
  type ContenderRow,
  type LiveLeagueCardData,
} from "@/components/LiveLeaguesGrid";''',
        '''import LiveLeaguesGrid, {
  type ContenderRow,
  type LiveLeagueCardData,
} from "@/components/LiveLeaguesGrid";
import LiveSpotlightDesk, {
  type SpotlightFixtureRow,
  type SpotlightPayload,
  type SummaryLeagueRow,
} from "@/components/LiveSpotlightDesk";''',
        1,
    )
    slp_new = slp_new.replace(
        '  const payload = await fetchFirstJson(["/simulation/live"]);',
        '''  const [payload, spotlightRaw, atStakeRaw] = await Promise.all([
    fetchFirstJson(["/simulation/live"]),
    fetchFirstJson(["/simulation/live/spotlight"]),
    fetchFirstJson(["/simulation/live/at-stake?limit=240"]),
  ]);''',
        1,
    )
    slp_new = slp_new.replace(
        '''      <StudioContainer>
        <LiveLeaguesGrid leagues={hydrated} />
      </StudioContainer>''',
        '''      <StudioContainer>
        <div className="space-y-8">
          <LiveSpotlightDesk
            leagues={rawList.map((item): SummaryLeagueRow => ({
              league_code: pickStr(item, ["league_code", "code", "league"]).toUpperCase(),
              as_of_date: pickStr(item, ["as_of_date", "as_of"]) || null,
              played_matches: asNum(item.played_matches) ?? 0,
              n_remaining: asNum(item.n_remaining ?? item.n_remaining_fixtures) ?? 0,
              teams: asNum(item.teams ?? item.n_teams) ?? 20,
              title_favourite: pickStr(item, ["title_favourite", "title_favorite", "leader"]) || "-",
              title_favourite_prob: normalizeProb(asNum(item.title_favourite_prob ?? item.title_prob)) ?? 0,
              second_favourite: pickStr(item, ["second_favourite", "runner_up"]) || null,
              second_favourite_prob: normalizeProb(asNum(item.second_favourite_prob)),
              n_sims: asNum(item.n_sims) ?? asNum(rec?.n_sims) ?? 10000,
            })).filter((r) => Boolean(r.league_code))}
            initialSpotlight={
              spotlightRaw && typeof spotlightRaw === "object" && "title" in spotlightRaw
                ? (spotlightRaw as SpotlightPayload)
                : null
            }
            initialAtStake={
              Array.isArray(atStakeRaw) ? (atStakeRaw as SpotlightFixtureRow[]) : []
            }
          />
          <LiveLeaguesGrid leagues={hydrated} />
        </div>
      </StudioContainer>''',
        1,
    )
write_file(slp_path, slp_new, "app/simulation/live/page.tsx")

# =============================================================================
# [5/7] LeagueTwinDesk.tsx — PEAK UPGRADE:
#   - Dynamic Zone Filters & Focus-Club KPI Strip
#   - Expected Points Ladder with drawn ±1 SD whiskers + current-points marker dot + non-overlapping "xPts ± SD" label
#   - ClubCrest-annotated Position-Probability Heatmap Matrix (P(1st..Nth)) with Top-K / Relegation cutoffs
#   - Dixon-Coles Attack vs Defensive Strength Quadrant ECharts scatter
#   - Focus Club Exact Finish-Position Distribution ECharts bar chart
#   - Focus Club Upcoming Fixtures table with exact Dixon-Coles Poisson P(W/D/L) & Strength of Schedule
#   - High-Leverage Fixtures table with visual Loss -> Draw -> Win tracks
# =============================================================================
print("\n=== [5/7] Upgrading LeagueTwinDesk.tsx (Full Peak Suite) ===")
ltd_code = '''"use client";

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
              exportName={`pitchatlas-finish-dist-${leagueCode}-${activeClub.replace(/\\s+/g, "-")}`}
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
'''
write_file(SRC / "components" / "LeagueTwinDesk.tsx", ltd_code, "LeagueTwinDesk.tsx")

# =============================================================================
# [6/7] ReportReader.tsx — scroll-spy TOC, reading progress bar, print:hidden chrome, tabular-nums alignment
# =============================================================================
print("\n=== [6/7] Upgrading ReportReader.tsx (Scroll-spy + Progress + Tabular-Nums + Print) ===")
rr_path = SRC / "components" / "ReportReader.tsx"
rr_txt = rr_path.read_text(encoding="utf-8")
rr_new = rr_txt

# Add activeId + scrollPct state & IntersectionObserver
if "activeSectionId" not in rr_new:
    rr_new = rr_new.replace(
        "  const [lightbox, setLightbox] = useState<ReportFigure | null>(null);",
        '''  const [lightbox, setLightbox] = useState<ReportFigure | null>(null);
  const [activeSectionId, setActiveSectionId] = useState<string>(sections[0]?.id ?? "");
  const [readProgress, setReadProgress] = useState<number>(0);

  useEffect(() => {
    const onScroll = () => {
      const doc = document.documentElement;
      const max = Math.max(1, doc.scrollHeight - window.innerHeight);
      setReadProgress(Math.min(100, Math.max(0, (window.scrollY / max) * 100)));
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  useEffect(() => {
    if (sections.length === 0) return;
    const ids = sections.map((s) => s.id);
    if (figures.length > 0) ids.push("report-figures");
    const els = ids
      .map((id) => document.getElementById(id))
      .filter((el): el is HTMLElement => el !== null);
    if (els.length === 0) return;

    const io = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible.length > 0 && visible[0].target.id) {
          setActiveSectionId(visible[0].target.id);
        }
      },
      { rootMargin: "-18% 0px -65% 0px", threshold: [0, 0.1, 0.5] }
    );
    for (const el of els) io.observe(el);
    return () => io.disconnect();
  }, [sections, figures.length]);''',
        1,
    )

# Hide zoom hint in print + add break-inside-avoid on figure wrapper
rr_new = rr_new.replace(
    '<span className="my-4 block">',
    '<span className="my-4 block break-inside-avoid">',
)
rr_new = rr_new.replace(
    '<span className="opacity-70 transition group-hover:opacity-100">Click to zoom</span>',
    '<span className="opacity-70 transition group-hover:opacity-100 print:hidden">Click to zoom</span>',
)
rr_new = rr_new.replace(
    'className="group relative block w-full overflow-hidden rounded-xl border border-border-subtle bg-surface p-2 text-left transition hover:border-border-strong"',
    'className="group relative block w-full overflow-hidden rounded-xl border border-border-subtle bg-surface p-2 text-left transition hover:border-border-strong print:border-0 print:bg-transparent print:p-0"',
)

# Guard numeric cells + right-align tabular-nums inside Markdown <td>
old_td_block = '''      td: ({ children }) => {
        const raw = extractPlainText(children).replace(/\\([^)]*\\)/g, "").trim();
        const isSafeEntity =
          raw.length >= 3 &&
          raw.length <= 36 &&
          !/^[A-Z]{2,5}$/.test(raw) &&
          !REPORT_ENTITY_STOPWORDS.has(raw.toLowerCase()) &&
          /^[A-Za-zÀ-ÿ0-9.'\\-\\s&]+$/.test(raw);
        const clubUrl = isSafeEntity ? resolveClubBadgeUrl(raw) : null;
        const nationUrl = !clubUrl && isSafeEntity ? resolveNationBadgeUrl(raw) : null;
        return (
          <td className="border-t border-border-subtle px-2.5 py-1.5 align-middle text-[11.5px]">
            {clubUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <ClubCrest name={raw} size={14} />
                <span>{children}</span>
              </span>
            ) : nationUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <NationFlag name={raw} size={15} />
                <span>{children}</span>
              </span>
            ) : (
              children
            )}
          </td>
        );
      },'''

new_td_block = '''      td: ({ children }) => {
        const fullTxt = extractPlainText(children).trim();
        const isNumeric =
          /^[-+−]?\\s*\\$?\\d[\\d,.\\s]*(?:%|pp|bp|x|pts|s|ms|MB|GB|k|M)?(?:\\s*±\\s*[\\d.]+(?:%|pp)?)?(?:\\s*[-–]\\s*[\\d,.]+%?)?$/i.test(
            fullTxt
          ) ||
          fullTxt === "-" ||
          fullTxt === "—" ||
          fullTxt === "N/A";
        const raw = fullTxt.replace(/\\([^)]*\\)/g, "").trim();
        const isSafeEntity =
          !isNumeric &&
          raw.length >= 3 &&
          raw.length <= 36 &&
          /[A-Za-z]/.test(raw) &&
          !/^[A-Z]{2,5}$/.test(raw) &&
          !REPORT_ENTITY_STOPWORDS.has(raw.toLowerCase()) &&
          /^[A-Za-zÀ-ÿ0-9.'\\-\\s&]+$/.test(raw);
        const clubUrl = isSafeEntity ? resolveClubBadgeUrl(raw) : null;
        const nationUrl = !clubUrl && isSafeEntity ? resolveNationBadgeUrl(raw) : null;
        return (
          <td
            className={`border-t border-border-subtle px-2.5 py-1.5 align-middle text-[11.5px] ${
              isNumeric ? "whitespace-nowrap text-right font-mono tabular-nums text-text-primary" : ""
            }`}
          >
            {clubUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <ClubCrest name={raw} size={14} />
                <span>{children}</span>
              </span>
            ) : nationUrl ? (
              <span className="inline-flex items-center gap-1.5">
                <NationFlag name={raw} size={15} />
                <span>{children}</span>
              </span>
            ) : (
              children
            )}
          </td>
        );
      },'''
if old_td_block in rr_new:
    rr_new = rr_new.replace(old_td_block, new_td_block, 1)

# Add print:block, print:hidden TOC + progress bar + active link styling
rr_new = rr_new.replace(
    '<div className="grid gap-10 lg:grid-cols-[250px_1fr]">',
    '''<div className="fixed left-0 right-0 top-0 z-50 h-[2px] bg-transparent print:hidden" aria-hidden="true">
        <div className="h-full bg-emerald-500 transition-[width] duration-150" style={{ width: `${readProgress}%` }} />
      </div>
      <div className="grid gap-10 lg:grid-cols-[250px_1fr] print:block">''',
    1,
)
rr_new = rr_new.replace(
    '<aside className="hidden lg:block">',
    '<aside className="hidden lg:block print:hidden">',
    1,
)
rr_new = rr_new.replace(
    '''                  className={`block text-xs leading-snug text-text-secondary transition-colors hover:text-accent-emerald hover:underline ${
                    s.level >= 3
                      ? "pl-3 text-[11px] text-text-muted"
                      : "font-medium"
                  }`}''',
    '''                  aria-current={activeSectionId === s.id ? "location" : undefined}
                  className={`block border-l-2 py-0.5 pl-2.5 text-xs leading-snug transition-colors ${
                    activeSectionId === s.id
                      ? "border-accent-emerald font-semibold text-accent-emerald"
                      : s.level >= 3
                        ? "border-transparent pl-5 text-[11px] text-text-muted hover:text-text-primary"
                        : "border-transparent font-medium text-text-secondary hover:text-accent-emerald"
                  }`}''',
    1,
)
rr_new = rr_new.replace(
    '<details className="studio-card p-4 lg:hidden">',
    '<details className="studio-card p-4 lg:hidden print:hidden">',
    1,
)
rr_new = rr_new.replace(
    '<div className="studio-card p-5 sm:p-6 md:p-10">',
    '<div className="studio-card p-5 sm:p-6 md:p-10 print:border-0 print:bg-transparent print:p-0 print:shadow-none">',
    1,
)
rr_new = rr_new.replace(
    '<div className="mx-auto max-w-[74ch] space-y-8">',
    '<div className="mx-auto max-w-[74ch] space-y-8 print:max-w-none print:space-y-6">',
    1,
)
rr_new = rr_new.replace(
    'className="block pt-2 text-xs font-semibold text-accent-emerald hover:underline"',
    '''aria-current={activeSectionId === "report-figures" ? "location" : undefined}
                  className={`block border-l-2 pl-2.5 pt-1 text-xs font-semibold transition-colors ${
                    activeSectionId === "report-figures"
                      ? "border-accent-emerald text-accent-emerald"
                      : "border-transparent text-text-secondary hover:text-accent-emerald"
                  }`}''',
    1,
)
write_file(rr_path, rr_new, "ReportReader.tsx")

# =============================================================================
# [7/7] globals.css — clean @media print editorial PDF stylesheet
# =============================================================================
print("\n=== [7/7] Adding @media print rules to globals.css ===")
gcss_path = SRC / "app" / "globals.css"
gcss_txt = gcss_path.read_text(encoding="utf-8")
if "@media print" not in gcss_txt:
    print_css = '''

/* === PITCHATLAS PUBLICATION PRINT / PDF FINISH === */
@media print {
  @page {
    size: A4 portrait;
    margin: 14mm 12mm;
  }

  html,
  body {
    background: #ffffff !important;
    color: #111827 !important;
    font-size: 10pt !important;
    line-height: 1.5 !important;
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }

  header,
  footer,
  nav[aria-label="Report sections"],
  nav[aria-label="Report sections mobile"],
  [data-print-hide="true"],
  .print\\:hidden {
    display: none !important;
  }

  main,
  article,
  .studio-card {
    background: transparent !important;
    border: 0 !important;
    box-shadow: none !important;
    padding: 0 !important;
    margin: 0 !important;
    max-width: 100% !important;
  }

  h1,
  h2,
  h3 {
    color: #0f172a !important;
    break-after: avoid !important;
    page-break-after: avoid !important;
  }

  p,
  li,
  blockquote {
    color: #1f2937 !important;
  }

  figure,
  img,
  table,
  tr,
  blockquote,
  pre {
    break-inside: avoid !important;
    page-break-inside: avoid !important;
  }

  table {
    width: 100% !important;
    font-size: 8.5pt !important;
    border-collapse: collapse !important;
  }

  th,
  td {
    border-color: #cbd5e1 !important;
    color: #111827 !important;
  }

  img {
    max-width: 100% !important;
    height: auto !important;
  }

  .overflow-x-auto {
    overflow: visible !important;
  }
}
'''
    write_file(gcss_path, gcss_txt.rstrip() + print_css, "globals.css")
else:
    print("  [SKIP] globals.css: @media print already present")

# =============================================================================
# VERIFICATION: py_compile + npx tsc --noEmit + FastAPI smoke test
# =============================================================================
print("\n=== [VERIFY] Checking Python syntax + TypeScript + API smoke test ===")
try:
    py_compile.compile(str(api_path), doraise=True)
    print("  [OK] py_compile app/api.py passed")
except Exception as exc:
    print(f"  [ERR] py_compile failed: {exc}")
    rollback_all()
    sys.exit(1)

npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run(
        [npx, "tsc", "--noEmit"],
        cwd=str(FE),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc --noEmit failed!")
        print((tsc.stdout + tsc.stderr)[:2400])
        rollback_all()
        sys.exit(1)
else:
    print("  [WARN] npx not found — skipping tsc check")

# Optional live FastAPI TestClient verification
try:
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient
    import importlib
    import app.api as api_mod
    importlib.reload(api_mod)
    client = TestClient(api_mod.app)
    for ep in [
        "/simulation/live/spotlight",
        "/simulation/live/positions/SP1",
        "/simulation/live/dc-params/SP1",
        "/simulation/live/fixtures/SP1",
        "/simulation/live/SP1",
    ]:
        r = client.get(ep)
        info = f"keys={list(r.json().keys())}" if isinstance(r.json(), dict) else f"rows={len(r.json())}"
        print(f"  [API {r.status_code}] {ep} -> {info}")
except Exception as exc:
    print(f"  [INFO] TestClient smoke check skipped ({exc})")

print("\n=== ALL DONE — Restart FastAPI and Ctrl+Shift+R your browser! ===")