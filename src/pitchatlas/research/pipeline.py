"""Phase 5 research pipeline: run the five causal sports-science studies and summarise."""

from __future__ import annotations

import time
from typing import Any

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.research import study_covid, study_home_advantage, study_promotion, study_referee, study_rules
from pitchatlas.utils import load_json, save_json, sha256_file, update_json_section, utc_now

log = get_logger("pitchatlas.research.pipeline")

REQUIRED = [
    "research/home_advantage_summary.json", "research/home_advantage_season.parquet",
    "research/home_advantage_league_trends.parquet", "research/covid_summary.json", "research/covid_forest.parquet",
    "research/rules_summary.json", "research/var_adoption_did.parquet", "research/five_subs_did.parquet",
    "research/var_event_study.parquet", "research/five_subs_event_study.parquet",
    "research/referee_lab_summary.json", "research/referee_lab_referees.parquet",
    "research/promotion_summary.json", "research/promotion_event_records.parquet",
    "research/promotion_event_study.parquet", "research/promotion_event_coefficients.parquet",
]


def run_research(cfg: PipelineConfig | None = None, force: bool = False) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "research_v1"}, upstream=["silver/matches.parquet", "silver/team_season_lineage.parquet"])
    if not force and is_fresh(cfg, "research", sig, REQUIRED):
        log.info("research.cached")
        return load_json(cfg.artifact("research", "research_summary.json"))

    log.info("research.start")
    ha = study_home_advantage.run(cfg)
    covid = study_covid.run(cfg)
    rules = study_rules.run(cfg)
    ref = study_referee.run(cfg)
    promo = study_promotion.run(cfg)

    summary = {
        "generated_at": utc_now(),
        "studies": 5,
        "home_advantage": {
            "n_matches": ha["n_matches"], "n_seasons": ha["n_seasons"], "n_leagues": ha["n_leagues"],
            "first_season": ha["first_season"], "last_season": ha["last_season"],
            "season_home_goal_advantage_trend": ha["season_home_goal_advantage_trend"],
            "match_fe_trend_home_gd": ha["match_fe_trend_home_gd"],
            "league_slope_meta": ha["league_slope_meta"],
            "n_leagues_negative_slope": ha["n_leagues_negative_slope"],
            "n_leagues_trend_sig_fdr_05": ha["n_leagues_trend_sig_fdr_05"],
        },
        "covid": {
            "n_leagues": covid["n_leagues"], "pooled_goals": covid["pooled_goals"],
            "pooled_home_win": covid["pooled_home_win"], "pooled_home_pts_share": covid["pooled_home_pts_share"],
            "sensitivity_excluding_ended_early": covid["sensitivity_excluding_ended_early"],
            "n_leagues_negative_goal_effect": covid["n_leagues_negative_goal_effect"],
            "n_matches_exposed": covid["n_matches_exposed"], "n_matches_baseline": covid["n_matches_baseline"],
        },
        "rules": {
            "var_adoption_years": rules["var_adoption_years"], "var_results": rules["var_results"],
            "five_subs_start": rules["five_subs_start"], "five_subs_results": rules["five_subs_results"],
            "five_subs_n_estimable_outcomes": rules["five_subs_n_estimable_outcomes"],
            "five_subs_not_estimable": rules["five_subs_not_estimable"],
            "var_sample_matches": rules["var_sample_matches"], "five_subs_sample_matches": rules["five_subs_sample_matches"],
        },
        "referee": {
            "n_matches": ref["n_matches"], "n_referees_analysed": ref["n_referees_analysed"],
            "grand_mean_card_diff": ref["grand_mean_card_diff"], "variance_components": ref["variance_components"],
            "p95_minus_p05_eb_card_diff": ref["p95_minus_p05_eb_card_diff"],
            "home_win_on_eb_card_bias_wls": ref["home_win_on_eb_card_bias_wls"],
            "england_vs_scotland": ref["england_vs_scotland"],
            "top3_most_home_biased": ref["top10_most_home_biased"][:3],
            "top3_least_home_biased": ref["top10_least_home_biased"][:3],
        },
        "promotion": {
            "n_promotion_events": promo["n_promotion_events"], "n_events_with_data": promo["n_events_with_data"],
            "pre_to_first_paired": promo["pre_to_first_paired"], "survival": promo["survival"],
            "event_study": promo["event_study"], "event_regression": promo["event_regression"],
        },
        "runtime_seconds": round(time.time() - t0, 1),
        "sources": {
            "home_advantage_summary.json": sha256_file(cfg.artifact("research", "home_advantage_summary.json")),
            "covid_summary.json": sha256_file(cfg.artifact("research", "covid_summary.json")),
            "rules_summary.json": sha256_file(cfg.artifact("research", "rules_summary.json")),
            "referee_lab_summary.json": sha256_file(cfg.artifact("research", "referee_lab_summary.json")),
            "promotion_summary.json": sha256_file(cfg.artifact("research", "promotion_summary.json")),
        },
    }
    save_json(summary, cfg.artifact("research", "research_summary.json"))
    update_json_section(cfg.artifact("run_manifest.json"), "phases.research", {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"studies": 5, "seconds": summary["runtime_seconds"]},
    })
    log.info("research.done", seconds=summary["runtime_seconds"])
    return summary


def print_research_summary(s: dict[str, Any]) -> None:
    print("\nPHASE 5 - RESEARCH STUDIES SUMMARY")
    ha = s["home_advantage"]
    print("1) Home advantage 31y:", ha["n_matches"], "matches |", ha["n_seasons"], "seasons |", ha["n_leagues"], "leagues")
    print("   season home-goal-adv trend/season:", round(ha["season_home_goal_advantage_trend"]["coef"], 5),
          "p=", ha["season_home_goal_advantage_trend"]["p_value"])
    print("   match FE trend (home_gd):", round(ha["match_fe_trend_home_gd"]["coef"], 5),
          "| league slope meta:", round(ha["league_slope_meta"]["pooled"], 4), "per decade | I2:", round(ha["league_slope_meta"]["I2_percent"], 1))
    c = s["covid"]
    print("2) COVID meta (k=%d): pooled home-goal-adv effect %.4f [%.4f, %.4f], p=%.4g, I2=%.1f%%" % (
        c["pooled_goals"]["k"], c["pooled_goals"]["pooled"], c["pooled_goals"]["ci_low"], c["pooled_goals"]["ci_high"],
        c["pooled_goals"]["p_value"], c["pooled_goals"]["I2_percent"]))
    r = s["rules"]
    print("3) VAR yellow-card effect:", round(r["var_results"]["yellow_total"]["coef"], 3),
          "(p=%.3g)" % r["var_results"]["yellow_total"]["p_value"],
          "| 5-subs rich goals effect:", round(r["five_subs_results"]["goals_total"]["coef"], 3),
          "(p=%.3g)" % r["five_subs_results"]["goals_total"]["p_value"])
    rf = s["referee"]
    print("4) Referee lab:", rf["n_referees_analysed"], "referees,", rf["n_matches"], "matches | grand card diff", round(rf["grand_mean_card_diff"], 3),
          "| ICC", round(rf["variance_components"]["icc"], 4))
    p = s["promotion"]
    print("5) Promotion shock:", p["n_promotion_events"], "events | PPG drop pre->first:", round(p["pre_to_first_paired"]["mean_ppg_drop"], 3),
          "| survival y1:", round(p["survival"]["share_still_in_promoted_league_year1"], 3))
    print("Total seconds:", s["runtime_seconds"])
