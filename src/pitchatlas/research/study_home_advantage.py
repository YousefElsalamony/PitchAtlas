"""Study 1 - Home Advantage over 31 years (1995/96-2025/26, 38 leagues).

Descriptive season panel + fixed-effects trend regressions (league FE, clustered by
league-season) + league-specific trends pooled with DerSimonian-Laird random-effects
meta-analysis.
"""

from __future__ import annotations

import time
from typing import Any

import pandas as pd
import statsmodels.api as sm

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import Lakehouse
from pitchatlas.logging import get_logger
from pitchatlas.research.data import regular_matches
from pitchatlas.research.stats_utils import der_simonian_laird, ols_cluster, ols_hac
from pitchatlas.utils import save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.research.home_advantage")


def run(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    df = regular_matches(cfg)
    log.info("study.home_advantage.start", rows=len(df))

    # ---------------- season panel ----------------
    def _agg(g: pd.DataFrame) -> pd.Series:
        return pd.Series({
            "n_matches": int(len(g)),
            "n_leagues": int(g["league_code"].nunique()),
            "home_win_pct": float(g["home_win"].mean()),
            "draw_pct": float(g["draw"].mean()),
            "away_win_pct": float(g["away_win"].mean()),
            "home_pts_share": float(g["home_pts"].sum() / (g["home_pts"].sum() + g["away_pts"].sum())),
            "avg_goals": float(g["goals_total"].mean()),
            "home_goals_avg": float(g["fthg"].mean()),
            "away_goals_avg": float(g["ftag"].mean()),
            "home_goal_advantage": float(g["home_gd"].mean()),
        })

    season = df.groupby("season_start_year", sort=True).apply(_agg, include_groups=False).reset_index()
    labels = df.groupby("season_start_year")["season_label"].first().reset_index()
    season = season.merge(labels, on="season_start_year", how="left")
    season = season[["season_start_year", "season_label"] + [c for c in season.columns if c not in ("season_start_year", "season_label")]]
    write_parquet(season, lh.path("research", "home_advantage_season.parquet"))

    # ---------------- season-level trend with HAC SEs ----------------
    trend_rows = []
    yr = (season["season_start_year"] - season["season_start_year"].min()).to_numpy(dtype=float)
    X = pd.DataFrame({"trend_per_season": yr})
    for outcome in ["home_goal_advantage", "home_pts_share", "home_win_pct", "draw_pct", "avg_goals"]:
        tab = ols_hac(season[outcome].to_numpy(dtype=float), X, maxlags=3)
        tab.insert(0, "outcome", outcome)
        tab.insert(1, "level", "season")
        trend_rows.append(tab)
    season_trends = pd.concat(trend_rows, ignore_index=True)

    # ---------------- match-level league-FE trend (cluster by league-season) ----------------
    d = df.copy()
    d["trend"] = (d["season_start_year"] - d["season_start_year"].min()).astype(float)
    d["post_covid"] = (d["season_start_year"] >= 2020).astype(float)
    d["league_season"] = d["league_code"].astype(str) + "_" + d["season_start_year"].astype(str)
    match_rows = []
    for outcome in ["home_gd", "home_win", "goals_total"]:
        X = pd.concat([
            d[["trend", "post_covid"]].reset_index(drop=True),
            pd.get_dummies(d["league_code"], prefix="league", drop_first=True, dtype=float).reset_index(drop=True),
        ], axis=1)
        tab = ols_cluster(d[outcome].to_numpy(dtype=float), X, cluster=d["league_season"].to_numpy())
        tab = tab[tab["term"].isin(["trend", "post_covid"])].copy()
        tab.insert(0, "outcome", outcome)
        tab.insert(1, "model", "match_level_league_FE_cluster_league_season")
        match_rows.append(tab)
    match_trends = pd.concat(match_rows, ignore_index=True)

    # ---------------- league-specific trends + DL meta-analysis ----------------
    league_rows = []
    for code, g in df.groupby("league_code", sort=True):
        s = g.groupby("season_start_year").agg(home_goal_advantage=("home_gd", "mean"), n=("home_gd", "size")).reset_index()
        if len(s) < 8:
            continue
        Xl = sm.add_constant((s["season_start_year"] - s["season_start_year"].mean()).to_numpy(dtype=float))
        res = sm.OLS(s["home_goal_advantage"].to_numpy(dtype=float), Xl).fit(cov_type="HC1")
        slope = float(res.params[1])  # per season
        se = float(res.bse[1])
        league_rows.append({
            "league_code": code, "country": g["country"].iloc[0], "tier": int(g["tier"].iloc[0]),
            "n_seasons": int(len(s)), "first_season": int(s["season_start_year"].min()), "last_season": int(s["season_start_year"].max()),
            "mean_home_goal_advantage": float(s["home_goal_advantage"].mean()),
            "slope_per_decade": slope * 10.0, "se_per_decade": se * 10.0,
            "ci_low": (slope - 1.96 * se) * 10.0, "ci_high": (slope + 1.96 * se) * 10.0,
            "p_value": float(res.pvalues[1]),
        })
    lt = pd.DataFrame(league_rows).sort_values("slope_per_decade").reset_index(drop=True)
    meta = der_simonian_laird(lt["slope_per_decade"].to_numpy(), (lt["se_per_decade"].to_numpy()) ** 2)
    lt["random_weight_pct"] = meta["random_weight_pct"]
    lt["dl_pooled_slope_per_decade"] = meta["pooled"]
    lt["q_value_fdr"] = None
    from pitchatlas.research.stats_utils import bh_fdr
    lt["q_value_fdr"] = bh_fdr(lt["p_value"].to_numpy())
    lt["sig_fdr_05"] = lt["q_value_fdr"] < 0.05
    write_parquet(lt, lh.path("research", "home_advantage_league_trends.parquet"))
    write_parquet(pd.concat([season_trends, match_trends], ignore_index=True), lh.path("research", "home_advantage_trends.parquet"))

    first10 = season.head(10)["home_goal_advantage"].mean()
    last10 = season.tail(10)["home_goal_advantage"].mean()
    first = season.iloc[0]
    last = season.iloc[-1]
    peak = season.loc[season["home_goal_advantage"].idxmax()]
    trough = season.loc[season["home_goal_advantage"].idxmin()]

    def _coef(tab: pd.DataFrame, outcome: str, term: str) -> dict:
        r = tab[(tab["outcome"] == outcome) & (tab["term"] == term)].iloc[0]
        return {"coef": float(r["coef"]), "std_err": float(r["std_err"]), "p_value": float(r["p_value"]),
                "ci_low": float(r["ci_low"]), "ci_high": float(r["ci_high"])}

    summary = {
        "generated_at": utc_now(),
        "study": "Home Advantage over 31 years",
        "n_matches": int(len(df)),
        "n_seasons": int(season.shape[0]),
        "n_leagues": int(df["league_code"].nunique()),
        "season_range": [int(season["season_start_year"].min()), int(season["season_start_year"].max())],
        "first_season": {"season": str(first["season_label"]), "home_win_pct": float(first["home_win_pct"]),
                         "home_goal_advantage": float(first["home_goal_advantage"]), "home_pts_share": float(first["home_pts_share"])},
        "last_season": {"season": str(last["season_label"]), "home_win_pct": float(last["home_win_pct"]),
                        "home_goal_advantage": float(last["home_goal_advantage"]), "home_pts_share": float(last["home_pts_share"])},
        "peak_home_goal_advantage": {"season": str(peak["season_label"]), "value": float(peak["home_goal_advantage"])},
        "trough_home_goal_advantage": {"season": str(trough["season_label"]), "value": float(trough["home_goal_advantage"])},
        "first10_mean_home_goal_advantage": float(first10),
        "last10_mean_home_goal_advantage": float(last10),
        "season_trends": season_trends.to_dict(orient="records"),
        "match_level_trends": match_trends.to_dict(orient="records"),
        "season_home_goal_advantage_trend": _coef(season_trends, "home_goal_advantage", "trend_per_season"),
        "season_home_pts_share_trend": _coef(season_trends, "home_pts_share", "trend_per_season"),
        "match_fe_trend_home_gd": _coef(match_trends, "home_gd", "trend"),
        "match_fe_post_covid_home_gd": _coef(match_trends, "home_gd", "post_covid"),
        "league_slope_meta": {k: v for k, v in meta.items() if k not in ("fixed_weights", "random_weights", "used_mask")},
        "n_leagues_negative_slope": int((lt["slope_per_decade"] < 0).sum()),
        "n_leagues_trend_sig_fdr_05": int(lt["sig_fdr_05"].sum()),
        "caveats": "Observational league data; trend regressions condition on league fixed effects only and cannot separate rule, schedule, travel, crowd or tactical mechanisms. 2025/26 is the last complete season in the local data; 2026/27 partial live rows are excluded.",
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {
            "season.parquet": sha256_file(lh.path("research", "home_advantage_season.parquet")),
            "league_trends.parquet": sha256_file(lh.path("research", "home_advantage_league_trends.parquet")),
        },
    }
    save_json(summary, lh.path("research", "home_advantage_summary.json"))
    log.info("study.home_advantage.done", seconds=summary["runtime_seconds"],
             trend_goal_adv=round(summary["season_home_goal_advantage_trend"]["coef"], 5))
    return summary
