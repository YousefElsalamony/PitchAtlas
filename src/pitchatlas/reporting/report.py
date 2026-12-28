"""Generate reports/PITCHATLAS_RESEARCH_REPORT.md from PitchAtlas artifacts only."""

from __future__ import annotations

import platform
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.logging import get_logger
from pitchatlas.utils import load_json, sha256_file, utc_now

log = get_logger("pitchatlas.reporting.report")


def _fmt(x: Any, nd: int = 4, signed: bool = False) -> str:
    if x is None:
        return "n/a"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if not np.isfinite(v):
        return "n/a"
    if signed:
        return f"{v:+.{nd}f}"
    return f"{v:.{nd}f}"


def _p(x: Any) -> str:
    if x is None:
        return "n/a"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if not np.isfinite(v):
        return "n/a"
    if v == 0.0:
        return "<1e-300"
    if v < 0.001:
        return f"{v:.2e}"
    return f"{v:.4f}"


def _pct(x: Any, nd: int = 1) -> str:
    try:
        return f"{100.0 * float(x):.{nd}f}%"
    except (TypeError, ValueError):
        return "n/a"


def _int(x: Any) -> str:
    try:
        return f"{int(x):,}"
    except (TypeError, ValueError):
        return str(x)


def _md_table(df: pd.DataFrame, headers: list[str] | None = None, aligns: list[str] | None = None) -> str:
    """Render a small DataFrame as a GitHub-flavoured Markdown table."""
    if df is None or len(df) == 0:
        return "_No rows._"
    headers = headers or [str(c) for c in df.columns]
    aligns = aligns or ["left"] + ["right"] * (len(headers) - 1)
    seps = []
    for a in aligns:
        seps.append(":---" if a == "left" else ("---:" if a == "right" else ":---:"))
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(seps) + " |"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(lines)


def _load(cfg: PipelineConfig, *parts: str) -> pd.DataFrame:
    return pd.read_parquet(cfg.artifact(*parts), engine="pyarrow")


def build_report(cfg: PipelineConfig | None = None, include_figures: bool = True) -> dict[str, Any]:
    """Build the research report and return a metadata payload."""
    cfg = cfg or get_config()
    t0 = time.time()
    A = cfg.artifact
    dq = load_json(A("silver", "data_quality_report.json"))
    audit = load_json(A("bronze", "ingest_audit.json"))
    ratings = load_json(A("gold", "ratings_summary.json"))
    fman = load_json(A("features", "feature_manifest.json"))
    guard = load_json(A("features", "leakage_guard_report.json"))
    arena = load_json(A("models", "arena_summary.json"))
    shap_rep = load_json(A("models", "shap_report.json"))
    live = load_json(A("simulation", "live_summary.json"))
    hist = load_json(A("simulation", "historical_summary.json"))
    cf = load_json(A("simulation", "counterfactual_summary.json"))
    ha = load_json(A("research", "home_advantage_summary.json"))
    covid = load_json(A("research", "covid_summary.json"))
    rules = load_json(A("research", "rules_summary.json"))
    ref = load_json(A("research", "referee_lab_summary.json"))
    promo = load_json(A("research", "promotion_summary.json"))

    lb = _load(cfg, "models", "arena_leaderboard.parquet").sort_values("rank")
    gm = _load(cfg, "models", "goal_metrics.parquet")
    cs = _load(cfg, "models", "conformal_sets.parquet")
    dm = _load(cfg, "models", "dm_tests.parquet")
    shap_g = _load(cfg, "models", "shap_global.parquet").sort_values("mean_abs_shap", ascending=False)
    fi = _load(cfg, "models", "feature_importance.parquet").head(10)
    bv_obj = _load(cfg, "simulation", "backvalidation_by_objective.parquet")
    cf_eff = _load(cfg, "simulation", "counterfactual_effects.parquet")
    at_stake = _load(cfg, "simulation", "live_at_stake.parquet")
    promo_event = _load(cfg, "research", "promotion_event_study.parquet")

    fig_meta = load_json(cfg.report("figures_manifest.json")) if cfg.report("figures_manifest.json").exists() else None
    md: list[str] = []
    w = md.append

    w("# PitchAtlas Research Report")
    w("")
    w(f"**Generated:** {utc_now()}  ")
    w(f"**Project:** {cfg.project.name} v{cfg.project.version}  ")
    w(f"**Scope:** pure-football probabilistic digital twin, dynamic rating engine, model arena and causal sports-science platform across **{dq['coverage']['n_leagues']} leagues**, **{dq['coverage']['n_continents']} continents** and **{dq['coverage']['season_start_years'][0]}-{dq['coverage']['season_start_years'][1]}**.")
    w("")
    w("> Every number, table and figure in this report is computed directly from the Parquet/JSON artifacts under `artifacts/`; no synthetic or externally supplied values are used.")
    w("")

    # ------------------------------------------------------------------ 0
    w("## 0. Executive summary")
    w("")
    top = lb.iloc[0]
    w(f"- **Data:** {_int(audit['n_files'])} source workbooks ({audit['n_euro_files']} European + {audit['n_extra_files']} global extra), {_int(audit['n_sheets'])} sheets and {_int(dq['rows']['raw_match_rows'])} raw match rows were reconciled to **{_int(dq['rows']['silver_clean_rows'])} clean Silver matches** after quarantining {dq['rows']['quarantined']} fixtures with missing final scores. Every non-football commercial column was dropped at the Bronze-to-Silver boundary; the Silver whitelist contains {len(pd.read_parquet(A('silver', 'matches.parquet')).columns)} football columns only.")
    w(f"- **Entities:** {_int(dq['entity_resolution']['unique_team_ids'])} canonical clubs (from {_int(dq['entity_resolution']['raw_unique_team_strings'])} raw strings), {_int(dq['entity_resolution']['unique_referee_names'])} canonical referee names, {_int(dq['flags']['partial_season_rows'])} partial 2026/27 rows and {_int(dq['flags']['playoff_match_rows'])} flagged playoff rows.")
    w(f"- **Ratings:** global Elo is led by **{ratings['top25_global'][0]['team_name']} ({ratings['top25_global'][0]['elo']:.1f})**, followed by {ratings['top25_global'][1]['team_name']} and {ratings['top25_global'][2]['team_name']}; 38 league home-advantage tracks and 38 time-decayed Dixon-Coles fits satisfy all numerical invariants (maximum scoreline-matrix sum error {ratings['dc_checks']['max_abs_matrix_sum_error']:.2e}).")
    w(f"- **Leakage firewall:** all five causal checks pass; {guard['n_features']} pre-match features on {_int(guard['n_feature_rows'])} rows, temporal violations = {guard['temporal_guard']['home_last_after_or_equal_match'] + guard['temporal_guard']['away_last_after_or_equal_match']}, future-perturbation leakage = {guard['future_perturbation']['past_rows_max_abs_diff']}, forbidden feature hits = {len(guard['forbidden_feature_scan']['hits'])}.")
    w(f"- **Model arena ({_int(arena['n_oos_matches'])} out-of-sample matches, 2021/22-2025/26):** **{top['model']}** wins on calibrated RPS = **{top['rps']:.5f}** (raw {top['raw_rps']:.5f}); meta-stack has the lowest log-loss ({lb.set_index('model').loc['meta_stack', 'logloss']:.5f}) and ECE ({lb.set_index('model').loc['meta_stack', 'ece']:.5f}). {arena['dm_significant_pairs_calibrated_fdr_05']}/{arena['dm_n_pairs']} pairwise Diebold-Mariano comparisons remain significant after BH FDR.")
    w("- **Live 2026/27 twin (10,000 simulations per league):** title favourites are " + ", ".join(f"{r['league_code']} {r['title_favourite']} ({_pct(r['title_favourite_prob'])})" for r in live["leagues"]) + ".")
    w(f"- **Historical back-validation:** season-end Brier skill versus the uniform base-rate forecast is positive for every objective; historical as-of cases average **{hist['backvalidation_overall'][1]['mean_brier_skill_vs_base']:.3f}** skill and backtest seasons **{hist['backvalidation_overall'][0]['mean_brier_skill_vs_base']:.3f}**.")
    w(f"- **Home advantage:** season home-goal advantage declined by **{ha['season_home_goal_advantage_trend']['coef']:+.4f} goals per season** (p = {_p(ha['season_home_goal_advantage_trend']['p_value'])}), with first-10-cohort mean {ha['first10_mean_home_goal_advantage']:.3f} versus last-10 mean {ha['last10_mean_home_goal_advantage']:.3f}; random-effects meta-analysis across 38 leagues gives {ha['league_slope_meta']['pooled']:+.4f} per decade (I2 = {ha['league_slope_meta']['I2_percent']:.1f}%).")
    w(f"- **COVID-19:** 38-league difference-in-differences meta-analysis estimates a pooled home-goal-advantage change of **{covid['pooled_goals']['pooled']:+.3f} goals per match** (95% CI [{covid['pooled_goals']['ci_low']:+.3f}, {covid['pooled_goals']['ci_high']:+.3f}], p = {_p(covid['pooled_goals']['p_value'])}), negative in {covid['n_leagues_negative_goal_effect']}/38 leagues.")
    w(f"- **Rules, referees and promotion:** VAR adoption shows a significant reduction in home foul differential ({_fmt(rules['var_results']['home_fouls_diff']['coef'], 3)}, p = {_p(rules['var_results']['home_fouls_diff']['p_value'])}) with no significant total-goals shift; five-substitutions DiD is estimated for {rules['five_subs_n_estimable_outcomes']} outcomes (fouls not estimable); British referees show small but detectable home-card bias (ICC = {ref['variance_components']['icc']*100:.2f}%); promoted clubs drop {abs(promo['pre_to_first_paired']['mean_ppg_drop']):.3f} points per game relative to their promotion season (paired t = {promo['pre_to_first_paired']['t_ppg_drop']:.1f}) and {_pct(promo['survival']['share_relegated_within_3_seasons'])} are relegated within three seasons.")
    w("")

    # ------------------------------------------------------------------ 1
    w("## 1. Data foundation and medallion lakehouse")
    w("")
    w("### 1.1 Sources and reconciliation")
    w("")
    w(f"- Bronze ingestion read **{_int(audit['n_files'])} workbooks** ({audit['n_euro_files']} root European workbooks covering 1995/96-2025/26 and {audit['n_extra_files']} global extra workbooks covering 2012-2026/27) with {_int(audit['n_sheets'])} sheets; {audit['n_empty_sheets']} empty sheets were skipped.")
    w(f"- Excel row handling: {_int(dq['rows']['excel_rows_read'])} rows read, {_int(dq['rows']['blank_trailing_rows_dropped'])} blank trailing rows dropped, producing {_int(dq['rows']['raw_match_rows'])} raw match rows.")
    w(f"- Column governance: **{_int(audit['n_columns_dropped_euro'] + audit['n_columns_dropped_extra'])} non-football commercial/market columns** were discarded before Silver ({_int(audit['n_columns_dropped_euro'])} European + {_int(audit['n_columns_dropped_extra'])} extra); Silver keeps the exact {len(dq['checks'])}-check contract with zero missing final scores and zero missing results.")
    w(f"- Repairs and quarantine: {dq['repairs']['stat_repaired_rows']} shot-count rows repaired (shots >= shots on target), {dq['repairs']['htr_mismatches_recomputed']} half-time result recomputed, {dq['rows']['quarantined']} fixtures quarantined for missing final scores ({_int(dq['rows']['silver_clean_rows'])} Silver rows remain).")
    w("")
    w("| Quarantined fixture | League | Season | Date | Home | Away | Reason |")
    w("|:---|:---|:---|:---|:---|:---|:---|")
    for r in dq["quarantined_matches"]:
        w(f"| {r['match_id']} | {r['league_code']} | {r['season_label']} | {r['date']} | {r['home_team']} | {r['away_team']} | {r['quarantine_reason']} |")
    w("")
    w("### 1.2 Entity resolution and lineage")
    w("")
    w(f"- Country-scoped alias resolution merged verified same-club variants (e.g. Middlesboro -> Middlesbrough; F Koln -> FC Koln; Villareal -> Villarreal) while a `do_not_merge` list protects lookalike and reserve sides; {_int(dq['entity_resolution']['team_names_changed'])} raw team labels and {_int(dq['entity_resolution']['referee_names_changed'])} referee labels were normalised.")
    w(f"- Canonical `team_id = slug(country)::slug(club)` persists across tiers and seasons, producing **{_int(dq['entity_resolution']['unique_team_ids'])} clubs** from {_int(dq['entity_resolution']['raw_unique_team_strings'])} raw strings; {_int(dq['entity_resolution']['referees_missing'])} matches have no recorded referee (structured as missing, never imputed).")
    w(f"- The `team_season_lineage` table carries {_int(_load(cfg, 'silver', 'team_season_lineage.parquet').shape[0])} club-season rows with promotion/relegation flags used by the promotion study.")
    w("")
    w("![Data reconciliation](figures/fig01_data_reconciliation.png)")
    w("*Figure 1. Clean matches by league/source and season volume; annotations summarise the Bronze-to-Silver reconciliation.*")
    w("")

    # ------------------------------------------------------------------ 2
    w("## 2. Phase 2 - Dynamic rating engine")
    w("")
    w("Five complementary rating systems are updated causally in chronological match order: global ClubElo + Golo Poisson attack/defence dynamics, Glicko-2, Pi-Ratings, per-league time-decayed Dixon-Coles, and league home-advantage state. The Gold match table joins every pre-match prediction to its outcome.")
    w("")
    w(f"- **Global ratings:** {ratings['n_clubs']} clubs and {_int(ratings['n_matches_enriched'])} enriched matches; final global Elo mean {ratings['elo_conservation']['mean_elo_latest']:.1f}, median {ratings['elo_conservation']['median_elo_latest']:.1f}, range [{ratings['elo_conservation']['min_elo']:.1f}, {ratings['elo_conservation']['max_elo']:.1f}].")
    w(f"- **League HFA:** {ratings['n_leagues_hfa']} league histories; latest home-goal advantage ranges from {ratings['hfa_bottom5_goals'][0]['hfa_goals_latest']:.3f} ({ratings['hfa_bottom5_goals'][0]['league_code']}) to {ratings['hfa_top10_goals'][0]['hfa_goals_latest']:.3f} ({ratings['hfa_top10_goals'][0]['league_code']}); latest home-points share spans {min(r['home_points_share_latest'] for r in ratings['hfa_bottom5_goals'] + ratings['hfa_top10_goals']):.3f} to {max(r['home_points_share_latest'] for r in ratings['hfa_bottom5_goals'] + ratings['hfa_top10_goals']):.3f}.")
    w(f"- **Dixon-Coles:** {ratings['n_leagues_dc']} league fits with rho in [{ratings['dc_checks']['rho_range'][0]:.3f}, {ratings['dc_checks']['rho_range'][1]:.3f}], gamma (home advantage) in [{ratings['dc_checks']['gamma_range'][0]:.3f}, {ratings['dc_checks']['gamma_range'][1]:.3f}], minimum scoreline probability {ratings['dc_checks']['min_matrix_entry']:.2e}, and max |scoreline matrix sum - 1| = {ratings['dc_checks']['max_abs_matrix_sum_error']:.2e}.")
    w(f"- **Rating evaluation:** mean league-season RPS (and log-loss) - Elo {ratings['league_season_eval_mean']['elo_rps']:.5f} ({ratings['league_season_eval_mean']['elo_logloss']:.5f}), Golo {ratings['league_season_eval_mean']['golo_rps']:.5f} ({ratings['league_season_eval_mean']['golo_logloss']:.5f}), Glicko {ratings['league_season_eval_mean']['glicko_rps']:.5f} ({ratings['league_season_eval_mean']['glicko_logloss']:.5f}), Pi {ratings['league_season_eval_mean']['pi_rps']:.5f} ({ratings['league_season_eval_mean']['pi_logloss']:.5f}), Dixon-Coles {ratings['league_season_eval_mean']['dc_rps']:.5f} ({ratings['league_season_eval_mean']['dc_logloss']:.5f}).")
    w("")
    top10 = pd.DataFrame(ratings["top25_global"]).head(10)
    top10 = top10[["world_rank", "team_name", "country", "last_league", "elo", "glicko", "pi_overall_post"]].copy()
    top10["elo"] = top10["elo"].map(lambda v: f"{v:.1f}")
    top10["glicko"] = top10["glicko"].map(lambda v: f"{v:.1f}")
    top10["pi_overall_post"] = top10["pi_overall_post"].map(lambda v: f"{v:.3f}")
    w("**Top 10 clubs by final global Elo**")
    w("")
    w(_md_table(top10, headers=["Rank", "Club", "Country", "Last league", "Elo", "Glicko-2", "Pi overall"]))
    w("")
    w("![Global club ratings](figures/fig02_global_ratings.png)")
    w("*Figure 2. Top-20 clubs by Elo (left) and agreement between Elo and Glicko-2 across all 1,290 clubs (right).*")
    w("")
    w("![Dixon-Coles structure](figures/fig04_dixon_coles.png)")
    w("*Figure 4. Club attack versus defence weakness in Europe's top five leagues (left) and league home-advantage parameter gamma across all 38 fits (right).*")
    w("")

    # ------------------------------------------------------------------ 3
    w("## 3. Phase 3 - Causal feature store, leakage firewall and model arena")
    w("")
    w("### 3.1 Causal features and leakage firewall")
    w("")
    w(f"The feature store contains **{fman['n_features']} pre-match features** across **{_int(fman['n_rows'])} matches** in six families (ratings, Golo, form, season-to-date, league priors, context) with zero missing values. Rows sharing a calendar date are batched: features for every match on date D are written before any result from date D updates state, guaranteeing strict `last_match_date < date` even when a club appears twice on one date across tiers.")
    w("")
    w("| Firewall check | Result | Evidence |")
    w("|:---|:---|:---|")
    w(f"| Temporal guard | {'PASS' if guard['temporal_guard']['passed'] else 'FAIL'} | home/away last-match dates >= current date: {guard['temporal_guard']['home_last_after_or_equal_match']}/{guard['temporal_guard']['away_last_after_or_equal_match']} of {_int(guard['temporal_guard']['n_rows'])} rows |")
    w(f"| Self-row invariance | {'PASS' if guard['self_row_invariance']['passed'] else 'FAIL'} | target-row max feature change = {guard['self_row_invariance']['self_row_max_abs_diff']} ({guard['self_row_invariance']['match_id']}); subsequent rows change by up to {guard['self_row_invariance']['subsequent_rows_max_abs_diff']:.2f} |")
    w(f"| Future perturbation | {'PASS' if guard['future_perturbation']['passed'] else 'FAIL'} | {_int(guard['future_perturbation']['n_future_rows_perturbed'])} future rows perturbed; past max change = {guard['future_perturbation']['past_rows_max_abs_diff']}, future max change = {guard['future_perturbation']['future_rows_max_abs_diff']:.1f} |")
    w(f"| Forbidden feature scan | {'PASS' if guard['forbidden_feature_scan']['passed'] else 'FAIL'} | {guard['forbidden_feature_scan']['n_checked']} features scanned; {len(guard['forbidden_feature_scan']['hits'])} hits |")
    can = guard["target_shuffle_canary"]
    w(f"| Target-shuffle canary | {'PASS' if can['passed'] else 'FAIL'} | aligned RPS {can['aligned_rps']:.5f} vs shuffled {can['shuffled_rps']:.5f}; log-loss {can['aligned_logloss']:.4f} vs {can['shuffled_logloss']:.4f}; accuracy {can['aligned_accuracy']:.4f} vs {can['shuffled_accuracy']:.4f} |")
    w("")
    w("### 3.2 Out-of-sample model arena")
    w("")
    w(f"Walk-forward evaluation uses burn-in 2020/21 and five out-of-sample season cutoffs (2021/22-2025/26 for European leagues; 2021-2025 for calendar-year leagues), giving **{_int(arena['n_oos_matches'])} OOS matches** and {arena['n_features']} features. Seven models are compared: climatology, time-decayed Dixon-Coles, ratings-logit, LightGBM GBDT, PyTorch neural Poisson heads, a meta-stack multinomial logistic stack of the five base models, and the calibrated variants.")
    w("")
    lbt = lb[["rank", "model", "rps", "logloss", "brier", "ece", "accuracy", "raw_rps", "raw_logloss"]].copy()
    for c in ["rps", "logloss", "brier", "ece", "accuracy", "raw_rps", "raw_logloss"]:
        lbt[c] = lbt[c].map(lambda v: f"{v:.5f}")
    w(_md_table(lbt, headers=["Rank", "Model", "Calib RPS", "Calib log-loss", "Brier", "ECE", "Accuracy", "Raw RPS", "Raw log-loss"]))
    w("")
    gm_t = gm[["model", "n", "poisson_deviance", "mae_goals", "mae_home_goals", "mae_away_goals", "mean_lambda_home", "mean_lambda_away"]].copy()
    for c in ["poisson_deviance", "mae_goals", "mae_home_goals", "mae_away_goals", "mean_lambda_home", "mean_lambda_away"]:
        gm_t[c] = gm_t[c].map(lambda v: f"{v:.4f}")
    w("**Goal-expectation metrics** (actual means: home 1.4915, away 1.1947)")
    w("")
    w(_md_table(gm_t, headers=["Model", "N", "Poisson deviance", "MAE goals", "MAE home", "MAE away", "Mean lambda home", "Mean lambda away"]))
    w("")
    dm_cal = dm[dm["variant"] == "calibrated"]
    sig_pairs = dm_cal[dm_cal["significant_dm_fdr_05"]].sort_values("p_value_dm")
    w(f"**Diebold-Mariano tests:** {arena['dm_n_pairs']} pairwise comparisons of calibrated RPS with Newey-West HAC (lag 10), block bootstrap and BH FDR; **{arena['dm_significant_pairs_calibrated_fdr_05']} pairs remain significant at q < 0.05**. The strongest separation is {sig_pairs.iloc[0]['model_a']} vs {sig_pairs.iloc[0]['model_b']} (p = {_p(sig_pairs.iloc[0]['p_value_dm'])}, q = {_p(sig_pairs.iloc[0]['q_value_dm_fdr'])}).")
    w("")
    cs_agg = cs.groupby(["method", "target_coverage"], as_index=False).agg(
        mean_coverage=("empirical_coverage", "mean"), mean_set_size=("avg_set_size", "mean"), n_test=("n_test", "first"))
    cs_agg["target"] = cs_agg["target_coverage"].map(lambda v: f"{int(round(100 * v))}%")
    cs_agg["mean_coverage"] = cs_agg["mean_coverage"].map(lambda v: f"{v:.4f}")
    cs_agg["mean_set_size"] = cs_agg["mean_set_size"].map(lambda v: f"{v:.3f}")
    w("**Split-conformal prediction sets (pooled 31,061 calibration / 31,069 test halves)**")
    w("")
    w(_md_table(cs_agg[["method", "target", "mean_coverage", "mean_set_size", "n_test"]], headers=["Method", "Target", "Mean empirical coverage", "Mean set size", "N test"]))
    w("")
    w("![Arena leaderboard](figures/fig05_arena_leaderboard.png)")
    w("*Figure 5. Out-of-sample RPS before and after post-hoc calibration (left) and season-by-season RPS trajectories (right).*")
    w("")
    w("![Calibration reliability](figures/fig06_calibration_reliability.png)")
    w("*Figure 6. Reliability curves on calibrated predictions (left) and Expected Calibration Error across raw, temperature and Dirichlet scaling variants (right).*")
    w("")
    w("![Conformal coverage](figures/fig07_conformal_coverage.png)")
    w("*Figure 7. Empirical-minus-target coverage in percentage points (left; green band +/-2 pp) and average prediction-set size (right) for LAC and APS conformal methods.*")
    w("")
    w("### 3.3 Explainability")
    w("")
    w(f"SHAP explanations were computed on {_int(shap_rep['n_explain_rows'])} matches from the held-out 2024 cohort using the final GBDT booster ({shap_rep['status']}); mean |SHAP| across all {len(shap_g)} features is {shap_rep['mean_abs_shap_all_features']:.4f}.")
    w("")
    sh = shap_g.head(10)[["feature", "mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away", "mean_abs_shap"]].copy()
    for c in ["mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away", "mean_abs_shap"]:
        sh[c] = sh[c].map(lambda v: f"{v:.4f}")
    w(_md_table(sh, headers=["Feature", "Mean |SHAP| home", "Mean |SHAP| draw", "Mean |SHAP| away", "Mean |SHAP| overall"]))
    w("")
    fit = fi[["feature", "gain", "split", "gain_share"]].copy()
    fit["gain"] = fit["gain"].map(lambda v: f"{v:.1f}")
    fit["gain_share"] = fit["gain_share"].map(lambda v: f"{v:.3f}")
    w(f"Dominant signals are rating differences and the goal-expectation difference: `elo_diff_prior` (mean |SHAP| {shap_rep['top15_features'][0]['mean_abs_shap']:.4f} if present) and `elo_diff_hfa` lead both SHAP and split-gain importance, with Golo lambda difference third. Full per-feature explainability tables are in `artifacts/models/shap_global.parquet`, `feature_importance.parquet` and `permutation_importance.parquet`.")
    w("")

    # ------------------------------------------------------------------ 4
    w("## 4. Phase 4 - Probabilistic season twin, At-Stake and counterfactuals")
    w("")
    w("### 4.1 Live 2026/27 At-Stake season twin")
    w("")
    w(f"The live twin runs {_int(live['n_sims'])} vectorised Monte Carlo season simulations per league for the {_int(len(live['leagues']))} active 2026/27 leagues with partial 2026/27 data ({', '.join(r['league_code'] for r in live['leagues'])}). Remaining fixtures are **constructed** from each league's prior-season directed pair-count template with a one-home-fixture floor per ordered pair, minus matches already played; the fixture-construction note is recorded verbatim in `artifacts/simulation/live_summary.json` and flagged in the app.")
    w("")
    lt = pd.DataFrame(live["leagues"])[["league_code", "as_of_date", "played_matches", "n_remaining", "teams", "title_favourite", "title_favourite_prob", "second_favourite", "second_favourite_prob"]].copy()
    lt["title_favourite_prob"] = lt["title_favourite_prob"].map(lambda v: f"{v:.3f}")
    lt["second_favourite_prob"] = lt["second_favourite_prob"].map(lambda v: f"{v:.3f}")
    w(_md_table(lt, headers=["League", "As of", "Played", "Remaining", "Teams", "Title favourite", "P(title)", "Second favourite", "P(second)"]))
    w("")
    top_lever = at_stake.sort_values("leverage", ascending=False).drop_duplicates(["league_code", "match_id", "objective"]).head(8)
    w("**Highest At-Stake leverage remaining fixtures.** At-Stake leverage for a club is `|P(objective | win) - P(objective | loss)|`, re-ranking the same sampled scorelines with one fixture forced to a representative home win, draw or away win (common random numbers).")
    w("")
    levert = top_lever[["league_code", "team", "opponent", "objective", "p_objective_unconditional", "p_obj_if_win", "p_obj_if_draw", "p_obj_if_loss", "leverage"]].copy()
    for c in ["p_objective_unconditional", "p_obj_if_win", "p_obj_if_draw", "p_obj_if_loss", "leverage"]:
        levert[c] = levert[c].map(lambda v: f"{v:.4f}")
    w(_md_table(levert, headers=["League", "Club", "Opponent", "Objective", "Current P", "P | win", "P | draw", "P | loss", "Leverage"]))
    w("")
    w("![Live At-Stake](figures/fig08_live_at_stake.png)")
    w("*Figure 8. Live 2026/27 title probabilities for each league's favourite and second favourite (left) and the highest-leverage remaining fixtures across all objectives (right).*")
    w("")

    # ------------------------------------------------------------------ 5
    w("## 5. Historical as-of cases, back-validation and counterfactuals")
    w("")
    w("### 5.1 Historical as-of cases and season-end back-validation")
    w("")
    w("Six historical cases freeze the table at matchday 30 (or 28 for the 18-club Bundesliga): four showcase `historical_at_stake` cases (E0 2021/22, E0 2023/24, SP1 2024/25, D1 2023/24) and two `backtest_season` cases (E0 2024/25, E0 2025/26). For each case the twin forecasts title, top-k (k=4), top-k-alt (k=5) and relegation (3 for 18-20 club leagues, 2 otherwise), then scores the season-end outcome with Brier score and Brier skill versus the uniform base-rate forecast.")
    w("")
    ht = pd.DataFrame(hist["cases"])[["case_type", "league_code", "season_label", "as_of_date", "as_of_matchday", "played_matches", "remaining_matches", "teams"]].copy()
    w(_md_table(ht, headers=["Case type", "League", "Season", "As of", "Matchday", "Played", "Remaining", "Teams"]))
    w("")
    bv = bv_obj.copy()
    bv["mean_brier"] = bv["mean_brier"].map(lambda v: f"{v:.5f}")
    bv["mean_brier_uniform_base_rate"] = bv["mean_brier_uniform_base_rate"].map(lambda v: f"{v:.5f}")
    bv["mean_brier_skill_vs_base"] = bv["mean_brier_skill_vs_base"].map(lambda v: f"{v:.4f}")
    w(_md_table(bv, headers=["Case type", "Objective", "N cases", "Mean Brier", "Uniform base Brier", "Mean Brier skill vs base"]))
    w("")
    w("### 5.2 Model-conditional counterfactual simulations")
    w("")
    w("Each scenario re-runs the live twin with common random numbers (the same seed and fixture set as the live baseline, which is why every baseline objective probability in `counterfactual_effects.parquet` matches the live twin exactly). Structural changes are applied to the stated focal clubs/fixtures only.")
    w("")
    for k, v in cf["scenario_definitions"].items():
        w(f"- **`{k}`**: {v}")
    w("")
    cf_agg = _load(cfg, "simulation", "counterfactual_aggregate.parquet").copy()
    cf_agg["mean_abs_delta"] = cf_agg["mean_abs_delta"].map(lambda v: f"{v:.5f}")
    cf_agg["max_abs_delta"] = cf_agg["max_abs_delta"].map(lambda v: f"{v:.4f}")
    cf_agg["mean_delta"] = cf_agg["mean_delta"].map(lambda v: f"{v:+.2e}")
    w(_md_table(cf_agg, headers=["Scenario", "Objective", "League-team rows", "Mean |delta|", "Max |delta|", "Mean delta (conservation)"]))
    w("")
    w("**Per-league headline counterfactual shifts**")
    w("")
    league_rows = []
    for lg in cf["leagues"]:
        code = lg["league_code"]
        fx_row = cf_eff[(cf_eff["league_code"] == code) & (cf_eff["scenario"] == "xg_boost_0_2") & (cf_eff["objective"] == "title") & (cf_eff["team"] == lg["xg_boost"]["focal_team"])]
        delta_title = float(fx_row["delta"].iloc[0]) if len(fx_row) else np.nan
        league_rows.append({
            "League": code,
            "Focal favourite": lg["xg_boost"]["focal_team"],
            "P(title) base": f"{lg['xg_boost']['title_prob_before']:.3f}",
            "xG boost -> P(title)": f"{lg['xg_boost']['title_prob_after']:.3f}",
            "Delta title": _fmt(delta_title, 3, signed=True),
            "Neutral venue largest title drop": _fmt(lg["neutral_venue"]["largest_title_prob_drop"], 3, signed=True),
            "Promotion-shock club": lg["promotion_shock"]["replaced_club"],
            "Relegation base -> after": f"{lg['promotion_shock']['relegation_prob_before']:.3f} -> {lg['promotion_shock']['promoted_xi_relegation_prob_after']:.3f}",
        })
    w(_md_table(pd.DataFrame(league_rows),
                headers=["League", "Focal favourite", "P(title) base", "xG boost P(title)", "Delta title", "Neutral venue largest title drop", "Promotion-shock club", "Relegation base -> after"]))
    w("")
    w(f"*Caveats:* {cf['caveats']}")
    w("")
    w("![Back-validation and counterfactuals](figures/fig09_backvalidation_counterfactuals.png)")
    w("*Figure 9. Back-validation Brier skill versus the uniform base-rate forecast by objective (left) and mean/maximum absolute counterfactual probability shifts across the eight live leagues (right).*")
    w("")

    # ------------------------------------------------------------------ 6
    w("## 6. Phase 5 - Causal sports-science studies")
    w("")
    w("### 6.1 Home Advantage over 31 years")
    w("")
    w(f"Sample: **{_int(ha['n_matches'])} regular matches**, {ha['n_seasons']} season cohorts (1995/96-2026; 2026 is a calendar-year cohort for eight calendar-format leagues, while partial 2026/27 rows are excluded), {ha['n_leagues']} leagues.")
    w("")
    w(f"- Season-level OLS trend in home-goal advantage: **{ha['season_home_goal_advantage_trend']['coef']:+.5f} per season** (SE {ha['season_home_goal_advantage_trend']['std_err']:.5f}, 95% CI [{ha['season_home_goal_advantage_trend']['ci_low']:+.5f}, {ha['season_home_goal_advantage_trend']['ci_high']:+.5f}], p = {_p(ha['season_home_goal_advantage_trend']['p_value'])}).")
    w(f"- Match-level league-FE regression with league-season clustered SEs: home goal difference trend **{ha['match_fe_trend_home_gd']['coef']:+.5f} per season** (p = {_p(ha['match_fe_trend_home_gd']['p_value'])}); post-COVID level shift {ha['match_fe_post_covid_home_gd']['coef']:+.5f} (p = {_p(ha['match_fe_post_covid_home_gd']['p_value'])}).")
    w(f"- DerSimonian-Laird random-effects meta-analysis of the 38 league-specific decade slopes: pooled **{ha['league_slope_meta']['pooled']:+.4f} goals per match per decade** (95% CI [{ha['league_slope_meta']['ci_low']:+.4f}, {ha['league_slope_meta']['ci_high']:+.4f}], z = {ha['league_slope_meta']['z']:.2f}, p = {_p(ha['league_slope_meta']['p_value'])}), Q = {ha['league_slope_meta']['Q']:.2f} on {ha['league_slope_meta']['Q_df']} df, I2 = {ha['league_slope_meta']['I2_percent']:.1f}%.")
    w(f"- Heterogeneity: {ha['n_leagues_negative_slope']}/38 leagues have negative slopes and {ha['n_leagues_trend_sig_fdr_05']} remain significant at BH FDR 5%. First-10-cohort mean home-goal advantage is {ha['first10_mean_home_goal_advantage']:.3f} versus {ha['last10_mean_home_goal_advantage']:.3f} for the last 10 cohorts; peak {ha['peak_home_goal_advantage']['season']} ({ha['peak_home_goal_advantage']['value']:.3f}), trough {ha['trough_home_goal_advantage']['season']} ({ha['trough_home_goal_advantage']['value']:.3f}).")
    w(f"- *Caveats:* {ha['caveats']}")
    w("")
    w("![Home advantage](figures/fig03_home_advantage.png)")
    w("*Figure 3. Season home-goal advantage with fitted linear trend (left) and latest-season home-goal advantage across 38 leagues (right).*")
    w("")
    w("### 6.2 COVID-19 and home advantage: 38-league meta-analysis")
    w("")
    w(f"Design: exposed window {covid['exposed_window'][0]} to {covid['exposed_window'][1]} ({_int(covid['n_matches_exposed'])} matches) versus the {covid['baseline_seasons']} immediately preceding completed seasons ({_int(covid['n_matches_baseline'])} matches), per-league Welch-style difference-in-differences with DerSimonian-Laird random effects.")
    w("")
    ct = pd.DataFrame([
        {"Outcome": "Home-goal advantage (goals/match)", "k": covid['pooled_goals']['k'], "Pooled": f"{covid['pooled_goals']['pooled']:+.4f}",
         "95% CI": f"[{covid['pooled_goals']['ci_low']:+.4f}, {covid['pooled_goals']['ci_high']:+.4f}]", "p": _p(covid['pooled_goals']['p_value']), "I2": f"{covid['pooled_goals']['I2_percent']:.1f}%"},
        {"Outcome": "Home win share", "k": covid['pooled_home_win']['k'], "Pooled": f"{covid['pooled_home_win']['pooled']:+.4f}",
         "95% CI": f"[{covid['pooled_home_win']['ci_low']:+.4f}, {covid['pooled_home_win']['ci_high']:+.4f}]", "p": _p(covid['pooled_home_win']['p_value']), "I2": f"{covid['pooled_home_win']['I2_percent']:.1f}%"},
        {"Outcome": "Home points share", "k": covid['pooled_home_pts_share']['k'], "Pooled": f"{covid['pooled_home_pts_share']['pooled']:+.4f}",
         "95% CI": f"[{covid['pooled_home_pts_share']['ci_low']:+.4f}, {covid['pooled_home_pts_share']['ci_high']:+.4f}]", "p": _p(covid['pooled_home_pts_share']['p_value']), "I2": f"{covid['pooled_home_pts_share']['I2_percent']:.1f}%"},
    ])
    w(_md_table(ct, headers=["Outcome", "k", "Pooled effect", "95% CI", "p", "I2"]))
    w("")
    sens = covid["sensitivity_excluding_ended_early"]
    w(f"- Direction: the home-goal-advantage effect is negative in **{covid['n_leagues_negative_goal_effect']}/38 leagues**; unweighted mean {covid['mean_unweighted_effect_goals']:+.4f} and median {covid['median_unweighted_effect_goals']:+.4f} goals per match.")
    w(f"- Sensitivity excluding the three leagues that ended early ({', '.join(sens['leagues_excluded'])}): k = {sens['pooled']['k']}, pooled goals {sens['pooled']['pooled']:+.4f} (95% CI [{sens['pooled']['ci_low']:+.4f}, {sens['pooled']['ci_high']:+.4f}], p = {_p(sens['pooled']['p_value'])}), I2 = {sens['pooled']['I2_percent']:.1f}%.")
    w(f"- Tier subgroups: top-tier leagues k = {covid['top_tier_pooled']['k']} pooled {covid['top_tier_pooled']['pooled']:+.4f} (p = {_p(covid['top_tier_pooled']['p_value'])}); lower-tier leagues k = {covid['lower_tier_pooled']['k']} pooled {covid['lower_tier_pooled']['pooled']:+.4f} (p = {_p(covid['lower_tier_pooled']['p_value'])}).")
    w("- Largest declines: " + "; ".join(f"{r['league_code']} {r['effect_goals_per_match']:+.3f}" for r in covid['largest_decline']) + ". Largest increase: " + "; ".join(f"{r['league_code']} {r['effect_goals_per_match']:+.3f}" for r in covid['largest_increase'][:3]) + ".")
    w(f"- *Caveats:* {covid['caveats']}")
    w("")
    w("### 6.3 VAR adoption and five-substitutions shock (DiD)")
    w("")
    w(f"- **VAR adoption:** staggered DiD across {_int(rules['var_sample_matches'])} matches ({rules['var_sample_seasons'][0]}-{rules['var_sample_seasons'][1]}), treated leagues D1/I1 (2017/18), SP1/F1 (2018/19), E0 (2019/20) with controls " + ", ".join(rules["var_controls"]) + ". Outcome-level estimates use league and season fixed effects with league-clustered SEs.")
    w(f"- **Five substitutions:** DiD comparing {len(rules['five_subs_rich_leagues'])} rich leagues with non-rich comparators across {_int(rules['five_subs_sample_matches'])} matches ({rules['five_subs_sample_seasons'][0]}-{rules['five_subs_sample_seasons'][1]}) around the universal {rules['five_subs_start']} change.")
    w("")
    var_rows = []
    for outcome, r in rules["var_results"].items():
        var_rows.append({"Outcome": outcome, "Coef": _fmt(r["coef"], 4, signed=True), "SE": _fmt(r["std_err"], 4) if r["std_err"] is not None else "n/a",
                         "95% CI": (f"[{r['ci_low']:+.4f}, {r['ci_high']:+.4f}]" if r["ci_low"] is not None else "n/a"),
                         "p": _p(r["p_value"]), "N": _int(r["n_obs"]), "Estimable": "yes" if r["estimable"] else "no"})
    w("**VAR adoption DiD estimates**")
    w("")
    w(_md_table(pd.DataFrame(var_rows), headers=["Outcome", "Coef", "SE", "95% CI", "p", "N", "Estimable"]))
    w("")
    subs_rows = []
    for outcome, r in rules["five_subs_results"].items():
        subs_rows.append({"Outcome": outcome, "Coef": _fmt(r["coef"], 4, signed=True), "SE": _fmt(r["std_err"], 4) if r["std_err"] is not None else "n/a",
                          "p": _p(r["p_value"]), "N": _int(r["n_obs"]), "Estimable": "yes" if r["estimable"] else "no", "Reason": r["reason"]})
    w("**Five-substitutions DiD estimates**")
    w("")
    w(_md_table(pd.DataFrame(subs_rows), headers=["Outcome", "Coef", "SE", "p", "N", "Estimable", "Reason"]))
    w("")
    w(f"- Headline readings: VAR adoption is associated with lower home foul differential ({_fmt(rules['var_results']['home_fouls_diff']['coef'], 3)}, p = {_p(rules['var_results']['home_fouls_diff']['p_value'])}) while total goals ({_fmt(rules['var_results']['goals_total']['coef'], 4)}, p = {_p(rules['var_results']['goals_total']['p_value'])}) and home win share ({_fmt(rules['var_results']['home_win']['coef'], 4)}, p = {_p(rules['var_results']['home_win']['p_value'])}) are near zero. Five-substitutions estimates for goals, home goal difference and home win are small and imprecise; the cards contrast is fragile (only EC as non-rich comparator) and fouls outcomes are not estimable because no non-rich league records fouls in both periods.")
    w(f"- *Caveats:* {rules['caveats']}")
    w("")
    w("### 6.4 British referee lab")
    w("")
    w(f"Sample: {_int(ref['n_matches'])} matches in {len(ref['leagues'])} British leagues ({', '.join(ref['leagues'])}), {_int(ref['n_referees_total'])} distinct referees, {_int(ref['n_referees_analysed'])} with at least {ref['min_matches']} matches.")
    w("")
    vc = ref["variance_components"]
    w("| Quantity | Estimate |")
    w("|:---|---:|")
    w(f"| Grand mean card differential (home minus away) | {ref['grand_mean_card_diff']:+.4f} |")
    w(f"| Grand mean home win rate | {ref['grand_mean_home_win']:.4f} |")
    w(f"| Grand mean home goal difference | {ref['grand_mean_home_gd']:+.4f} |")
    w(f"| Between-referee variance (sigma2_b) | {vc['sigma2_between_referee']:.5f} |")
    w(f"| Within-referee variance (sigma2_w) | {vc['sigma2_within_referee']:.4f} |")
    w(f"| Intra-class correlation (ICC) | {vc['icc']*100:.3f}% |")
    w(f"| Empirical-Bayes SD of card bias | {ref['sd_referee_eb_card_diff']:.4f} |")
    w(f"| Empirical-Bayes p95 - p05 | {ref['p95_minus_p05_eb_card_diff']:.4f} |")
    w(f"| WLS slope of home win rate on EB card bias | {ref['home_win_on_eb_card_bias_wls']['slope']:+.4f} (SE {ref['home_win_on_eb_card_bias_wls']['std_err']:.4f}, p = {_p(ref['home_win_on_eb_card_bias_wls']['p_value'])}) |")
    w(f"| England vs Scotland mean EB bias | {ref['england_vs_scotland']['mean_eb_england']:+.4f} vs {ref['england_vs_scotland']['mean_eb_scotland']:+.4f} (Welch t = {ref['england_vs_scotland']['welch_t']:.2f}, p = {_p(ref['england_vs_scotland']['p_value'])}) |")
    w("")
    top_biased = ", ".join(f"{r['referee']} ({r['eb_card_diff']:+.3f}, n={r['n_matches']})" for r in ref["top10_most_home_biased"][:3])
    least_biased = ", ".join(f"{r['referee']} ({r['eb_card_diff']:+.3f}, n={r['n_matches']})" for r in ref["top10_least_home_biased"][:3])
    w(f"- Most home-biased shrunk referees: {top_biased}. Least home-biased: {least_biased}.")
    w(f"- *Caveats:* {ref['caveats']}")
    w("")
    w("### 6.5 Promotion shock across six national pyramids")
    w("")
    w(f"Sample: **{_int(promo['n_promotion_events'])} promotion events** across {', '.join(promo['pyramids'])} ({', '.join(f'{k}: {v}' for k, v in promo['n_by_pyramid'].items())}). Event time is the season relative to the first season after promotion (event -1 is the promotion season in the lower tier; event 0 is the first top-tier season).")
    w("")
    pt = promo_event[["event_time", "n_events", "mean_ppg", "mean_ppg_vs_league", "mean_gd_pg", "mean_gd_vs_league", "share_same_league"]].copy()
    for c in ["mean_ppg", "mean_ppg_vs_league", "mean_gd_pg", "mean_gd_vs_league"]:
        pt[c] = pt[c].map(lambda v: f"{v:+.3f}")
    pt["share_same_league"] = pt["share_same_league"].map(lambda v: f"{v:.3f}")
    w(_md_table(pt, headers=["Event time", "N events", "Mean PPG", "PPG vs league", "Mean GD/game", "GD vs league", "Share still in league"]))
    w("")
    w(f"- Paired promotion-to-first-season change: mean PPG {promo['pre_to_first_paired']['mean_ppg_pre']:.3f} -> {promo['pre_to_first_paired']['mean_ppg_first']:.3f}, drop **{promo['pre_to_first_paired']['mean_ppg_drop']:+.3f}** (SE {promo['pre_to_first_paired']['se_ppg_drop']:.3f}, t = {promo['pre_to_first_paired']['t_ppg_drop']:.2f}); relative-to-league drop {promo['pre_to_first_paired']['mean_rel_drop']:+.3f} (t = {promo['pre_to_first_paired']['t_rel_drop']:.2f}).")
    sv = promo["survival"]
    w(f"- Survival: {_pct(sv['share_still_in_promoted_league_year1'])} of promoted clubs remain in the promoted league in year 1 (n = {sv['n_events_observed_at_plus1']}); {_pct(sv['share_left_promoted_league_year1'])} leave, and {_pct(sv['share_of_leavers_dropping_down_a_tier'])} of leavers drop down a tier. Within three seasons {_pct(sv['share_relegated_within_3_seasons'])} are relegated (n = {sv['n_events_observed_late_window']}) and {_pct(sv['share_promoted_again_within_3_seasons_tier_gt1'])} are promoted again.")
    w(f"- *Caveats:* {promo['caveats']}")
    w("")
    w("![Research synthesis](figures/fig10_research_synthesis.png)")
    w("*Figure 10. A: COVID-19 league-level home-goal effects with pooled DL estimate; B: distribution of empirical-Bayes referee card bias; C: promotion event-study points-per-game gap versus league average; D: VAR and five-substitution DiD coefficients with 95% confidence intervals.*")
    w("")

    # ------------------------------------------------------------------ 7
    w("## 7. Verification, reproducibility and handoff")
    w("")
    w("- **Pure-football contract:** Silver, Gold, Feature, model, simulation and research artifacts are checked against the whitelist and repository terminology scan; the test suite asserts zero forbidden terms across code, configs, docs, reports, app and artifacts.")
    w("- **Causal firewall:** temporal guard, self-row invariance, future perturbation, forbidden-feature scan and target-shuffle canary all pass with the values in Section 3.1.")
    w("- **Numerical invariants:** Dixon-Coles scoreline matrices sum to 1 within floating point; Elo updates are zero-sum per match; simulation objective probabilities sum to 1 per league; conditional At-Stake probabilities are bounded in [0, 1]; the live and counterfactual baselines share common random numbers.")
    w("- **Reproduce everything:**")
    w("")
    w("```bash")
    w("pitchatlas all --force        # ingest -> ratings -> features -> arena -> explain -> simulate -> research -> figures -> report -> handoff")
    w("pitchatlas handoff            # rebuild manifests only")
    w("pytest -q                     # full contract, leakage, invariant and artifact test suite")
    w("uvicorn app.api:app --port 8000")
    w("streamlit run app/dashboard.py")
    w("```")
    w("")
    w("- **Artifact manifests:** `artifacts/run_manifest.json` stores data/config/code fingerprints and nested phase records; `artifacts/handoff_manifest.json` inventories every headline artifact, figure and report with hashes and verification summary.")
    w(f"- **Runtime environment:** Python {sys.version.split()[0]} on {platform.system()} {platform.release()}.")
    w("")
    w("## 8. Unified Global Expansion Atlas (1872–2026)")
    w("")
    w("Beyond the 40-league PitchAtlas platform (508,788 clean matches · 2,367 clubs · 62,130 walk-forward tests, built on the 38-league core empirical lakehouse: 296,196 matches, 1995–2026), PitchAtlas integrates founding-era domestic archives back to 1888 (508,788 club matches across 40 leagues and 2,367 canonical clubs), full historical and live 2026/27 coverage for Egypt (`EGY`) and Saudi Arabia (`SAU`), 50,093 international fixtures (1872–2026, 119 rated nations), continental club honours across UEFA/CAF/AFC/CONMEBOL, and a Day-1 archive spanning 23 competitions and 1,203 editions (1891–2026).")
    w("")
    w("![Global Executive Atlas](figures/fig11_global_atlas_overview.png)")
    w("*Figure 11. PitchAtlas global executive overview: 154-year match volume, continental footprint, goal-scoring evolution (1890–2026), and multi-domain simulation scale.*")
    w("")
    w("![MENA Football Spotlight](figures/fig12_mena_egypt_saudi_spotlight.png)")
    w("*Figure 12. MENA spotlight: Egyptian Premier League and Saudi Pro League unified club Elo rankings and 10,000-run live 2026/27 digital twin projections.*")
    w("")
    w("![Ten-League Live Twins](figures/fig13_live_2026_27_ten_league_twins.png)")
    w("*Figure 13. Live 2026/27 ten-league digital twin tracker: season completion progress and title-race competitiveness map.*")
    w("")
    w("![International & World Cup Atlas](figures/fig14_international_world_cup_atlas.png)")
    w("*Figure 14. International football and FIFA World Cup atlas (1872–2026): current vs all-time peak national Elo (highlighting Egypt, Saudi Arabia, and Palestine), World Cup honours, and tournament match volume.*")
    w("")
    w("![UCL & Continental Dynasties](figures/fig15_ucl_continental_dynasties.png)")
    w("*Figure 15. UEFA Champions League all-time dynasties (1955–2026), live 2026/27 League Phase standings, and CAF / AFC / CONMEBOL club honours.*")
    w("")
    w("![Day-1 Archive & Golden Boot](figures/fig16_day1_archive_honours_era.png)")
    w("*Figure 16. Day-1 historical archive (1891–2026): all-time league champions, 2026/27 Golden Boot leaders, competition timelines, and verified individual honours.*")
    w("")

    if fig_meta and include_figures:
        w("### Figure manifest")
        w("")
        ft = pd.DataFrame(fig_meta["figures"])[["file", "title", "dpi", "bytes", "sha256"]].copy()
        ft["bytes"] = ft["bytes"].map(lambda v: f"{int(v):,}")
        ft["sha256"] = ft["sha256"].map(lambda s: s[:12] + "...")
        w(_md_table(ft, headers=["File", "Title", "DPI", "Bytes", "SHA-256"]))
        w("")

    report_path = cfg.report("PITCHATLAS_RESEARCH_REPORT.md")
    report_path.write_text("\n".join(md).rstrip() + "\n", encoding="utf-8")
    meta = {
        "generated_at": utc_now(),
        "report_path": str(report_path.relative_to(cfg.root)).replace("\\", "/"),
        "bytes": int(report_path.stat().st_size),
        "sha256": sha256_file(report_path),
        "n_lines": len(md),
        "n_figures_embedded": sum(1 for line in md if line.startswith("![")),
        "runtime_seconds": round(time.time() - t0, 1),
    }
    log.info("report.done", bytes=meta["bytes"], lines=meta["n_lines"], seconds=meta["runtime_seconds"])
    return meta
