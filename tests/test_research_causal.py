"""Five causal sports-science studies: home advantage, COVID, rules, referees, promotion."""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from scipy import stats as st

from pitchatlas.ingest.contracts import find_forbidden_columns, forbidden_pattern
from pitchatlas.research.stats_utils import (
    bh_fdr,
    demean_by_group,
    der_simonian_laird,
    fe_did,
    ols_cluster,
    ols_hac,
    welch_mean_diff,
)
from pitchatlas.research.study_referee import _eb_anova

Z_975 = 1.959963984540054
RESEARCH_PARQUETS = [
    "covid_forest.parquet",
    "five_subs_did.parquet",
    "five_subs_event_study.parquet",
    "home_advantage_league_trends.parquet",
    "home_advantage_season.parquet",
    "home_advantage_trends.parquet",
    "promotion_by_target_league.parquet",
    "promotion_event_coefficients.parquet",
    "promotion_event_records.parquet",
    "promotion_event_study.parquet",
    "promotion_event_study_by_tier.parquet",
    "referee_lab_referees.parquet",
    "var_adoption_did.parquet",
    "var_event_study.parquet",
]
SUMMARY_FILES = {
    "home_advantage": "home_advantage_summary.json",
    "covid": "covid_summary.json",
    "rules": "rules_summary.json",
    "referee": "referee_lab_summary.json",
    "promotion": "promotion_summary.json",
}
SHA_TARGETS = {
    "home_advantage": {
        "season.parquet": "home_advantage_season.parquet",
        "league_trends.parquet": "home_advantage_league_trends.parquet",
    },
    "covid": {"covid_forest.parquet": "covid_forest.parquet"},
    "rules": {
        "var_adoption_did.parquet": "var_adoption_did.parquet",
        "five_subs_did.parquet": "five_subs_did.parquet",
        "five_subs_event_study.parquet": "five_subs_event_study.parquet",
    },
    "referee": {"referee_lab_referees.parquet": "referee_lab_referees.parquet"},
    "promotion": {
        "promotion_event_records.parquet": "promotion_event_records.parquet",
        "promotion_event_study.parquet": "promotion_event_study.parquet",
    },
}
NESTED_KEYS = {
    "home_advantage": [
        "n_matches", "n_seasons", "n_leagues", "first_season", "last_season",
        "season_home_goal_advantage_trend", "match_fe_trend_home_gd", "league_slope_meta",
        "n_leagues_negative_slope", "n_leagues_trend_sig_fdr_05",
    ],
    "covid": [
        "n_leagues", "pooled_goals", "pooled_home_win", "pooled_home_pts_share",
        "sensitivity_excluding_ended_early", "n_leagues_negative_goal_effect",
        "n_matches_exposed", "n_matches_baseline",
    ],
    "rules": [
        "var_adoption_years", "var_results", "five_subs_start", "five_subs_results",
        "var_sample_matches", "five_subs_sample_matches",
    ],
    "referee": [
        "n_matches", "n_referees_analysed", "grand_mean_card_diff", "variance_components",
        "p95_minus_p05_eb_card_diff", "home_win_on_eb_card_bias_wls", "england_vs_scotland",
    ],
    "promotion": [
        "n_promotion_events", "n_events_with_data", "pre_to_first_paired", "survival",
        "event_study", "event_regression",
    ],
}


def _rp(cfg, name: str) -> pd.DataFrame:
    return pd.read_parquet(cfg.artifact("research", name))


def _records_equal(left: list[dict], right: list[dict]) -> bool:
    if len(left) != len(right):
        return False
    for a, b in zip(left, right):
        if set(a) != set(b):
            return False
        for key in a:
            va, vb = a[key], b[key]
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                if isinstance(va, bool) or isinstance(vb, bool):
                    if bool(va) != bool(vb):
                        return False
                elif (isinstance(va, float) and math.isnan(va)) and (isinstance(vb, float) and math.isnan(vb)):
                    continue
                elif not np.isclose(va, vb, rtol=1e-12, atol=1e-15):
                    return False
            elif va != vb and not ((va is None and pd.isna(vb)) or (vb is None and pd.isna(va))):
                return False
    return True


def test_research_manifest_hashes_and_nested_summaries(cfg, json_loader):
    research_dir = cfg.artifact("research", "")
    summary = json_loader("research/research_summary.json")
    assert summary["studies"] == 5
    assert set(summary) == {
        "generated_at", "studies", "home_advantage", "covid", "rules", "referee", "promotion",
        "runtime_seconds", "sources",
    }
    assert set(summary["sources"]) == set(SUMMARY_FILES.values())

    for name, filename in SUMMARY_FILES.items():
        path = research_dir / filename
        assert hashlib.sha256(path.read_bytes()).hexdigest() == summary["sources"][filename]
        full = json.loads(path.read_text(encoding="utf-8"))
        assert full["study"]
        assert full["runtime_seconds"] > 0
        assert isinstance(full["caveats"], str) and len(full["caveats"]) > 40
        assert full["sha256"]
        for key, parquet_name in SHA_TARGETS[name].items():
            digest = hashlib.sha256((research_dir / parquet_name).read_bytes()).hexdigest()
            assert full["sha256"][key] == digest
        for key in NESTED_KEYS[name]:
            assert summary[name][key] == full[key], f"{name}.{key}"
        if name == "referee":
            # The compact summary keeps only the three most/least biased officials.
            assert summary["referee"]["top3_most_home_biased"] == full["top10_most_home_biased"][:3]
            least = sorted(full["top10_least_home_biased"], key=lambda rec: rec["eb_card_diff"])
            assert summary["referee"]["top3_least_home_biased"] == least[:3]
            assert full["top10_least_home_biased"] == least


def test_home_advantage_season_panel_reconciles_with_silver(cfg, json_loader, silver):
    season = _rp(cfg, "home_advantage_season.parquet")
    summary = json_loader("research/home_advantage_summary.json")
    assert season.shape == (32, 12)
    assert season.columns.tolist() == [
        "season_start_year", "season_label", "n_matches", "n_leagues", "home_win_pct",
        "draw_pct", "away_win_pct", "home_pts_share", "avg_goals", "home_goals_avg",
        "away_goals_avg", "home_goal_advantage",
    ]
    assert season["season_start_year"].tolist() == list(range(1995, 2027))
    assert season["season_label"].iloc[0] == "1995/96"
    assert season["season_label"].iloc[-1] == "2026"
    assert season["season_label"].is_unique
    assert int(season["n_matches"].sum()) == 294720
    assert int(season.iloc[0]["n_matches"]) == 5686 and int(season.iloc[0]["n_leagues"]) == 16
    assert int(season.iloc[-1]["n_matches"]) == 2476 and int(season.iloc[-1]["n_leagues"]) == 8

    np.testing.assert_allclose(
        season["home_win_pct"] + season["draw_pct"] + season["away_win_pct"], 1.0, atol=1e-12, rtol=0
    )
    np.testing.assert_allclose(
        season["home_goal_advantage"], season["home_goals_avg"] - season["away_goals_avg"], atol=1e-12, rtol=0
    )
    np.testing.assert_allclose(season["avg_goals"], season["home_goals_avg"] + season["away_goals_avg"],
                               atol=1e-12, rtol=0)
    assert season["home_pts_share"].between(0.5, 0.7).all()

    assert summary["n_matches"] == 294720
    assert summary["n_seasons"] == 32
    assert summary["n_leagues"] == 38
    assert summary["season_range"] == [1995, 2026]
    first, last = season.iloc[0], season.iloc[-1]
    assert summary["first_season"] == {
        "season": "1995/96", "home_win_pct": float(first["home_win_pct"]),
        "home_goal_advantage": float(first["home_goal_advantage"]),
        "home_pts_share": float(first["home_pts_share"]),
    }
    assert summary["last_season"] == {
        "season": "2026", "home_win_pct": float(last["home_win_pct"]),
        "home_goal_advantage": float(last["home_goal_advantage"]),
        "home_pts_share": float(last["home_pts_share"]),
    }
    assert summary["peak_home_goal_advantage"] == {
        "season": "1996/97", "value": pytest.approx(0.4970894607843137)
    }
    assert summary["trough_home_goal_advantage"] == {
        "season": "2020", "value": pytest.approx(0.20075690899489526)
    }
    assert summary["first10_mean_home_goal_advantage"] == pytest.approx(0.4450470847921165)
    assert summary["last10_mean_home_goal_advantage"] == pytest.approx(0.30221292367824)
    assert summary["first10_mean_home_goal_advantage"] == pytest.approx(
        float(season.head(10)["home_goal_advantage"].mean())
    )
    assert summary["last10_mean_home_goal_advantage"] == pytest.approx(
        float(season.tail(10)["home_goal_advantage"].mean())
    )

    # Rebuild the season panel from the Silver match table.
    reg = silver.loc[~silver["is_partial_season"] & ~silver["is_playoff_match"]].copy()
    assert len(reg) == 294720
    reg["home_win"] = (reg["ftr"] == "H").astype(float)
    reg["draw"] = (reg["ftr"] == "D").astype(float)
    reg["away_win"] = (reg["ftr"] == "A").astype(float)
    reg["home_gd"] = reg["fthg"] - reg["ftag"]
    reg["home_pts"] = np.where(reg["ftr"] == "H", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))
    reg["away_pts"] = np.where(reg["ftr"] == "A", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))
    grouped = reg.groupby("season_start_year", sort=True)
    calc = pd.DataFrame({
        "n_matches": grouped.size(),
        "n_leagues": grouped["league_code"].nunique(),
        "home_win_pct": grouped["home_win"].mean(),
        "draw_pct": grouped["draw"].mean(),
        "away_win_pct": grouped["away_win"].mean(),
        "home_pts_share": grouped.apply(
            lambda g: g["home_pts"].sum() / (g["home_pts"].sum() + g["away_pts"].sum()), include_groups=False
        ),
        "avg_goals": grouped.apply(lambda g: (g["fthg"] + g["ftag"]).mean(), include_groups=False),
        "home_goals_avg": grouped["fthg"].mean(),
        "away_goals_avg": grouped["ftag"].mean(),
        "home_goal_advantage": grouped["home_gd"].mean(),
    }).reset_index()
    merged = season.merge(calc, on="season_start_year", suffixes=("", "_calc"), validate="one_to_one")
    assert len(merged) == 32
    for column in [
        "n_matches", "n_leagues", "home_win_pct", "draw_pct", "away_win_pct", "home_pts_share",
        "avg_goals", "home_goals_avg", "away_goals_avg", "home_goal_advantage",
    ]:
        np.testing.assert_allclose(merged[column], merged[column + "_calc"], atol=1e-12, rtol=1e-12)


def test_home_advantage_trends_and_clustered_regressions(cfg, json_loader, silver):
    trends = _rp(cfg, "home_advantage_trends.parquet")
    season = _rp(cfg, "home_advantage_season.parquet")
    summary = json_loader("research/home_advantage_summary.json")
    assert trends.shape == (16, 11)
    assert trends.columns.tolist() == [
        "outcome", "level", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high",
        "n_obs", "model",
    ]
    season_rows = trends[trends["level"] == "season"].reset_index(drop=True)
    match_rows = trends[trends["level"].isna()].reset_index(drop=True)
    assert len(season_rows) == 10 and len(match_rows) == 6
    assert set(season_rows["outcome"]) == {
        "home_goal_advantage", "home_pts_share", "home_win_pct", "draw_pct", "avg_goals"
    }
    assert set(season_rows["term"]) == {"const", "trend_per_season"}
    assert set(season_rows["n_obs"]) == {32}
    assert season_rows["model"].isna().all()
    assert set(match_rows["outcome"]) == {"home_gd", "home_win", "goals_total"}
    assert set(match_rows["term"]) == {"trend", "post_covid"}
    assert set(match_rows["n_obs"]) == {294720}
    assert match_rows["model"].eq("match_level_league_FE_cluster_league_season").all()
    assert len(season_rows) + len(match_rows) == 16
    shared_season = [c for c in season_rows.columns if c != "model"]
    shared_match = [c for c in match_rows.columns if c != "level"]
    assert _records_equal(summary["season_trends"], season_rows[shared_season].to_dict("records"))
    assert _records_equal(summary["match_level_trends"], match_rows[shared_match].to_dict("records"))

    year = season["season_start_year"].to_numpy(dtype=float)
    x = year - year.min()
    for outcome in ["home_goal_advantage", "home_pts_share", "home_win_pct", "draw_pct", "avg_goals"]:
        y = season[outcome].to_numpy(dtype=float)
        res = sm.OLS(y, sm.add_constant(x)).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        rows = season_rows[season_rows["outcome"] == outcome].set_index("term")
        assert rows.loc["trend_per_season", "coef"] == pytest.approx(float(res.params[1]), abs=1e-12)
        assert rows.loc["trend_per_season", "std_err"] == pytest.approx(float(res.bse[1]), abs=1e-12)
        assert rows.loc["trend_per_season", "p_value"] == pytest.approx(float(res.pvalues[1]), abs=1e-12)
        ci = np.asarray(res.conf_int())[1]
        assert rows.loc["trend_per_season", "ci_low"] == pytest.approx(float(ci[0]), abs=1e-12)
        assert rows.loc["trend_per_season", "ci_high"] == pytest.approx(float(ci[1]), abs=1e-12)
        assert rows.loc["const", "coef"] == pytest.approx(float(res.params[0]), abs=1e-12)

    # Recompute the league-FE clustered match-level regression for home goal difference.
    reg = silver.loc[~silver["is_partial_season"] & ~silver["is_playoff_match"]].copy()
    d = pd.DataFrame({
        "home_gd": (reg["fthg"] - reg["ftag"]).to_numpy(dtype=float),
        "league_code": reg["league_code"].astype(str).to_numpy(),
        "season_start_year": reg["season_start_year"].to_numpy(dtype=int),
    })
    d["trend"] = (d["season_start_year"] - d["season_start_year"].min()).astype(float)
    d["post_covid"] = (d["season_start_year"] >= 2020).astype(float)
    d["league_season"] = d["league_code"] + "_" + d["season_start_year"].astype(str)
    X = pd.concat([
        d[["trend", "post_covid"]].reset_index(drop=True),
        pd.get_dummies(d["league_code"], prefix="league", drop_first=True, dtype=float).reset_index(drop=True),
    ], axis=1)
    tab = ols_cluster(d["home_gd"].to_numpy(), X, cluster=d["league_season"].to_numpy())
    tab = tab[tab["term"].isin(["trend", "post_covid"])].set_index("term")
    for term in ["trend", "post_covid"]:
        row = match_rows[(match_rows["outcome"] == "home_gd") & (match_rows["term"] == term)].iloc[0]
        assert row["coef"] == pytest.approx(float(tab.loc[term, "coef"]), abs=1e-10)
        assert row["std_err"] == pytest.approx(float(tab.loc[term, "std_err"]), abs=1e-10)
        assert row["p_value"] == pytest.approx(float(tab.loc[term, "p_value"]), abs=1e-10)
        assert int(row["n_obs"]) == 294720

    trend_summary = summary["season_home_goal_advantage_trend"]
    assert trend_summary["coef"] == pytest.approx(-0.006190674311143661)
    assert trend_summary["std_err"] == pytest.approx(0.0009573312530761475)
    assert trend_summary["p_value"] == pytest.approx(1.0023525555395035e-10)
    assert trend_summary["ci_low"] == pytest.approx(-0.00806700908844751)
    assert trend_summary["ci_high"] == pytest.approx(-0.004314339533839813)
    assert summary["season_home_pts_share_trend"]["coef"] == pytest.approx(-0.0016773107992965278)
    assert summary["season_home_pts_share_trend"]["p_value"] == pytest.approx(3.0161363595277464e-14)
    match_summary = summary["match_fe_trend_home_gd"]
    assert match_summary["coef"] == pytest.approx(-0.006899281841421323)
    assert match_summary["std_err"] == pytest.approx(0.0005527394469767042)
    assert match_summary["p_value"] == pytest.approx(9.363086879729581e-36)
    post_covid = summary["match_fe_post_covid_home_gd"]
    assert post_covid["coef"] == pytest.approx(-0.005966591570521737)
    assert post_covid["std_err"] == pytest.approx(0.01037930478711717)
    assert post_covid["p_value"] == pytest.approx(0.5653896060143293)


def test_home_advantage_league_meta_analysis_and_fdr(cfg, json_loader, silver):
    lt = _rp(cfg, "home_advantage_league_trends.parquet")
    summary = json_loader("research/home_advantage_summary.json")
    meta = summary["league_slope_meta"]
    assert lt.shape == (38, 16)
    assert lt.columns.tolist() == [
        "league_code", "country", "tier", "n_seasons", "first_season", "last_season",
        "mean_home_goal_advantage", "slope_per_decade", "se_per_decade", "ci_low", "ci_high",
        "p_value", "random_weight_pct", "dl_pooled_slope_per_decade", "q_value_fdr", "sig_fdr_05",
    ]
    assert lt["league_code"].nunique() == 38
    assert lt["country"].nunique() == 27
    assert lt["tier"].between(1, 5).all()
    assert lt["n_seasons"].between(13, 31).all()
    assert int(lt["first_season"].min()) == 1995 and int(lt["last_season"].max()) == 2026
    assert (lt["first_season"] <= lt["last_season"]).all()
    assert (lt["se_per_decade"] > 0).all()
    assert lt["dl_pooled_slope_per_decade"].nunique() == 1
    assert lt["dl_pooled_slope_per_decade"].iloc[0] == pytest.approx(meta["pooled"])
    assert float(np.abs(lt["slope_per_decade"] / lt["slope_per_decade"].abs().sum()).sum()) <= 1.0000001

    recomputed = der_simonian_laird(lt["slope_per_decade"].to_numpy(), lt["se_per_decade"].to_numpy() ** 2)
    assert meta["k"] == recomputed["k"] == 38
    assert meta["n_used"] == recomputed["n_used"] == 38
    assert meta["Q_df"] == recomputed["Q_df"] == 37
    for key in [
        "pooled", "se", "ci_low", "ci_high", "z", "p_value", "Q", "Q_p_value", "I2_percent",
        "tau2", "fixed_pooled",
    ]:
        assert meta[key] == pytest.approx(recomputed[key], rel=1e-12, abs=1e-15), key
    np.testing.assert_allclose(meta["random_weight_pct"], recomputed["random_weight_pct"], rtol=1e-12, atol=1e-12)
    assert meta["pooled"] == pytest.approx(-0.05662512317595437)
    assert meta["se"] == pytest.approx(0.009106596154163952)
    assert meta["ci_low"] == pytest.approx(-0.07447372365986668)
    assert meta["ci_high"] == pytest.approx(-0.038776522692042056)
    assert meta["z"] == pytest.approx(-6.21803385341325)
    assert meta["p_value"] == pytest.approx(5.034229633715373e-10)
    assert meta["Q"] == pytest.approx(187.82522030907097)
    assert meta["Q_p_value"] == pytest.approx(4.462206605411423e-22)
    assert meta["I2_percent"] == pytest.approx(80.30083503210294)
    assert meta["tau2"] == pytest.approx(0.0021588522438229342)
    assert meta["fixed_pooled"] == pytest.approx(-0.06254675566273948)
    np.testing.assert_allclose(lt["random_weight_pct"], meta["random_weight_pct"], rtol=1e-12, atol=1e-12)
    assert lt["random_weight_pct"].sum() == pytest.approx(100.0, abs=1e-9)

    # Per-league confidence intervals, p-values and Benjamini-Hochberg FDR flags.
    np.testing.assert_allclose(
        lt["ci_low"], lt["slope_per_decade"] - 1.96 * lt["se_per_decade"], rtol=0, atol=1e-12
    )
    np.testing.assert_allclose(
        lt["ci_high"], lt["slope_per_decade"] + 1.96 * lt["se_per_decade"], rtol=0, atol=1e-12
    )
    p_calc = 2.0 * st.norm.sf(np.abs(lt["slope_per_decade"] / lt["se_per_decade"]))
    np.testing.assert_allclose(lt["p_value"], p_calc, rtol=1e-12, atol=1e-15)
    q_calc = bh_fdr(lt["p_value"].to_numpy())
    np.testing.assert_allclose(lt["q_value_fdr"], q_calc, rtol=1e-12, atol=1e-15)
    assert (lt["sig_fdr_05"] == (lt["q_value_fdr"] < 0.05)).all()
    assert int(lt["sig_fdr_05"].sum()) == int(summary["n_leagues_trend_sig_fdr_05"]) == 18
    assert int((lt["slope_per_decade"] < 0).sum()) == int(summary["n_leagues_negative_slope"]) == 30
    assert not lt["sig_fdr_05"].iloc[-1]

    # Recompute one league trend (E0) from Silver with HC1 covariance.
    reg = silver.loc[~silver["is_partial_season"] & ~silver["is_playoff_match"]].copy()
    e0 = reg[reg["league_code"] == "E0"].copy()
    e0["home_gd"] = e0["fthg"] - e0["ftag"]
    s = e0.groupby("season_start_year").agg(home_goal_advantage=("home_gd", "mean")).reset_index()
    x = (s["season_start_year"] - s["season_start_year"].mean()).to_numpy(dtype=float)
    res = sm.OLS(s["home_goal_advantage"].to_numpy(), sm.add_constant(x)).fit(cov_type="HC1")
    row = lt[lt["league_code"] == "E0"].iloc[0]
    assert int(row["n_seasons"]) == len(s)
    assert int(row["first_season"]) == int(s["season_start_year"].min())
    assert int(row["last_season"]) == int(s["season_start_year"].max())
    assert row["mean_home_goal_advantage"] == pytest.approx(float(s["home_goal_advantage"].mean()), abs=1e-12)
    assert row["slope_per_decade"] == pytest.approx(float(res.params[1]) * 10.0, abs=1e-10)
    assert row["se_per_decade"] == pytest.approx(float(res.bse[1]) * 10.0, abs=1e-10)
    assert row["p_value"] == pytest.approx(float(res.pvalues[1]), abs=1e-12)


def test_covid_forest_identities_and_meta_analysis(cfg, json_loader):
    forest = _rp(cfg, "covid_forest.parquet")
    summary = json_loader("research/covid_summary.json")
    ccfg = cfg.research["covid"]
    assert forest.shape == (38, 28)
    assert forest.columns.tolist() == [
        "league_code", "league_name", "country", "continent", "tier", "ended_early",
        "baseline_seasons", "exposed_seasons", "n_baseline", "n_exposed", "baseline_home_goal_adv",
        "exposed_home_goal_adv", "effect_goals_per_match", "se_goals", "ci_low", "ci_high",
        "z_goals", "p_value", "baseline_home_win", "exposed_home_win", "effect_home_win",
        "se_home_win", "baseline_home_pts_share", "exposed_home_pts_share", "effect_home_pts_share",
        "se_home_pts_share", "random_weight_pct", "fixed_weight_pct",
    ]
    assert forest["league_code"].nunique() == 38
    assert forest["effect_goals_per_match"].is_monotonic_increasing
    assert summary["exposed_window"] == ["2020-06-01", "2021-05-31"]
    assert summary["exposed_window"] == [ccfg["exposed_start"], ccfg["exposed_end"]]
    assert summary["baseline_seasons"] == ccfg["baseline_seasons"] == 2
    assert set(forest.loc[forest["ended_early"], "league_code"]) == set(ccfg["ended_early_leagues"])
    assert int(forest["ended_early"].sum()) == 3
    assert forest["continent"].value_counts().to_dict() == {
        "Europe": 32, "Asia": 2, "South America": 2, "North America": 2,
    }
    assert int((forest["tier"] == 1).sum()) == 27
    assert int((forest["tier"] > 1).sum()) == 11
    assert forest["se_goals"].gt(0).all() and forest["se_home_win"].gt(0).all()
    assert forest["se_home_pts_share"].gt(0).all()

    np.testing.assert_allclose(
        forest["effect_goals_per_match"], forest["exposed_home_goal_adv"] - forest["baseline_home_goal_adv"],
        atol=1e-12, rtol=0,
    )
    np.testing.assert_allclose(
        forest["effect_home_win"], forest["exposed_home_win"] - forest["baseline_home_win"],
        atol=1e-12, rtol=0,
    )
    np.testing.assert_allclose(
        forest["effect_home_pts_share"],
        forest["exposed_home_pts_share"] - forest["baseline_home_pts_share"],
        atol=1e-12, rtol=0,
    )
    np.testing.assert_allclose(forest["ci_low"], forest["effect_goals_per_match"] - 1.96 * forest["se_goals"],
                               atol=1e-12, rtol=0)
    np.testing.assert_allclose(forest["ci_high"], forest["effect_goals_per_match"] + 1.96 * forest["se_goals"],
                               atol=1e-12, rtol=0)
    np.testing.assert_allclose(forest["z_goals"], forest["effect_goals_per_match"] / forest["se_goals"],
                               atol=1e-12, rtol=0)
    p_calc = 2.0 * st.norm.sf(np.abs(forest["z_goals"]))
    np.testing.assert_allclose(forest["p_value"], p_calc, rtol=1e-12, atol=1e-15)

    tau2 = summary["pooled_goals"]["tau2"]
    w_random = 1.0 / (forest["se_goals"].to_numpy() ** 2 + tau2)
    w_fixed = 1.0 / (forest["se_goals"].to_numpy() ** 2)
    np.testing.assert_allclose(forest["random_weight_pct"], 100.0 * w_random / w_random.sum(), rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(forest["fixed_weight_pct"], 100.0 * w_fixed / w_fixed.sum(), rtol=1e-12, atol=1e-12)
    assert forest["random_weight_pct"].sum() == pytest.approx(100.0, abs=1e-9)
    assert forest["fixed_weight_pct"].sum() == pytest.approx(100.0, abs=1e-9)

    assert int(forest["n_exposed"].sum()) == summary["n_matches_exposed"] == 13389
    assert int(forest["n_baseline"].sum()) == summary["n_matches_baseline"] == 23070
    assert summary["n_leagues"] == 38
    assert int((forest["effect_goals_per_match"] < 0).sum()) == summary["n_leagues_negative_goal_effect"] == 33
    assert summary["mean_unweighted_effect_goals"] == pytest.approx(
        float(forest["effect_goals_per_match"].mean())
    )
    assert summary["median_unweighted_effect_goals"] == pytest.approx(
        float(forest["effect_goals_per_match"].median())
    )

    decline_cols = ["league_code", "league_name", "effect_goals_per_match", "se_goals"]
    assert _records_equal(summary["largest_decline"],
                          forest.sort_values("effect_goals_per_match").head(5)[decline_cols].to_dict("records"))
    assert _records_equal(summary["largest_increase"],
                          forest.sort_values("effect_goals_per_match", ascending=False).head(5)[decline_cols]
                          .to_dict("records"))
    assert forest.iloc[0]["league_code"] == "N1"
    assert forest.iloc[0]["league_name"] == "Eredivisie"
    assert forest.iloc[0]["effect_goals_per_match"] == pytest.approx(-0.39308015647398986)
    assert forest.iloc[0]["se_goals"] == pytest.approx(0.15299764103929134)
    assert forest.iloc[-1]["league_code"] == "SWZ"
    assert forest.iloc[-1]["effect_goals_per_match"] == pytest.approx(0.18140589569160995)
    assert forest.iloc[-1]["se_goals"] == pytest.approx(0.1517802856716288)

    def _pool_check(
        frame: pd.DataFrame, eff_col: str, se_col: str, reported: dict, label: str, league_order: bool = False
    ) -> None:
        # The main pooled block was computed before sorting the forest by effect;
        # subgroup blocks were computed from the stored, effect-sorted forest.
        ordered = frame.sort_values("league_code") if league_order else frame
        got = der_simonian_laird(ordered[eff_col].to_numpy(), ordered[se_col].to_numpy() ** 2)
        assert reported["k"] == got["k"], label
        assert reported["n_used"] == got["n_used"], label
        for key in [
            "pooled", "se", "ci_low", "ci_high", "z", "p_value", "Q", "Q_df", "Q_p_value",
            "I2_percent", "tau2", "fixed_pooled",
        ]:
            assert reported[key] == pytest.approx(got[key], rel=1e-11, abs=1e-14), f"{label}.{key}"
        np.testing.assert_allclose(reported["random_weight_pct"], got["random_weight_pct"],
                                   rtol=1e-11, atol=1e-11)

    _pool_check(forest, "effect_goals_per_match", "se_goals", summary["pooled_goals"], "pooled_goals",
                league_order=True)
    _pool_check(forest, "effect_home_win", "se_home_win", summary["pooled_home_win"], "pooled_home_win",
                league_order=True)
    _pool_check(forest, "effect_home_pts_share", "se_home_pts_share", summary["pooled_home_pts_share"],
                "pooled_home_pts_share", league_order=True)
    assert summary["pooled_goals"]["pooled"] == pytest.approx(-0.13348923374478633)
    assert summary["pooled_goals"]["se"] == pytest.approx(0.020245587928520548)
    assert summary["pooled_goals"]["ci_low"] == pytest.approx(-0.17316985693052547)
    assert summary["pooled_goals"]["ci_high"] == pytest.approx(-0.09380861055904718)
    assert summary["pooled_goals"]["p_value"] == pytest.approx(4.2958394258734395e-11)
    assert summary["pooled_goals"]["I2_percent"] == pytest.approx(14.29183618665627)
    assert summary["pooled_goals"]["tau2"] == pytest.approx(0.002178208232203777)
    assert summary["pooled_home_win"]["pooled"] == pytest.approx(-0.034520135124226324)
    assert summary["pooled_home_win"]["p_value"] == pytest.approx(5.39683966396531e-09)
    assert summary["pooled_home_pts_share"]["pooled"] == pytest.approx(-0.033147429594102044)
    assert summary["pooled_home_pts_share"]["p_value"] == pytest.approx(2.794036059491285e-10)

    sensitivity = summary["sensitivity_excluding_ended_early"]
    assert sensitivity["leagues_excluded"] == sorted(ccfg["ended_early_leagues"]) == ["F1", "F2", "N1"]
    _pool_check(forest[~forest["ended_early"]], "effect_goals_per_match", "se_goals", sensitivity["pooled"],
                "sensitivity")
    _pool_check(forest[forest["ended_early"]], "effect_goals_per_match", "se_goals",
                summary["ended_early_subgroup_pooled"], "ended_early")
    _pool_check(forest[forest["tier"] == 1], "effect_goals_per_match", "se_goals",
                summary["top_tier_pooled"], "top_tier")
    _pool_check(forest[forest["tier"] > 1], "effect_goals_per_match", "se_goals",
                summary["lower_tier_pooled"], "lower_tier")
    assert sensitivity["pooled"]["k"] == 35
    assert sensitivity["pooled"]["pooled"] == pytest.approx(-0.13248188902699534)
    assert sensitivity["pooled"]["I2_percent"] == 0.0
    assert sensitivity["pooled"]["tau2"] == 0.0
    assert summary["ended_early_subgroup_pooled"]["k"] == 3
    assert summary["ended_early_subgroup_pooled"]["pooled"] == pytest.approx(-0.19554884758275262)
    assert summary["top_tier_pooled"]["k"] == 27
    assert summary["top_tier_pooled"]["pooled"] == pytest.approx(-0.15956907066130765)
    assert summary["lower_tier_pooled"]["k"] == 11
    assert summary["lower_tier_pooled"]["pooled"] == pytest.approx(-0.08149339637765765)


def test_covid_forest_recomputes_from_silver(cfg, silver):
    forest = _rp(cfg, "covid_forest.parquet").set_index("league_code")
    ccfg = cfg.research["covid"]
    start = pd.Timestamp(ccfg["exposed_start"])
    end = pd.Timestamp(ccfg["exposed_end"])
    n_base = int(ccfg["baseline_seasons"])
    reg = silver.loc[~silver["is_partial_season"] & ~silver["is_playoff_match"]].copy()
    reg["date"] = pd.to_datetime(reg["date"])
    reg["home_gd"] = reg["fthg"] - reg["ftag"]
    reg["home_win"] = (reg["ftr"] == "H").astype(float)
    reg["home_pts"] = np.where(reg["ftr"] == "H", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))
    reg["away_pts"] = np.where(reg["ftr"] == "A", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))
    reg["pts_share"] = reg["home_pts"] / np.maximum(reg["home_pts"] + reg["away_pts"], 1.0)

    checked = 0
    for code, g in reg.groupby("league_code", sort=True):
        exposed = g[(g["date"] >= start) & (g["date"] <= end)]
        pre = g[g["date"] < start]
        exposed_years = sorted(exposed["season_start_year"].unique().tolist())
        base_pool = sorted(pre.loc[pre["season_start_year"] < exposed_years[0], "season_start_year"].unique().tolist())
        base_years = base_pool[-n_base:]
        baseline = pre[pre["season_start_year"].isin(base_years)]
        row = forest.loc[code]
        assert int(row["n_exposed"]) == len(exposed)
        assert int(row["n_baseline"]) == len(baseline)
        assert row["baseline_seasons"] == ",".join(str(x) for x in base_years)
        assert row["exposed_seasons"] == ",".join(str(int(x)) for x in exposed_years)
        eff_g, se_g, _, _ = welch_mean_diff(exposed["home_gd"].to_numpy(), baseline["home_gd"].to_numpy())
        eff_w, se_w, _, _ = welch_mean_diff(exposed["home_win"].to_numpy(), baseline["home_win"].to_numpy())
        eff_p, se_p, _, _ = welch_mean_diff(exposed["pts_share"].to_numpy(), baseline["pts_share"].to_numpy())
        assert row["effect_goals_per_match"] == pytest.approx(eff_g, abs=1e-12)
        assert row["se_goals"] == pytest.approx(se_g, abs=1e-12)
        assert row["baseline_home_goal_adv"] == pytest.approx(float(baseline["home_gd"].mean()), abs=1e-12)
        assert row["exposed_home_goal_adv"] == pytest.approx(float(exposed["home_gd"].mean()), abs=1e-12)
        assert row["effect_home_win"] == pytest.approx(eff_w, abs=1e-12)
        assert row["se_home_win"] == pytest.approx(se_w, abs=1e-12)
        assert row["effect_home_pts_share"] == pytest.approx(eff_p, abs=1e-12)
        assert row["se_home_pts_share"] == pytest.approx(se_p, abs=1e-12)
        checked += 1
    assert checked == 38


def test_var_adoption_did_and_event_study(cfg, json_loader):
    summary = json_loader("research/rules_summary.json")
    did = _rp(cfg, "var_adoption_did.parquet")
    event = _rp(cfg, "var_event_study.parquet")
    rcfg = cfg.research["rules"]
    assert summary["var_adoption_years"] == rcfg["var_adoption"]
    assert summary["var_adoption_years"] == {
        "D1": "2017/18", "I1": "2017/18", "SP1": "2018/19", "F1": "2018/19", "E0": "2019/20",
    }
    assert summary["var_controls"] == ["B1", "N1", "P1", "T1", "G1", "SC0"]
    assert summary["var_sample_seasons"] == [2012, 2025]
    assert summary["var_sample_matches"] == 48608
    assert "reference" in summary["var_event_note"].lower()
    assert summary["five_subs_start"] == rcfg["five_subs_start"] == "2020/21"
    assert sorted(summary["five_subs_rich_leagues"]) == sorted(rcfg["rich_leagues"])
    assert len(summary["five_subs_rich_leagues"]) == 21
    assert summary["five_subs_rich_leagues"][0] == "B1"

    outcomes = ["yellow_total", "home_card_diff", "fouls_total", "home_fouls_diff", "goals_total",
                "home_gd", "home_win"]
    obs_by_outcome = {
        "yellow_total": 41576, "home_card_diff": 41576, "fouls_total": 40619,
        "home_fouls_diff": 40619, "goals_total": 48608, "home_gd": 48608, "home_win": 48608,
    }
    assert did.shape == (7, 17)
    assert did.columns.tolist() == [
        "study", "outcome", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs",
        "n_leagues_treated", "n_leagues_control", "treated_leagues", "control_leagues", "cluster",
        "pre_mean", "post_mean_treated",
    ]
    assert did["outcome"].tolist() == outcomes
    assert did["study"].eq("var_adoption").all()
    assert did["term"].eq("var_post").all()
    assert did["cluster"].eq("league_code").all()
    assert did["n_leagues_treated"].eq(5).all() and did["n_leagues_control"].eq(6).all()
    assert set(did["treated_leagues"].iloc[0].split(",")) == set(rcfg["var_adoption"])
    assert set(did["control_leagues"].iloc[0].split(",")) == set(summary["var_controls"])
    assert did["treated_leagues"].nunique() == 1 and did["control_leagues"].nunique() == 1
    assert did.set_index("outcome")["n_obs"].to_dict() == obs_by_outcome
    assert set(did["coef"].round(6)) == {
        -0.05326, -0.046994, -1.118586, -0.148436, -0.000685, -0.053386, -0.011565,
    }
    np.testing.assert_allclose(did["t"], did["coef"] / did["std_err"], rtol=0, atol=1e-12)
    assert did["t"].abs().max() > 1.0
    p_calc = 2.0 * st.norm.sf(np.abs(did["t"]))
    np.testing.assert_allclose(did["p_value"], p_calc, rtol=1e-11, atol=1e-15)
    np.testing.assert_allclose(did["ci_low"], did["coef"] - Z_975 * did["std_err"], rtol=0, atol=1e-11)
    np.testing.assert_allclose(did["ci_high"], did["coef"] + Z_975 * did["std_err"], rtol=0, atol=1e-11)
    assert (did["ci_low"] < did["coef"]).all() and (did["coef"] < did["ci_high"]).all()
    assert (did["pre_mean"].notna() & did["post_mean_treated"].notna()).all()
    assert set(summary["var_results"]) == set(outcomes)
    for row in did.itertuples(index=False):
        rep = summary["var_results"][row.outcome]
        assert rep["coef"] == pytest.approx(row.coef, rel=1e-11, abs=1e-14)
        assert rep["std_err"] == pytest.approx(row.std_err, rel=1e-11, abs=1e-14)
        assert rep["p_value"] == pytest.approx(row.p_value, rel=1e-10, abs=1e-14)
        assert rep["ci_low"] == pytest.approx(row.ci_low, rel=1e-11, abs=1e-14)
        assert rep["ci_high"] == pytest.approx(row.ci_high, rel=1e-11, abs=1e-14)
        assert rep["n_obs"] == int(row.n_obs)
        assert rep["estimable"] is True and rep["reason"] == "ok"
    yellow = did.set_index("outcome").loc["yellow_total"]
    assert yellow["coef"] == pytest.approx(-0.053260393569593)
    assert yellow["std_err"] == pytest.approx(0.21568179696095688)
    assert yellow["p_value"] == pytest.approx(0.8049549081213612)
    assert did.set_index("outcome").loc["home_fouls_diff", "p_value"] == pytest.approx(9.604651057542219e-05)

    assert event.shape == (42, 11)
    assert event.columns.tolist() == [
        "outcome", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs", "study",
        "event_label",
    ]
    assert event["study"].eq("var_adoption").all()
    terms = ["ev_le_m3", "ev_m2", "ev_0", "ev_p1", "ev_p2", "ev_ge_p3"]
    labels = ["<=-3", "-2", "0", "+1", "+2", ">=+3"]
    assert event["term"].drop_duplicates().tolist() == terms
    assert event[["term", "event_label"]].drop_duplicates().sort_values("term").to_dict("records") == [
        {"term": t, "event_label": label} for t, label in sorted(zip(terms, labels))
    ]
    assert sorted(event["outcome"].unique().tolist()) == sorted(outcomes)
    assert len(event) == 7 * 6
    assert event.set_index("outcome")["n_obs"].groupby(level=0).first().to_dict() == obs_by_outcome
    np.testing.assert_allclose(event["t"], event["coef"] / event["std_err"], rtol=0, atol=1e-12)
    np.testing.assert_allclose(event["p_value"], 2.0 * st.norm.sf(np.abs(event["t"])), rtol=1e-11, atol=1e-15)
    np.testing.assert_allclose(event["ci_low"], event["coef"] - Z_975 * event["std_err"], rtol=0, atol=1e-11)
    np.testing.assert_allclose(event["ci_high"], event["coef"] + Z_975 * event["std_err"], rtol=0, atol=1e-11)


def test_five_substitutions_did_and_estimability(cfg, json_loader):
    summary = json_loader("research/rules_summary.json")
    did = _rp(cfg, "five_subs_did.parquet")
    event = _rp(cfg, "five_subs_event_study.parquet")
    assert summary["five_subs_sample_seasons"] == [2015, 2025]
    assert summary["five_subs_sample_matches"] == 132934
    assert summary["five_subs_n_estimable_outcomes"] == 5
    assert did.shape == (7, 19)
    assert did.columns.tolist() == [
        "study", "outcome", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs",
        "n_leagues", "n_rich_leagues", "n_control_leagues", "cluster", "pre_mean", "post_mean_rich",
        "estimable", "reason", "comparator_leagues",
    ]
    assert did["study"].eq("five_substitutions").all()
    assert did["term"].eq("rich_post").all()
    assert did["cluster"].eq("league_code").all()
    assert did["n_rich_leagues"].eq(21).all()
    assert int(did["estimable"].sum()) == 5
    not_estimable = did[~did["estimable"]].reset_index(drop=True)
    assert not_estimable["outcome"].tolist() == ["fouls_total", "home_fouls_diff"]
    assert summary["five_subs_not_estimable"] == [
        {"outcome": "fouls_total", "reason": not_estimable.loc[0, "reason"], "n_obs": 70090},
        {"outcome": "home_fouls_diff", "reason": not_estimable.loc[1, "reason"], "n_obs": 70090},
    ]
    assert not_estimable["coef"].isna().all() and not_estimable["std_err"].isna().all()
    assert not_estimable["t"].isna().all() and not_estimable["p_value"].isna().all()
    assert not_estimable["ci_low"].isna().all() and not_estimable["ci_high"].isna().all()
    assert not_estimable["n_obs"].eq(70090).all()
    assert not_estimable["n_leagues"].eq(21).all() and not_estimable["n_control_leagues"].eq(0).all()
    assert not_estimable["comparator_leagues"].eq("").all()
    for item in summary["five_subs_not_estimable"]:
        assert item["outcome"] in item["reason"]
        assert "comparator" in item["reason"].lower()

    est = did[did["estimable"]].set_index("outcome")
    assert set(est.index) == {"goals_total", "home_gd", "home_win", "yellow_total", "home_card_diff"}
    assert est.loc["goals_total", "n_obs"] == 132934
    assert est.loc["home_gd", "n_obs"] == 132934
    assert est.loc["home_win", "n_obs"] == 132934
    assert est.loc["yellow_total", "n_obs"] == 77285
    assert est.loc["home_card_diff", "n_obs"] == 77285
    for outcome in ["goals_total", "home_gd", "home_win"]:
        assert est.loc[outcome, "n_leagues"] == 38
        assert est.loc[outcome, "n_control_leagues"] == 17
        assert est.loc[outcome, "comparator_leagues"] == (
            "ARG,AUT,BRA,CHN,DNK,EC,FIN,IRL,JPN,MEX,NOR,POL,ROU,RUS,SWE,SWZ,USA"
        )
    for outcome in ["yellow_total", "home_card_diff"]:
        assert est.loc[outcome, "n_leagues"] == 22
        assert est.loc[outcome, "n_control_leagues"] == 1
        assert est.loc[outcome, "comparator_leagues"] == "EC"
    np.testing.assert_allclose(est["t"], est["coef"] / est["std_err"], rtol=0, atol=1e-12)
    np.testing.assert_allclose(est["p_value"], 2.0 * st.norm.sf(np.abs(est["t"])), rtol=1e-11, atol=1e-15)
    np.testing.assert_allclose(est["ci_low"], est["coef"] - Z_975 * est["std_err"], rtol=0, atol=1e-11)
    np.testing.assert_allclose(est["ci_high"], est["coef"] + Z_975 * est["std_err"], rtol=0, atol=1e-11)
    assert (est["ci_low"] < est["coef"]).all() and (est["coef"] < est["ci_high"]).all()
    assert est.loc["yellow_total", "coef"] == pytest.approx(-0.6267434697413045)
    assert est.loc["yellow_total", "std_err"] == pytest.approx(0.080422094799421)
    assert est.loc["yellow_total", "p_value"] == pytest.approx(6.5345946433051784e-15)
    assert est.loc["goals_total", "coef"] == pytest.approx(-0.012029379792955298)
    assert est.loc["goals_total", "std_err"] == pytest.approx(0.04362682950777293)
    assert est.loc["goals_total", "p_value"] == pytest.approx(0.7827527387713706)
    assert est.loc["home_card_diff", "p_value"] == pytest.approx(0.9695202)
    assert set(summary["five_subs_results"]) == set(did["outcome"])
    for row in did.itertuples(index=False):
        rep = summary["five_subs_results"][row.outcome]
        assert rep["n_obs"] == int(row.n_obs)
        assert rep["estimable"] is bool(row.estimable)
        assert rep["reason"] == row.reason
        if row.estimable:
            assert rep["coef"] == pytest.approx(row.coef, rel=1e-11, abs=1e-14)
            assert rep["std_err"] == pytest.approx(row.std_err, rel=1e-11, abs=1e-14)
            assert rep["p_value"] == pytest.approx(row.p_value, rel=1e-10, abs=1e-14)
            assert rep["ci_low"] == pytest.approx(row.ci_low, rel=1e-11, abs=1e-14)
            assert rep["ci_high"] == pytest.approx(row.ci_high, rel=1e-11, abs=1e-14)
        else:
            assert rep["coef"] is None and rep["std_err"] is None and rep["p_value"] is None
            assert rep["ci_low"] is None and rep["ci_high"] is None

    assert event.shape == (30, 11)
    assert event["study"].eq("five_substitutions").all()
    assert len(event) == 5 * 6
    assert set(event["outcome"]) == set(est.index)
    assert event["term"].drop_duplicates().tolist() == [
        "ev_le_m3", "ev_m2", "ev_0", "ev_p1", "ev_p2", "ev_ge_p3",
    ]
    assert sorted(event["event_label"].unique().tolist()) == sorted(["<=-3", "-2", "0", "+1", "+2", ">=+3"])
    obs_event = event.groupby("outcome")["n_obs"].first().to_dict()
    assert obs_event == {
        "goals_total": 132934, "home_gd": 132934, "home_win": 132934,
        "yellow_total": 77285, "home_card_diff": 77285,
    }
    np.testing.assert_allclose(event["t"], event["coef"] / event["std_err"], rtol=0, atol=1e-12)
    np.testing.assert_allclose(event["p_value"], 2.0 * st.norm.sf(np.abs(event["t"])), rtol=1e-11, atol=1e-15)
    np.testing.assert_allclose(event["ci_low"], event["coef"] - Z_975 * event["std_err"], rtol=0, atol=1e-11)
    np.testing.assert_allclose(event["ci_high"], event["coef"] + Z_975 * event["std_err"], rtol=0, atol=1e-11)
    assert "reference" in summary["five_subs_event_note"].lower()


def test_referee_lab_eb_shrinkage_and_rankings(cfg, json_loader):
    ref = _rp(cfg, "referee_lab_referees.parquet")
    summary = json_loader("research/referee_lab_summary.json")
    rcfg = cfg.research["referee"]
    assert ref.shape == (558, 25)
    assert ref.columns.tolist() == [
        "referee", "n_matches", "n_leagues", "n_seasons", "first_season", "last_season",
        "mean_home_cards", "mean_away_cards", "mean_card_diff", "sd_card_diff", "mean_total_cards",
        "mean_home_win", "mean_home_gd", "mean_foul_diff", "share_england", "primary_league",
        "referee_country", "se_card_diff", "eb_card_diff", "shrinkage_reliability",
        "eb_shift_from_raw", "z_vs_grand", "p_vs_grand", "eb_rank_most_home_biased",
        "rank_most_home_biased",
    ]
    assert ref["referee"].is_unique
    assert len(ref) == summary["n_referees_analysed"] == 558
    assert summary["n_referees_total"] == 980
    assert summary["n_matches"] == 72949
    assert summary["leagues"] == rcfg["british_leagues"] == [
        "E0", "E1", "E2", "E3", "EC", "SC0", "SC1", "SC2", "SC3",
    ]
    assert summary["min_matches"] == rcfg["min_matches"] == 20
    assert int(ref["n_matches"].min()) >= 20 and int(ref["n_matches"].max()) == 626
    assert set(ref["primary_league"]).issubset(set(rcfg["british_leagues"]))
    assert ref["referee_country"].value_counts().to_dict() == {"England": 441, "Scotland": 117}
    assert (ref["first_season"] <= ref["last_season"]).all()
    assert ref["eb_card_diff"].is_monotonic_decreasing
    assert ref["n_leagues"].between(1, 9).all() and ref["n_seasons"].ge(1).all()

    np.testing.assert_allclose(ref["mean_card_diff"], ref["mean_home_cards"] - ref["mean_away_cards"],
                               atol=1e-15, rtol=0)
    np.testing.assert_allclose(ref["mean_total_cards"], ref["mean_home_cards"] + ref["mean_away_cards"],
                               atol=1e-15, rtol=0)
    assert ref["sd_card_diff"].gt(0).all()
    np.testing.assert_allclose(ref["se_card_diff"], ref["sd_card_diff"] / np.sqrt(ref["n_matches"]),
                               atol=1e-15, rtol=0)
    assert ref["share_england"].between(0, 1).all()
    assert ((ref["share_england"] >= 0.5) == (ref["referee_country"] == "England")).all()

    vc = summary["variance_components"]
    assert set(vc) == {
        "sigma2_between_referee", "sigma2_within_referee", "icc", "ms_between", "ms_within", "n0",
    }
    assert vc["sigma2_between_referee"] == pytest.approx(0.022663674270123217)
    assert vc["sigma2_within_referee"] == pytest.approx(3.236881103799231)
    assert vc["icc"] == pytest.approx(0.0069530182320572485)
    assert vc["ms_between"] == pytest.approx(4.9195625269099335)
    assert vc["ms_within"] == pytest.approx(3.236881103799231)
    assert vc["n0"] == pytest.approx(74.2457468747213)
    assert vc["icc"] == pytest.approx(
        vc["sigma2_between_referee"] / (vc["sigma2_between_referee"] + vc["sigma2_within_referee"])
    )
    grand = summary["grand_mean_card_diff"]
    assert grand == pytest.approx(-0.37788043701764246)
    assert summary["grand_mean_home_win"] == pytest.approx(0.4363048156931555)
    assert summary["grand_mean_home_gd"] == pytest.approx(0.2956860272244993)
    assert abs(float(np.average(ref["mean_card_diff"], weights=ref["n_matches"])) - grand) < 1e-4

    rel = vc["sigma2_between_referee"] / (vc["sigma2_between_referee"] + vc["sigma2_within_referee"] / ref["n_matches"])
    eb = grand + rel * (ref["mean_card_diff"] - grand)
    np.testing.assert_allclose(ref["shrinkage_reliability"], rel, atol=1e-12, rtol=0)
    np.testing.assert_allclose(ref["eb_card_diff"], eb, atol=1e-12, rtol=0)
    assert ref["shrinkage_reliability"].between(0, 1).all()
    np.testing.assert_allclose(ref["eb_shift_from_raw"], ref["eb_card_diff"] - ref["mean_card_diff"],
                               atol=1e-15, rtol=0)
    z = (ref["mean_card_diff"] - grand) / (np.sqrt(vc["sigma2_within_referee"] / ref["n_matches"]) + 1e-12)
    np.testing.assert_allclose(ref["z_vs_grand"], z, atol=1e-12, rtol=0)
    np.testing.assert_allclose(ref["p_vs_grand"], 2.0 * st.norm.sf(np.abs(ref["z_vs_grand"])),
                               atol=1e-12, rtol=0)
    assert (np.abs(ref["eb_card_diff"] - grand) <= np.abs(ref["mean_card_diff"] - grand) + 1e-12).all()

    assert ref["rank_most_home_biased"].tolist() == ref["mean_card_diff"].rank(
        ascending=False, method="min"
    ).astype(int).tolist()
    assert ref["eb_rank_most_home_biased"].tolist() == ref["eb_card_diff"].rank(
        ascending=False, method="min"
    ).astype(int).tolist()
    assert ref["eb_rank_most_home_biased"].iloc[0] == 1
    assert ref["eb_rank_most_home_biased"].is_monotonic_increasing
    assert ref["eb_rank_most_home_biased"].max() <= 558
    assert summary["sd_referee_eb_card_diff"] == pytest.approx(float(ref["eb_card_diff"].std(ddof=1)))
    assert summary["p95_minus_p05_eb_card_diff"] == pytest.approx(
        float(ref["eb_card_diff"].quantile(0.95) - ref["eb_card_diff"].quantile(0.05))
    )
    for label, q in [("p05", 0.05), ("p25", 0.25), ("p50", 0.5), ("p75", 0.75), ("p95", 0.95)]:
        assert summary["eb_card_diff_quantiles"][label] == pytest.approx(float(ref["eb_card_diff"].quantile(q)))

    record_cols = [
        "referee", "primary_league", "referee_country", "n_matches", "mean_card_diff", "eb_card_diff",
        "shrinkage_reliability", "mean_home_win",
    ]
    assert _records_equal(summary["top10_most_home_biased"], ref.head(10)[record_cols].to_dict("records"))
    least = ref.tail(10).sort_values("eb_card_diff")[record_cols].to_dict("records")
    assert _records_equal(summary["top10_least_home_biased"], least)
    assert ref.iloc[0]["referee"] == "A Taylor"
    assert ref.iloc[0]["eb_card_diff"] == pytest.approx(-0.03270888332119787)
    assert ref.iloc[0]["mean_card_diff"] == pytest.approx(0.05084745762711865)
    assert ref.iloc[0]["shrinkage_reliability"] == pytest.approx(0.8051063576874317)


def test_referee_lab_wls_and_england_scotland(cfg, json_loader):
    ref = _rp(cfg, "referee_lab_referees.parquet")
    summary = json_loader("research/referee_lab_summary.json")
    X = sm.add_constant(ref[["eb_card_diff"]].to_numpy(dtype=float))
    fit = sm.WLS(
        ref["mean_home_win"].to_numpy(dtype=float), X, weights=ref["n_matches"].to_numpy(dtype=float)
    ).fit(cov_type="HC1")
    wls = summary["home_win_on_eb_card_bias_wls"]
    assert wls["slope"] == pytest.approx(float(fit.params[1]), rel=1e-12, abs=1e-14)
    assert wls["std_err"] == pytest.approx(float(fit.bse[1]), rel=1e-12, abs=1e-14)
    assert wls["p_value"] == pytest.approx(float(fit.pvalues[1]), rel=1e-10, abs=1e-15)
    assert wls["slope"] == pytest.approx(-0.08070252788204807)
    assert wls["std_err"] == pytest.approx(0.017792179094689754)
    assert wls["p_value"] == pytest.approx(5.737389777628163e-06)
    assert wls["slope"] < 0 and wls["p_value"] < 1e-4
    assert "association" in wls["interpretation"].lower()

    eng = ref.loc[ref["referee_country"] == "England", "eb_card_diff"]
    sco = ref.loc[ref["referee_country"] == "Scotland", "eb_card_diff"]
    t_stat, p_value = st.ttest_ind(eng, sco, equal_var=False)
    comp = summary["england_vs_scotland"]
    assert comp["n_england"] == len(eng) == 441
    assert comp["n_scotland"] == len(sco) == 117
    assert comp["mean_eb_england"] == pytest.approx(float(eng.mean()), abs=1e-12)
    assert comp["mean_eb_scotland"] == pytest.approx(float(sco.mean()), abs=1e-12)
    assert comp["mean_eb_england"] == pytest.approx(-0.38660487201362626)
    assert comp["mean_eb_scotland"] == pytest.approx(-0.3667485589435536)
    assert comp["welch_t"] == pytest.approx(float(t_stat), rel=1e-12, abs=1e-14)
    assert comp["p_value"] == pytest.approx(float(p_value), rel=1e-12, abs=1e-14)
    assert comp["welch_t"] == pytest.approx(-2.019451129406117)
    assert comp["p_value"] == pytest.approx(0.04499553325512431)
    assert comp["mean_eb_england"] < comp["mean_eb_scotland"] and comp["p_value"] < 0.05


def test_promotion_event_study_and_survival(cfg, json_loader):
    ev = _rp(cfg, "promotion_event_records.parquet")
    es = _rp(cfg, "promotion_event_study.parquet")
    by_tier = _rp(cfg, "promotion_event_study_by_tier.parquet")
    summary = json_loader("research/promotion_summary.json")
    pcfg = cfg.research["promotion"]
    assert ev.shape == (3887, 23)
    assert ev.columns.tolist() == [
        "event_id", "team_id", "team_name", "pyramid", "promoted_league_code", "promoted_tier",
        "origin_league_code", "origin_tier", "promoted_season_label", "promoted_season_start_year",
        "event_time", "season_start_year", "season_label", "league_code", "tier", "n_matches", "ppg",
        "gd_pg", "league_ppg", "league_gd_pg", "ppg_vs_league", "gd_vs_league", "same_as_promoted_league",
    ]
    assert ev["event_id"].nunique() == summary["n_promotion_events"] == 819
    assert summary["n_events_with_data"] == 819
    assert summary["pyramids"] == pcfg["pyramids"] == [
        "england", "scotland", "germany", "italy", "spain", "france",
    ]
    assert summary["bounce_window_seasons"] == pcfg["bounce_window"] == 4
    assert ev["event_time"].value_counts().sort_index().to_dict() == {-1: 819, 0: 819, 1: 788, 2: 752, 3: 709}
    assert set(ev["event_time"]) == {-1, 0, 1, 2, 3}
    for t in [-1, 0]:
        assert ev.loc[ev["event_time"] == t, "event_id"].nunique() == 819
    avg = ev.groupby("pyramid")["event_id"].nunique().to_dict()
    assert summary["n_by_pyramid"] == avg == {
        "england": 339, "scotland": 141, "italy": 93, "spain": 88, "france": 82, "germany": 76,
    }
    assert ev["ppg"].between(0, 3).all() and ev["n_matches"].gt(0).all()
    assert not ev.loc[ev["event_time"] == -1, "same_as_promoted_league"].astype(bool).any()
    assert ev.loc[ev["event_time"] == 0, "same_as_promoted_league"].astype(bool).all()
    np.testing.assert_allclose(ev["ppg_vs_league"], ev["ppg"] - ev["league_ppg"], atol=1e-12, rtol=0)
    np.testing.assert_allclose(ev["gd_vs_league"], ev["gd_pg"] - ev["league_gd_pg"], atol=1e-12, rtol=0)

    assert es.shape == (5, 10)
    es_cols = [
        "event_time", "n_events", "n_team_seasons", "mean_ppg", "mean_gd_pg", "mean_ppg_vs_league",
        "mean_gd_vs_league", "sd_ppg_vs_league", "share_same_league", "se_ppg_vs_league",
    ]
    assert es.columns.tolist() == es_cols
    g = ev.groupby("event_time", sort=True)
    calc = pd.DataFrame({
        "n_events": g["event_id"].nunique(),
        "n_team_seasons": g.size(),
        "mean_ppg": g["ppg"].mean(),
        "mean_gd_pg": g["gd_pg"].mean(),
        "mean_ppg_vs_league": g["ppg_vs_league"].mean(),
        "mean_gd_vs_league": g["gd_vs_league"].mean(),
        "sd_ppg_vs_league": g["ppg_vs_league"].std(),
        "share_same_league": g["same_as_promoted_league"].mean(),
    }).reset_index()
    calc["se_ppg_vs_league"] = calc["sd_ppg_vs_league"] / np.sqrt(calc["n_events"])
    rebuilt = calc[es_cols].sort_values("event_time").reset_index(drop=True)
    for col in es_cols:
        np.testing.assert_allclose(es.sort_values("event_time")[col], rebuilt[col], rtol=1e-12, atol=1e-12)
    assert _records_equal(summary["event_study"], es.to_dict("records"))

    assert by_tier.shape == (20, 6)
    tier_calc = ev.groupby(["event_time", "promoted_tier"], as_index=False).agg(
        n_events=("event_id", "nunique"), mean_ppg=("ppg", "mean"),
        mean_ppg_vs_league=("ppg_vs_league", "mean"), share_same_league=("same_as_promoted_league", "mean"),
    )
    merged_tier = by_tier.merge(tier_calc, on=["event_time", "promoted_tier"], suffixes=("", "_calc"))
    assert len(merged_tier) == 20
    for col in ["n_events", "mean_ppg", "mean_ppg_vs_league", "share_same_league"]:
        np.testing.assert_allclose(merged_tier[col], merged_tier[col + "_calc"], rtol=1e-12, atol=1e-12)

    pre = ev[ev["event_time"] == -1].set_index("event_id")
    first = ev[ev["event_time"] == 0].set_index("event_id")
    paired = pre.join(first, lsuffix="_pre", rsuffix="_first", how="inner")
    assert len(paired) == 819
    diff = paired["ppg_first"] - paired["ppg_pre"]
    diff_rel = paired["ppg_vs_league_first"] - paired["ppg_vs_league_pre"]
    pt = summary["pre_to_first_paired"]
    assert pt["n_pairs"] == 819
    assert pt["mean_ppg_pre"] == pytest.approx(float(paired["ppg_pre"].mean()), abs=1e-12)
    assert pt["mean_ppg_first"] == pytest.approx(float(paired["ppg_first"].mean()), abs=1e-12)
    assert pt["mean_ppg_drop"] == pytest.approx(float(diff.mean()), abs=1e-12)
    assert pt["mean_ppg_drop"] == pytest.approx(-0.7021717367928904)
    assert pt["se_ppg_drop"] == pytest.approx(float(diff.std(ddof=1) / np.sqrt(len(diff))), abs=1e-12)
    assert pt["t_ppg_drop"] == pytest.approx(float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff)))), abs=1e-10)
    assert pt["t_ppg_drop"] == pytest.approx(-61.8113489451181)
    assert pt["p_ppg_drop"] < 1e-300
    assert pt["mean_ppg_vs_league_pre"] == pytest.approx(float(paired["ppg_vs_league_pre"].mean()), abs=1e-12)
    assert pt["mean_ppg_vs_league_first"] == pytest.approx(float(paired["ppg_vs_league_first"].mean()), abs=1e-12)
    assert pt["mean_rel_drop"] == pytest.approx(float(diff_rel.mean()), abs=1e-12)
    assert pt["mean_rel_drop"] == pytest.approx(-0.7108497353160004)
    assert pt["t_rel_drop"] == pytest.approx(-62.33598884357989, abs=1e-9)
    assert pt["p_rel_drop"] < 1e-300

    e1 = ev[ev["event_time"] == 1][["event_id", "same_as_promoted_league", "tier"]]
    meta = ev[ev["event_time"] == 0][["event_id", "promoted_tier", "promoted_league_code"]].set_index("event_id")
    e1m = e1.set_index("event_id").join(meta, how="inner")
    n1 = len(e1m)
    still = float(e1m["same_as_promoted_league"].mean())
    dropped = e1m[~e1m["same_as_promoted_league"].astype(bool)]
    late = ev[ev["event_time"].isin([1, 2, 3])].merge(meta, on="event_id", how="left")
    grp = late.groupby("event_id").agg(min_tier=("tier", "min"), max_tier=("tier", "max")).join(
        meta[["promoted_tier"]], how="inner"
    )
    releg = float((grp["max_tier"] > grp["promoted_tier"]).mean())
    higher = grp["promoted_tier"] > 1
    again = float((grp.loc[higher, "min_tier"] < grp.loc[higher, "promoted_tier"]).mean())
    surv = summary["survival"]
    assert surv["n_events_observed_at_plus1"] == n1 == 788
    assert surv["share_still_in_promoted_league_year1"] == pytest.approx(still, abs=1e-12)
    assert surv["share_still_in_promoted_league_year1"] == pytest.approx(0.6814720812182741)
    assert surv["share_left_promoted_league_year1"] == pytest.approx(1.0 - still, abs=1e-12)
    assert surv["share_of_leavers_dropping_down_a_tier"] == pytest.approx(
        float((dropped["tier"] > dropped["promoted_tier"]).mean()), abs=1e-12
    )
    assert surv["n_events_observed_late_window"] == len(grp) == 789
    assert surv["share_relegated_within_3_seasons"] == pytest.approx(releg, abs=1e-12)
    assert surv["share_relegated_within_3_seasons"] == pytest.approx(0.4866920152091255)
    assert surv["share_promoted_again_within_3_seasons_tier_gt1"] == pytest.approx(again, abs=1e-12)
    assert surv["share_promoted_again_within_3_seasons_tier_gt1"] == pytest.approx(0.195906432748538)


def test_promotion_event_regressions_and_target_league(cfg, json_loader):
    ev = _rp(cfg, "promotion_event_records.parquet")
    coeffs = _rp(cfg, "promotion_event_coefficients.parquet")
    by_target = _rp(cfg, "promotion_by_target_league.parquet")
    summary = json_loader("research/promotion_summary.json")
    assert coeffs.shape == (7, 10)
    assert coeffs.columns.tolist() == [
        "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs", "model", "outcome",
    ]
    assert coeffs["outcome"].eq("ppg_vs_league").all()
    model0 = coeffs[coeffs["model"] == "event_0_to_3_ref_event0"]
    model1 = coeffs[coeffs["model"] == "event_m1_to_3_ref_event_m1"]
    assert model0["term"].tolist() == ["event_1", "event_2", "event_3"]
    assert model1["term"].tolist() == ["event_0", "event_1", "event_2", "event_3"]
    assert set(model0["n_obs"]) == {3068}
    assert set(model1["n_obs"]) == {3887}
    np.testing.assert_allclose(coeffs["t"], coeffs["coef"] / coeffs["std_err"], rtol=0, atol=1e-12)
    np.testing.assert_allclose(coeffs["p_value"], 2.0 * st.norm.sf(np.abs(coeffs["t"])), rtol=1e-11, atol=1e-15)
    np.testing.assert_allclose(coeffs["ci_low"], coeffs["coef"] - Z_975 * coeffs["std_err"], rtol=0, atol=1e-11)
    np.testing.assert_allclose(coeffs["ci_high"], coeffs["coef"] + Z_975 * coeffs["std_err"], rtol=0, atol=1e-11)
    assert model0.set_index("term").loc["event_1", "coef"] == pytest.approx(0.1370846369952292)
    assert model1.set_index("term").loc["event_0", "coef"] == pytest.approx(-0.7108497353160004)
    assert summary["pre_to_first_paired"]["mean_rel_drop"] == pytest.approx(-0.7108497353160004)

    rows = []
    d0 = ev[ev["event_time"].between(0, 3)].copy()
    X0 = pd.DataFrame({f"event_{t}": (d0["event_time"] == t).astype(float) for t in [1, 2, 3]})
    tab0 = ols_cluster(d0["ppg_vs_league"].to_numpy(dtype=float), X0,
                       cluster=d0["team_id"].astype(str).to_numpy())
    tab0 = tab0[tab0["term"] != "const"].copy()
    tab0["model"] = "event_0_to_3_ref_event0"
    tab0["outcome"] = "ppg_vs_league"
    rows.append(tab0)
    d1 = ev[ev["event_time"].between(-1, 3)].copy()
    X1 = pd.DataFrame({f"event_{t}": (d1["event_time"] == t).astype(float) for t in [0, 1, 2, 3]})
    tab1 = ols_cluster(d1["ppg_vs_league"].to_numpy(dtype=float), X1,
                       cluster=d1["team_id"].astype(str).to_numpy())
    tab1 = tab1[tab1["term"] != "const"].copy()
    tab1["model"] = "event_m1_to_3_ref_event_m1"
    tab1["outcome"] = "ppg_vs_league"
    rows.append(tab1)
    rebuilt = pd.concat(rows, ignore_index=True).sort_values(["model", "term"]).reset_index(drop=True)
    stored = coeffs.sort_values(["model", "term"]).reset_index(drop=True)
    for col in ["coef", "std_err", "t", "p_value", "ci_low", "ci_high"]:
        np.testing.assert_allclose(rebuilt[col], stored[col], rtol=1e-10, atol=1e-12)
    assert (rebuilt["n_obs"].to_numpy() == stored["n_obs"].to_numpy()).all()
    shared = ["model", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs"]
    assert _records_equal(summary["event_regression"], stored[shared].to_dict("records"))

    assert by_target.shape == (11, 6)
    assert by_target.columns.tolist() == [
        "promoted_league_code", "promoted_tier", "n_promotions", "mean_ppg", "mean_ppg_vs_league",
        "share_same_league",
    ]
    first = ev[ev["event_time"] == 0]
    target_calc = first.groupby(["promoted_league_code", "promoted_tier"], as_index=False).agg(
        n_promotions=("event_id", "nunique"), mean_ppg=("ppg", "mean"),
        mean_ppg_vs_league=("ppg_vs_league", "mean"), share_same_league=("same_as_promoted_league", "mean"),
    )
    merged = by_target.merge(target_calc, on=["promoted_league_code", "promoted_tier"], suffixes=("", "_calc"))
    assert len(merged) == 11
    for col in ["n_promotions", "mean_ppg", "mean_ppg_vs_league", "share_same_league"]:
        np.testing.assert_allclose(merged[col], merged[col + "_calc"], rtol=1e-12, atol=1e-12)
    assert int(by_target["n_promotions"].sum()) == 819
    assert _records_equal(summary["by_target_league"], by_target.to_dict("records"))


def test_research_statistics_utilities_math():
    # Benjamini-Hochberg adjusted q-values.
    p = np.array([0.001, 0.01, 0.02, 0.5])
    q = bh_fdr(p)
    np.testing.assert_allclose(q, [0.004, 0.02, 0.02 * 4 / 3, 0.5], rtol=1e-12, atol=1e-15)
    assert np.all((q >= p) & (q <= 1))
    perm = np.array([2, 0, 3, 1])
    np.testing.assert_allclose(bh_fdr(p[perm]), q[perm], rtol=1e-12, atol=1e-15)
    q2 = bh_fdr(np.array([0.04, 0.001, 0.02, 0.03]))
    assert np.all(np.diff(bh_fdr(np.sort(np.array([0.04, 0.001, 0.02, 0.03])))) >= -1e-15)
    assert q2[1] == q2.min()

    # DerSimonian-Laird: heterogeneous effects produce tau^2 > 0.
    het = der_simonian_laird(np.array([0.0, 2.0, 4.0]), np.ones(3))
    assert het["k"] == 3 and het["n_used"] == 3 and het["Q_df"] == 2
    assert het["fixed_pooled"] == pytest.approx(2.0)
    assert het["pooled"] == pytest.approx(2.0)
    assert het["Q"] == pytest.approx(8.0)
    assert het["tau2"] == pytest.approx(3.0)
    assert het["I2_percent"] == pytest.approx(75.0)
    assert het["Q_p_value"] == pytest.approx(math.exp(-4.0))
    assert het["se"] == pytest.approx(math.sqrt(4.0 / 3.0))
    assert het["z"] == pytest.approx(2.0 / math.sqrt(4.0 / 3.0))
    assert het["p_value"] == pytest.approx(2.0 * st.norm.sf(abs(het["z"])))
    assert het["ci_low"] == pytest.approx(het["pooled"] - Z_975 * het["se"])
    assert het["ci_high"] == pytest.approx(het["pooled"] + Z_975 * het["se"])
    np.testing.assert_allclose(het["fixed_weights"], [1.0, 1.0, 1.0])
    np.testing.assert_allclose(het["random_weights"], [0.25, 0.25, 0.25])
    np.testing.assert_allclose(het["random_weight_pct"], [100 / 3] * 3)
    assert het["used_mask"].tolist() == [True, True, True]

    # Homogeneous effects collapse to the fixed-effect estimate.
    hom = der_simonian_laird(np.ones(3), np.full(3, 0.1))
    assert hom["Q"] == pytest.approx(0.0)
    assert hom["tau2"] == 0.0 and hom["I2_percent"] == 0.0
    assert hom["Q_p_value"] == pytest.approx(1.0)
    assert hom["pooled"] == pytest.approx(1.0)
    assert hom["se"] == pytest.approx(math.sqrt(0.1 / 3.0))

    filtered = der_simonian_laird(np.array([1.0, 2.0]), np.array([0.1, np.nan]))
    assert filtered["k"] == 1 and filtered["Q_df"] == 0
    assert filtered["used_mask"].tolist() == [True, False]
    assert filtered["pooled"] == pytest.approx(1.0)
    empty = der_simonian_laird(np.array([]), np.array([]))
    assert empty["k"] == 0 and math.isnan(empty["pooled"]) and math.isnan(empty["se"])

    # Welch mean difference.
    diff, se, na, nb = welch_mean_diff(np.array([1.0, 2.0, 3.0]), np.array([2.0, 4.0, 6.0]))
    assert (na, nb) == (3, 3)
    assert diff == pytest.approx(-2.0)
    assert se == pytest.approx(math.sqrt(1.0 / 3.0 + 4.0 / 3.0))
    nan_diff, nan_se, _, n_used = welch_mean_diff(np.array([1.0, np.nan, 3.0]), np.array([2.0, 4.0]))
    assert nan_diff == pytest.approx(-1.0) and n_used == 2
    assert math.isnan(welch_mean_diff(np.array([]), np.array([1.0]))[0])

    # Random-effect ANOVA variance components (balanced synthetic example).
    eb = _eb_anova(np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]), np.array(["A", "A", "A", "B", "B", "B"]))
    assert eb["k_referees"] == 2 and eb["n_matches"] == 6
    assert eb["grand_mean"] == pytest.approx(3.5)
    assert eb["ms_between"] == pytest.approx(13.5)
    assert eb["ms_within"] == pytest.approx(1.0)
    assert eb["n0"] == pytest.approx(3.0)
    assert eb["sigma2_between"] == pytest.approx(12.5 / 3.0)
    assert eb["sigma2_within"] == pytest.approx(1.0)
    assert eb["icc"] == pytest.approx((12.5 / 3.0) / (12.5 / 3.0 + 1.0))
    expected_rel = (12.5 / 3.0) / (12.5 / 3.0 + 1.0 / 3.0)
    assert eb["reliability"].loc["A"] == pytest.approx(expected_rel)
    assert eb["eb_mean"].loc["A"] == pytest.approx(3.5 + expected_rel * (2.0 - 3.5))
    assert eb["eb_mean"].loc["B"] == pytest.approx(3.5 + expected_rel * (5.0 - 3.5))

    # HAC, cluster-robust OLS, two-way FE DiD and within-group demeaning.
    rng = np.random.default_rng(7)
    n = 60
    x = np.linspace(-2.0, 2.0, n)
    y = 1.5 + 2.5 * x + rng.normal(0.0, 0.2, n)
    hac = ols_hac(y, pd.DataFrame({"x": x}), maxlags=3)
    assert hac.columns.tolist() == [
        "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs",
    ]
    assert hac["term"].tolist() == ["const", "x"] and set(hac["n_obs"]) == {n}
    assert hac.iloc[0]["coef"] == pytest.approx(1.5, abs=0.15)
    assert hac.iloc[1]["coef"] == pytest.approx(2.5, abs=0.15)
    assert (hac["ci_low"] < hac["coef"]).all() and (hac["coef"] < hac["ci_high"]).all()
    direct = sm.OLS(y, sm.add_constant(x)).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
    np.testing.assert_allclose(hac["coef"], direct.params, rtol=1e-12, atol=1e-14)
    np.testing.assert_allclose(hac["std_err"], direct.bse, rtol=1e-12, atol=1e-14)

    cluster = np.repeat(np.arange(5), 12)
    cl_tab = ols_cluster(y, pd.DataFrame({"x": x}), cluster=cluster)
    direct_cl = sm.OLS(y, sm.add_constant(x)).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(cluster)[0]}
    )
    np.testing.assert_allclose(cl_tab["coef"], direct_cl.params, rtol=1e-12, atol=1e-14)
    np.testing.assert_allclose(cl_tab["std_err"], direct_cl.bse, rtol=1e-12, atol=1e-14)
    assert cl_tab["term"].tolist() == ["const", "x"]

    did_df = pd.DataFrame({
        "league": np.repeat(["L1", "L2", "L3", "L4"], 3),
        "season": [2020, 2021, 2022] * 4,
    })
    did_df["treat"] = did_df["league"].isin(["L1", "L2"])
    did_df["post"] = did_df["season"] >= 2021
    did_df["treat_post"] = (did_df["treat"] & did_df["post"]).astype(float)
    did_df["y"] = (
        1.0
        + 2.5 * did_df["treat_post"]
        + did_df["league"].map({"L1": 0.0, "L2": 0.4, "L3": -0.3, "L4": 0.1})
        + did_df["season"].map({2020: 0.0, 2021: 0.3, 2022: 0.5})
        + rng.normal(0.0, 0.1, len(did_df))
    )
    did = fe_did(did_df["y"].to_numpy(), did_df, treat_post_col="treat_post",
                 fe_cols=["league", "season"], cluster_col="league")
    assert did["term"].tolist() == ["treat_post"]
    assert int(did.iloc[0]["n_obs"]) == 12
    assert did.iloc[0]["coef"] == pytest.approx(2.5, abs=0.25)
    assert did.iloc[0]["ci_low"] < did.iloc[0]["coef"] < did.iloc[0]["ci_high"]

    raw = pd.DataFrame({"g": ["a", "a", "b", "b"], "x": [1.0, 3.0, 4.0, 8.0], "keep": [1, 2, 3, 4]})
    dm = demean_by_group(raw, ["x"], ["g"])
    assert dm.groupby("g")["x"].mean().abs().max() < 1e-12
    assert dm["keep"].tolist() == [1, 2, 3, 4]
    assert raw["x"].tolist() == [1.0, 3.0, 4.0, 8.0]


def test_research_artifacts_are_pure_football(cfg):
    research_dir = cfg.artifact("research", "")
    for filename in RESEARCH_PARQUETS:
        df = pd.read_parquet(research_dir / filename)
        assert find_forbidden_columns(df.columns.tolist()) == [], filename
        assert len(df) > 0
    pat = forbidden_pattern()
    for filename in [*SUMMARY_FILES.values(), "research_summary.json"]:
        text = (research_dir / filename).read_text(encoding="utf-8")
        assert pat.search(text) is None, filename
    assert set(cfg.research) == {"covid", "referee", "promotion", "rules"}
