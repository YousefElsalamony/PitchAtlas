"""Study 4 - British referee lab: home disciplinary bias and empirical-Bayes shrinkage.

Sample: regular-season matches in the nine British leagues (England tiers 1-5, Scotland
tiers 1-4) with a named referee and recorded cards.  For every referee with at least
``min_matches`` matches we compute the mean home-versus-away card-point differential
(yellow = 1, red = 2), then decompose between/within-referee variance by one-way random
effects ANOVA and shrink each referee's mean toward the grand mean with the empirical
Bayes factor sigma_b^2 / (sigma_b^2 + sigma_e^2 / n_i).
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
from pitchatlas.utils import save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.research.referee")


def _eb_anova(y: np.ndarray, groups: np.ndarray) -> dict:
    """One-way random-effects ANOVA variance components and EB shrinkage weights."""
    y = np.asarray(y, dtype=float)
    df = pd.DataFrame({"y": y, "g": groups})
    agg = df.groupby("g")["y"].agg(["size", "mean", "var"]).fillna({"var": 0.0})
    k = len(agg)
    N = int(agg["size"].sum())
    grand = float(df["y"].mean())
    ssb = float((agg["size"] * (agg["mean"] - grand) ** 2).sum())
    ssw = float(((agg["size"] - 1) * agg["var"]).sum())
    dfb, dfw = k - 1, N - k
    msb = ssb / dfb if dfb > 0 else 0.0
    msw = ssw / dfw if dfw > 0 else 0.0
    n0 = (N - float((agg["size"] ** 2).sum()) / N) / dfb if dfb > 0 else 1.0
    sigma2_b = max(0.0, (msb - msw) / n0) if n0 > 0 else 0.0
    sigma2_e = msw
    icc = sigma2_b / (sigma2_b + sigma2_e) if (sigma2_b + sigma2_e) > 0 else 0.0
    rel = sigma2_b / (sigma2_b + sigma2_e / agg["size"]) if sigma2_b > 0 else pd.Series(0.0, index=agg.index)
    eb = grand + rel * (agg["mean"] - grand)
    return {
        "grand_mean": grand, "k_referees": int(k), "n_matches": N,
        "sigma2_between": float(sigma2_b), "sigma2_within": float(sigma2_e), "icc": float(icc),
        "ms_between": float(msb), "ms_within": float(msw), "n0": float(n0),
        "reliability": rel, "eb_mean": eb,
    }


def run(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    rcfg = cfg.research.get("referee", {})
    min_matches = int(rcfg.get("min_matches", 20))
    british = list(rcfg.get("british_leagues", ["E0", "E1", "E2", "E3", "EC", "SC0", "SC1", "SC2", "SC3"]))
    df = regular_matches(cfg)
    s = df[df["league_code"].isin(british) & df["referee"].notna() & df["hy"].notna() & df["ay"].notna()].copy()
    s["home_cards"] = s["hy"] + 2.0 * s["hr"].fillna(0.0)
    s["away_cards"] = s["ay"] + 2.0 * s["ar"].fillna(0.0)
    s["card_diff"] = s["home_cards"] - s["away_cards"]
    s["total_cards"] = s["home_cards"] + s["away_cards"]
    s["foul_diff"] = s["hf"] - s["af"]
    s["is_england"] = s["league_code"].str.startswith("E")
    s["sa"] = s["season_start_year"]
    log.info("study.referee.start", rows=len(s), referees=int(s["referee"].nunique()))

    g = s.groupby("referee", sort=True)
    ref = g.agg(
        n_matches=("match_id", "size"),
        n_leagues=("league_code", "nunique"),
        n_seasons=("season_start_year", "nunique"),
        first_season=("season_start_year", "min"), last_season=("season_start_year", "max"),
        mean_home_cards=("home_cards", "mean"), mean_away_cards=("away_cards", "mean"),
        mean_card_diff=("card_diff", "mean"), sd_card_diff=("card_diff", "std"),
        mean_total_cards=("total_cards", "mean"), mean_home_win=("home_win", "mean"),
        mean_home_gd=("home_gd", "mean"), mean_foul_diff=("foul_diff", "mean"),
        share_england=("is_england", "mean"),
    ).reset_index()
    # primary league = most frequent
    prim = g["league_code"].agg(lambda x: x.value_counts().index[0]).reset_index(name="primary_league")
    ref = ref.merge(prim, on="referee", how="left")
    ref["referee_country"] = np.where(ref["share_england"] >= 0.5, "England", "Scotland")
    ref = ref[ref["n_matches"] >= min_matches].reset_index(drop=True)
    ref["se_card_diff"] = ref["sd_card_diff"] / np.sqrt(ref["n_matches"])

    eb = _eb_anova(s["card_diff"].to_numpy(), s["referee"].to_numpy())
    grand, s2b, s2e = eb["grand_mean"], eb["sigma2_between"], eb["sigma2_within"]
    ref["eb_card_diff"] = grand + (s2b / (s2b + s2e / ref["n_matches"])) * (ref["mean_card_diff"] - grand)
    ref["shrinkage_reliability"] = s2b / (s2b + s2e / ref["n_matches"])
    ref["eb_shift_from_raw"] = ref["eb_card_diff"] - ref["mean_card_diff"]
    ref["z_vs_grand"] = (ref["mean_card_diff"] - grand) / (np.sqrt(s2e / ref["n_matches"]) + 1e-12)
    ref["p_vs_grand"] = 2.0 * st.norm.sf(np.abs(ref["z_vs_grand"]))
    ref["eb_rank_most_home_biased"] = ref["eb_card_diff"].rank(ascending=False, method="min").astype(int)
    ref["rank_most_home_biased"] = ref["mean_card_diff"].rank(ascending=False, method="min").astype(int)
    ref = ref.sort_values("eb_card_diff", ascending=False).reset_index(drop=True)
    write_parquet(ref, lh.path("research", "referee_lab_referees.parquet"))

    # relationship between referee card bias and home win rate (weighted by matches)
    import statsmodels.api as sm

    X = sm.add_constant(ref[["eb_card_diff"]].to_numpy(dtype=float))
    wls = sm.WLS(ref["mean_home_win"].to_numpy(dtype=float), X, weights=ref["n_matches"].to_numpy(dtype=float)).fit(cov_type="HC1")
    slope = float(wls.params[1])
    slope_p = float(wls.pvalues[1])

    # England vs Scotland referee comparison
    eng = ref[ref["referee_country"] == "England"]["eb_card_diff"].to_numpy()
    sco = ref[ref["referee_country"] == "Scotland"]["eb_card_diff"].to_numpy()
    t_stat, t_p = st.ttest_ind(eng, sco, equal_var=False) if len(eng) > 1 and len(sco) > 1 else (np.nan, np.nan)

    top = ref.head(10)[["referee", "primary_league", "referee_country", "n_matches", "mean_card_diff", "eb_card_diff",
                         "shrinkage_reliability", "mean_home_win"]].to_dict(orient="records")
    bottom = ref.tail(10).sort_values("eb_card_diff")[["referee", "primary_league", "referee_country", "n_matches",
                                                       "mean_card_diff", "eb_card_diff", "shrinkage_reliability", "mean_home_win"]].to_dict(orient="records")

    summary = {
        "generated_at": utc_now(),
        "study": "British referee lab: home disciplinary bias",
        "leagues": british,
        "min_matches": min_matches,
        "n_matches": int(len(s)),
        "n_referees_total": int(s["referee"].nunique()),
        "n_referees_analysed": int(len(ref)),
        "grand_mean_card_diff": float(grand),
        "grand_mean_home_win": float(s["home_win"].mean()),
        "grand_mean_home_gd": float(s["home_gd"].mean()),
        "variance_components": {"sigma2_between_referee": float(s2b), "sigma2_within_referee": float(s2e),
                                "icc": float(eb["icc"]), "ms_between": float(eb["ms_between"]),
                                "ms_within": float(eb["ms_within"]), "n0": float(eb["n0"])},
        "sd_referee_eb_card_diff": float(ref["eb_card_diff"].std(ddof=1)),
        "p95_minus_p05_eb_card_diff": float(ref["eb_card_diff"].quantile(0.95) - ref["eb_card_diff"].quantile(0.05)),
        "eb_card_diff_quantiles": {q: float(ref["eb_card_diff"].quantile(v)) for q, v in [("p05", 0.05), ("p25", 0.25), ("p50", 0.5), ("p75", 0.75), ("p95", 0.95)]},
        "home_win_on_eb_card_bias_wls": {"slope": slope, "std_err": float(wls.bse[1]), "p_value": slope_p,
                                          "interpretation": "association between a referee's shrunk card-point bias (home minus away) and that referee's mean home win rate, weighted by matches"},
        "england_vs_scotland": {"n_england": int(len(eng)), "n_scotland": int(len(sco)),
                                "mean_eb_england": float(eng.mean()) if len(eng) else None,
                                "mean_eb_scotland": float(sco.mean()) if len(sco) else None,
                                "welch_t": float(t_stat), "p_value": float(t_p)},
        "top10_most_home_biased": top,
        "top10_least_home_biased": bottom,
        "caveats": "Referee identifiers exist only for British leagues plus a few other top flights in the source data. Card differentials partly reflect team styles and match context; empirical-Bayes shrinkage corrects small-sample noise but not confounding by which clubs a referee handles.",
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {"referee_lab_referees.parquet": sha256_file(lh.path("research", "referee_lab_referees.parquet"))},
    }
    save_json(summary, lh.path("research", "referee_lab_summary.json"))
    log.info("study.referee.done", referees=len(ref), icc=round(eb["icc"], 4), seconds=summary["runtime_seconds"])
    return summary
