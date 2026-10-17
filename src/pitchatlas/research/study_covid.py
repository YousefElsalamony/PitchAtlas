"""Study 2 - COVID-19 spectator restrictions and home advantage: 38-league meta-analysis.

For each league the exposed window (2020-06-01 .. 2021-05-31) is compared with the two
completed seasons immediately preceding the first exposed season.  Effect sizes are
differences in mean home goal advantage (home goals minus away goals per match) with Welch
standard errors; DerSimonian-Laird random-effects pooling yields the forest table.
Sensitivity analysis excludes the three leagues flagged as ending early (F1, F2, N1).
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as st

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import Lakehouse
from pitchatlas.logging import get_logger
from pitchatlas.research.data import regular_matches
from pitchatlas.research.stats_utils import der_simonian_laird, welch_mean_diff
from pitchatlas.utils import save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.research.covid")


def _pool(eff: np.ndarray, se: np.ndarray) -> dict:
    m = der_simonian_laird(eff, np.asarray(se, dtype=float) ** 2)
    return {k: v for k, v in m.items() if k not in ("fixed_weights", "random_weights", "used_mask")}


def run(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    ccfg = cfg.research.get("covid", {})
    start = pd.Timestamp(str(ccfg.get("exposed_start", "2020-06-01")))
    end = pd.Timestamp(str(ccfg.get("exposed_end", "2021-05-31")))
    n_base = int(ccfg.get("baseline_seasons", 2))
    ended_early = set(ccfg.get("ended_early_leagues", []))
    df = regular_matches(cfg)
    meta = cfg.league_meta()
    log.info("study.covid.start", rows=len(df))

    rows = []
    for code, g in df.groupby("league_code", sort=True):
        exposed = g[(g["date"] >= start) & (g["date"] <= end)]
        pre = g[g["date"] < start]
        if len(exposed) == 0 or len(pre) == 0:
            log.warning("covid.league_skipped", league=code)
            continue
        exposed_years = sorted(exposed["season_start_year"].unique().tolist())
        base_pool = sorted(pre[pre["season_start_year"] < exposed_years[0]]["season_start_year"].unique().tolist())
        base_years = base_pool[-n_base:]
        baseline = pre[pre["season_start_year"].isin(base_years)]

        eff_g, se_g, ne, nb = welch_mean_diff(exposed["home_gd"].to_numpy(), baseline["home_gd"].to_numpy())
        eff_w, se_w, _, _ = welch_mean_diff(exposed["home_win"].to_numpy(), baseline["home_win"].to_numpy())
        eff_pts, se_pts, _, _ = welch_mean_diff(
            (exposed["home_pts"] / np.maximum(exposed["home_pts"] + exposed["away_pts"], 1.0)).to_numpy(),
            (baseline["home_pts"] / np.maximum(baseline["home_pts"] + baseline["away_pts"], 1.0)).to_numpy(),
        )
        m = meta.get(code)
        rows.append({
            "league_code": code,
            "league_name": m.name if m else code,
            "country": m.country if m else str(g["country"].iloc[0]),
            "continent": m.continent if m else str(g["continent"].iloc[0]),
            "tier": int(m.tier) if m else int(g["tier"].iloc[0]),
            "ended_early": bool(code in ended_early),
            "baseline_seasons": ",".join(str(x) for x in base_years),
            "exposed_seasons": ",".join(str(int(x)) for x in exposed_years),
            "n_baseline": int(len(baseline)),
            "n_exposed": int(len(exposed)),
            "baseline_home_goal_adv": float(baseline["home_gd"].mean()),
            "exposed_home_goal_adv": float(exposed["home_gd"].mean()),
            "effect_goals_per_match": float(eff_g),
            "se_goals": float(se_g),
            "ci_low": float(eff_g - 1.96 * se_g),
            "ci_high": float(eff_g + 1.96 * se_g),
            "z_goals": float(eff_g / se_g) if se_g and np.isfinite(se_g) else np.nan,
            "p_value": float(2.0 * st.norm.sf(abs(eff_g / se_g))) if se_g and np.isfinite(se_g) else np.nan,
            "baseline_home_win": float(baseline["home_win"].mean()),
            "exposed_home_win": float(exposed["home_win"].mean()),
            "effect_home_win": float(eff_w),
            "se_home_win": float(se_w),
            "baseline_home_pts_share": float((baseline["home_pts"] / np.maximum(baseline["home_pts"] + baseline["away_pts"], 1.0)).mean()),
            "exposed_home_pts_share": float((exposed["home_pts"] / np.maximum(exposed["home_pts"] + exposed["away_pts"], 1.0)).mean()),
            "effect_home_pts_share": float(eff_pts),
            "se_home_pts_share": float(se_pts),
        })
    forest = pd.DataFrame(rows)
    pooled = _pool(forest["effect_goals_per_match"].to_numpy(), forest["se_goals"].to_numpy())
    pooled_win = _pool(forest["effect_home_win"].to_numpy(), forest["se_home_win"].to_numpy())
    pooled_pts = _pool(forest["effect_home_pts_share"].to_numpy(), forest["se_home_pts_share"].to_numpy())
    # per-row inverse-variance random weights (same ordering as pooled)
    w = 1.0 / (forest["se_goals"].to_numpy() ** 2 + pooled.get("tau2", 0.0))
    forest["random_weight_pct"] = 100.0 * w / w.sum()
    wf = 1.0 / (forest["se_goals"].to_numpy() ** 2)
    forest["fixed_weight_pct"] = 100.0 * wf / wf.sum()
    forest = forest.sort_values("effect_goals_per_match").reset_index(drop=True)
    write_parquet(forest, lh.path("research", "covid_forest.parquet"))

    excl = forest[~forest["ended_early"]]
    pooled_excl = _pool(excl["effect_goals_per_match"].to_numpy(), excl["se_goals"].to_numpy())
    pooled_only_early = _pool(forest[forest["ended_early"]]["effect_goals_per_match"].to_numpy(),
                              forest[forest["ended_early"]]["se_goals"].to_numpy()) if forest["ended_early"].any() else None

    # Meta-regression style split: top tiers vs lower tiers (effects only, descriptive)
    top = forest[forest["tier"] == 1]
    lower = forest[forest["tier"] > 1]
    pooled_top = _pool(top["effect_goals_per_match"].to_numpy(), top["se_goals"].to_numpy()) if len(top) else None
    pooled_lower = _pool(lower["effect_goals_per_match"].to_numpy(), lower["se_goals"].to_numpy()) if len(lower) else None

    summary = {
        "generated_at": utc_now(),
        "study": "COVID-19 and home advantage: 38-league meta-analysis",
        "exposed_window": [str(start.date()), str(end.date())],
        "baseline_seasons": n_base,
        "n_leagues": int(len(forest)),
        "n_matches_exposed": int(forest["n_exposed"].sum()),
        "n_matches_baseline": int(forest["n_baseline"].sum()),
        "pooled_goals": pooled,
        "pooled_home_win": pooled_win,
        "pooled_home_pts_share": pooled_pts,
        "sensitivity_excluding_ended_early": {"leagues_excluded": sorted(ended_early), "pooled": pooled_excl},
        "ended_early_subgroup_pooled": pooled_only_early,
        "top_tier_pooled": pooled_top,
        "lower_tier_pooled": pooled_lower,
        "n_leagues_negative_goal_effect": int((forest["effect_goals_per_match"] < 0).sum()),
        "mean_unweighted_effect_goals": float(forest["effect_goals_per_match"].mean()),
        "median_unweighted_effect_goals": float(forest["effect_goals_per_match"].median()),
        "largest_decline": forest.sort_values("effect_goals_per_match").head(5)[
            ["league_code", "league_name", "effect_goals_per_match", "se_goals"]].to_dict(orient="records"),
        "largest_increase": forest.sort_values("effect_goals_per_match", ascending=False).head(5)[
            ["league_code", "league_name", "effect_goals_per_match", "se_goals"]].to_dict(orient="records"),
        "caveats": "Exposed matches span behind-closed-doors and partially attended fixtures; no individual attendance data exist in the source. Baseline seasons are the two completed seasons immediately before the first exposed season. Effects are observational differences, not randomised, and several leagues had shortened or disrupted formats.",
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {"covid_forest.parquet": sha256_file(lh.path("research", "covid_forest.parquet"))},
    }
    save_json(summary, lh.path("research", "covid_summary.json"))
    log.info("study.covid.done", k=len(forest), pooled=round(pooled["pooled"], 4), i2=round(pooled["I2_percent"], 1),
             seconds=summary["runtime_seconds"])
    return summary
