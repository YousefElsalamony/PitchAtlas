"""Read-only FastAPI artifact API for PitchAtlas.

Every endpoint serves precomputed Parquet/JSON/Markdown artifacts from ``artifacts/`` and
``reports/``; the API never fits models, mutates artifacts or reads the source workbooks.
Run with ``uvicorn app.api:app --port 8000`` from the repository root.

All responses are validated by Pydantic response models and all artifact reads are cached
by file modification time.
"""

from __future__ import annotations

import copy
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app.expansion_bridge import attach_expansion_bridge
from pitchatlas.config import get_config
from pitchatlas.ingest.contracts import mask_forbidden_terms
from pitchatlas.utils import clean_json, load_json, sha256_file

API_VERSION = "1.0.0"

ENDPOINTS = (
    "/health",
    "/manifest",
    "/leagues",
    "/ratings/summary",
    "/ratings/top",
    "/ratings/hfa",
    "/features/leakage",
    "/arena/leaderboard",
    "/arena/summary",
    "/arena/dm",
    "/arena/conformal",
    "/arena/goal-metrics",
    "/explain/shap",
    "/simulation/live",
    "/simulation/live/table/{league_code}",
    "/simulation/live/at-stake",
    "/simulation/historical",
    "/simulation/backvalidation",
    "/simulation/counterfactuals",
    "/simulation/counterfactuals/effects",
    "/research/home-advantage",
    "/research/covid",
    "/research/rules",
    "/research/referee",
    "/research/promotion",
    "/research/summary",
    "/report",
    "/report/figures",
    "/report/figures/{filename}",
)

TAGS_METADATA = [
    {"name": "System", "description": "Service discovery, health and run-manifest metadata."},
    {"name": "Leagues & Ratings", "description": "League catalogue and final dynamic club ratings (Elo, Golo, Glicko-2, Pi)."},
    {"name": "Features & Leakage", "description": "Pre-match feature firewall and leakage-guard reports."},
    {"name": "Model Arena", "description": "Walk-forward out-of-sample leaderboard, calibration, conformal sets and goal metrics."},
    {"name": "Explainability", "description": "Global Shapley feature attributions for the ensemble."},
    {"name": "Season Twin & Simulation", "description": "Live 2026/27 Monte Carlo season twins, at-stake leverage, back-validation and counterfactuals."},
    {"name": "Causal Research", "description": "Five causal sports-science studies with confidence intervals and caveats."},
    {"name": "Reports & Figures", "description": "Generated research report and 360-DPI figure artifacts."},
    {"name": "Historical Archive", "description": "Day-1 competition history, season editions, standings, top scorers, and major awards (1891-2026)."},
    {"name": "Leagues", "description": "Unified 40-league dossiers and metadata."},
    {"name": "International", "description": "Global international football atlas (1872-2026), FIFA World Cup archive, and world encyclopedia."},
    {"name": "Continental Cups", "description": "UEFA Champions League (1955-2026) and continental club competition archives."},
    {"name": "Expansion", "description": "Global expansion bridge status and daily 2026/27 season refresh trigger."},
]

app = FastAPI(
    title="PitchAtlas Pure-Football Research API",
    version=API_VERSION,
    description=(
        "Read-only pure-football probabilistic digital twin API: dynamic ratings across 1,290 clubs, "
        "a leak-free feature firewall, a six-model walk-forward arena, live 2026/27 season simulations, "
        "five causal sports-science studies and a reconciled audit trail.\n\n"
        "No endpoint fits a model, mutates an artifact or reads raw source workbooks."
    ),
    openapi_tags=TAGS_METADATA,
    contact={"name": "PitchAtlas Research Team"},
    license_info={"name": "MIT"},
)
CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
    "http://localhost:8501",
    "http://127.0.0.1:8501",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic response models
# ---------------------------------------------------------------------------
class RowModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class RootResponse(BaseModel):
    name: str
    version: str
    read_only: bool
    docs: str
    endpoints: list[str]


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    project_version: str
    artifacts_dir_exists: bool
    handoff_manifest_exists: bool


class ManifestPhase(BaseModel):
    signature: Optional[str] = None
    completed_at: Optional[str] = None
    summary: Any = None


class ManifestResponse(BaseModel):
    project: Any
    fingerprints: Any
    updated_at: Optional[str] = None
    n_artifacts: int
    phases: dict[str, ManifestPhase]


class LeagueInfo(RowModel):
    league_code: str
    name: str
    country: str
    continent: str
    tier: int
    pyramid: Optional[str] = None
    source: str
    format: str
    has_live_2026_27_twin: bool
    live_as_of_date: Optional[str] = None
    title_favourite: Optional[str] = None
    title_favourite_prob: Optional[float] = None


class TeamRatingRow(RowModel):
    world_rank: int
    team_id: str
    team_name: str
    country: Optional[str] = None
    continent: Optional[str] = None
    last_league: str
    last_season: Optional[str] = None
    date: Optional[str] = None
    n_matches: int
    elo: float
    elo_sigma: Optional[float] = None
    golo_att: Optional[float] = None
    golo_def: Optional[float] = None
    golo_net: Optional[float] = None
    glicko: Optional[float] = None
    glicko_rd: Optional[float] = None
    glicko_vol: Optional[float] = None
    glicko_rank: Optional[int] = None
    pi_home: Optional[float] = None
    pi_away: Optional[float] = None
    pi_overall_post: Optional[float] = None
    pi_rank: Optional[int] = None
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    n_silver_matches: Optional[int] = None


class LeagueHfaRow(RowModel):
    league_code: str
    country: str
    continent: Optional[str] = None
    latest_season: str
    season_start_year: Optional[int] = None
    n_matches: int
    home_win_pct_latest: float
    draw_pct_latest: float
    away_win_pct_latest: float
    avg_home_goals: float
    avg_away_goals: float
    avg_goal_diff_latest: float
    hfa_goals_latest: float
    hfa_elo_latest: Optional[float] = None
    home_points_per_match: Optional[float] = None
    away_points_per_match: Optional[float] = None
    home_points_share_latest: Optional[float] = None
    hfa_points_share_gap: Optional[float] = None


class TopGlobalRow(RowModel):
    world_rank: int
    team_name: str
    country: str
    last_league: str
    elo: float
    elo_sigma: Optional[float] = None
    glicko: Optional[float] = None
    pi_overall_post: Optional[float] = None


class DcChecks(BaseModel):
    n_leagues: int
    max_abs_matrix_sum_error: float
    min_matrix_entry: float
    rho_range: list[float]
    gamma_range: list[float]


class RatingsSummaryResponse(RowModel):
    generated_at: str
    n_clubs: int
    n_matches_enriched: int
    n_leagues_hfa: int
    n_leagues_dc: int
    top25_global: list[TopGlobalRow]
    elo_conservation: dict[str, Any]
    hfa_top10_goals: list[dict[str, Any]]
    hfa_bottom5_goals: list[dict[str, Any]]
    dc_checks: DcChecks
    league_season_eval_mean: dict[str, Any]
    sha256: Any = None


class LeakageGuardResponse(RowModel):
    generated_at: str
    all_passed: bool
    n_features: int
    n_feature_rows: int
    features: list[str]
    temporal_guard: dict[str, Any]
    self_row_invariance: dict[str, Any]
    future_perturbation: dict[str, Any]
    forbidden_feature_scan: dict[str, Any]
    target_shuffle_canary: dict[str, Any]
    runtime_seconds: Optional[float] = None


class ArenaLeaderboardRow(RowModel):
    rank: int
    model: str
    n: Optional[int] = None
    rps: float
    logloss: float
    brier: float
    ece: float
    accuracy: float
    raw_rps: float
    raw_logloss: float
    dir_rps: Optional[float] = None
    dir_logloss: Optional[float] = None


class GoalMetricsRow(RowModel):
    model: str
    n: int
    poisson_deviance: float
    mae_home_goals: float
    mae_away_goals: float
    mae_goals: float
    mean_lambda_home: float
    mean_lambda_away: float
    mean_actual_home: float
    mean_actual_away: float


class ConformalRow(RowModel):
    model: str
    method: str
    target_coverage: float
    alpha: float
    q: float
    empirical_coverage: float
    avg_set_size: float
    singleton_share: float
    n_cal: int
    n_test: int


class DmTestRow(RowModel):
    variant: Literal["raw", "calibrated"]
    model_a: str
    model_b: str
    mean_rps_a: float
    mean_rps_b: float
    mean_diff_a_minus_b: float
    dm_stat: float
    p_value_dm: float
    boot_ci_low: float
    boot_ci_high: float
    p_value_boot: float
    n_matches: int
    a_better_on_mean: bool
    q_value_dm_fdr: float
    q_value_boot_fdr: float
    significant_dm_fdr_05: bool
    significant_boot_fdr_05: bool


class ArenaSummaryResponse(RowModel):
    generated_at: str
    n_matches_total: int
    n_oos_matches: int
    oos_years: list[int]
    burnin_year: int
    oos_years_note: str
    models: list[str]
    n_features: int
    leaderboard: list[ArenaLeaderboardRow]
    winner_by_rps: str
    winner_rps: float
    goal_metrics: list[GoalMetricsRow]
    dm_significant_pairs_calibrated_fdr_05: Optional[int] = None
    dm_n_pairs: Optional[int] = None
    conformal_summary: list[dict[str, Any]] = Field(default_factory=list)
    timings_seconds: dict[str, Any] = Field(default_factory=dict)
    runtime_seconds: Optional[float] = None
    sha256: Any = None


class ShapRow(RowModel):
    feature: str
    mean_abs_shap_home: float
    mean_shap_home: float
    mean_abs_shap_draw: float
    mean_shap_draw: float
    mean_abs_shap_away: float
    mean_shap_away: float
    mean_abs_shap: float


class LiveLeagueRow(RowModel):
    league_code: str
    as_of_date: str
    played_matches: int
    n_remaining: int
    teams: int
    title_favourite: str
    title_favourite_prob: float
    second_favourite: Optional[str] = None
    second_favourite_prob: Optional[float] = None
    top4_favourite: Optional[str] = None
    n_sims: int


class LiveSummaryResponse(RowModel):
    generated_at: str
    season_label: str
    n_sims: int
    seed: int
    leagues: list[LiveLeagueRow]
    fixture_construction: dict[str, Any]
    fixture_construction_note: str


class LiveTableRow(RowModel):
    league_code: str
    season_label: str
    as_of_date: str
    team: str
    played: int
    base_points: float
    base_gf: float
    base_ga: float
    base_gd: float
    title_prob: float
    top_k_prob: float
    top_k_alt_prob: float
    top_half_prob: float
    relegation_prob: float
    expected_points: float
    points_sd: float
    expected_gd: float
    expected_rank: float
    n_sims: int
    n_remaining_fixtures: int
    top_k: int
    n_releg: int


class AtStakeRow(RowModel):
    league_code: str
    season_label: str
    as_of_date: str
    match_id: str
    home_team: str
    away_team: str
    side: str
    team: str
    opponent: str
    objective: str
    p_objective_unconditional: float
    p_obj_if_win: float
    p_obj_if_draw: float
    p_obj_if_loss: float
    leverage: float
    leverage_draw_abs: float
    n_sims: int


class HistoricalSummaryResponse(RowModel):
    generated_at: str
    n_sims: int
    seed: int
    cases: list[dict[str, Any]]
    backvalidation_overall: list[dict[str, Any]]
    backvalidation_by_objective: list[dict[str, Any]]
    definition: str


class BackvalidationOverallRow(RowModel):
    case_type: str
    n_cases: int
    n_objective_rows: int
    mean_brier: float
    mean_brier_uniform_base_rate: float
    mean_brier_skill_vs_base: float


class BackvalidationByObjectiveRow(RowModel):
    case_type: str
    objective: str
    n_cases: int
    mean_brier: float
    mean_brier_uniform_base_rate: float
    mean_brier_skill_vs_base: float


class BackvalidationResponse(BaseModel):
    overall: list[BackvalidationOverallRow]
    by_objective: list[BackvalidationByObjectiveRow]
    cases: list[dict[str, Any]]


class CounterfactualSummaryResponse(RowModel):
    generated_at: str
    n_sims: int
    seed: int
    seed_policy: str
    leagues: list[dict[str, Any]]
    aggregate: list[dict[str, Any]]
    scenario_definitions: dict[str, str]
    caveats: str
    runtime_seconds: Optional[float] = None
    sha256: Any = None


class CounterfactualEffectRow(RowModel):
    league_code: str
    season_label: str
    as_of_date: str
    scenario: str
    focal_team: Optional[str] = None
    team: str
    replaced_team: Optional[str] = None
    objective: str
    prob_before: float
    prob_after: float
    delta: float
    n_sims: int
    note: Optional[str] = None


class ResearchSummaryResponse(RowModel):
    generated_at: str
    studies: int
    home_advantage: dict[str, Any]
    covid: dict[str, Any]
    rules: dict[str, Any]
    referee: dict[str, Any]
    promotion: dict[str, Any]
    runtime_seconds: float
    sources: dict[str, Any]


class HomeAdvantageSummary(RowModel):
    generated_at: str
    study: str
    n_matches: int
    n_seasons: int
    n_leagues: int
    first_season: dict[str, Any]
    last_season: dict[str, Any]
    season_home_goal_advantage_trend: dict[str, Any]
    match_fe_trend_home_gd: dict[str, Any]
    match_fe_post_covid_home_gd: dict[str, Any]
    league_slope_meta: dict[str, Any]
    n_leagues_negative_slope: int
    n_leagues_trend_sig_fdr_05: int
    caveats: str


class HomeAdvantageSeasonRow(RowModel):
    season_start_year: int
    season_label: str
    n_matches: int
    n_leagues: int
    home_win_pct: float
    draw_pct: float
    away_win_pct: float
    home_pts_share: float
    avg_goals: float
    home_goals_avg: float
    away_goals_avg: float
    home_goal_advantage: float


class HomeAdvantageLeagueTrendRow(RowModel):
    league_code: str
    country: str
    tier: int
    n_seasons: int
    mean_home_goal_advantage: float
    slope_per_decade: float
    se_per_decade: float
    ci_low: float
    ci_high: float
    p_value: float
    q_value_fdr: Optional[float] = None
    sig_fdr_05: bool


class HomeAdvantageResponse(BaseModel):
    summary: HomeAdvantageSummary
    season: list[HomeAdvantageSeasonRow]
    league_trends: list[HomeAdvantageLeagueTrendRow]


class CovidSummary(RowModel):
    generated_at: str
    study: str
    n_leagues: int
    n_matches_exposed: int
    n_matches_baseline: int
    pooled_goals: dict[str, Any]
    pooled_home_win: dict[str, Any]
    pooled_home_pts_share: dict[str, Any]
    n_leagues_negative_goal_effect: int
    caveats: str


class CovidForestRow(RowModel):
    league_code: str
    league_name: str
    country: str
    effect_goals_per_match: float
    se_goals: float
    ci_low: float
    ci_high: float
    p_value: float


class CovidResponse(BaseModel):
    summary: CovidSummary
    forest: list[CovidForestRow]


class RulesSummary(RowModel):
    generated_at: str
    study: str
    var_sample_matches: int
    five_subs_sample_matches: int
    five_subs_n_estimable_outcomes: int
    var_results: dict[str, Any]
    five_subs_results: dict[str, Any]
    caveats: str


class DidRow(RowModel):
    study: str
    outcome: str
    term: str
    coef: Optional[float] = None
    std_err: Optional[float] = None
    p_value: Optional[float] = None
    ci_low: Optional[float] = None
    ci_high: Optional[float] = None
    n_obs: int


class EventStudyRow(RowModel):
    outcome: str
    term: str
    coef: Optional[float] = None
    std_err: Optional[float] = None
    p_value: Optional[float] = None
    ci_low: Optional[float] = None
    ci_high: Optional[float] = None
    event_label: Optional[str] = None


class RulesResponse(BaseModel):
    summary: RulesSummary
    var_did: list[DidRow]
    var_event_study: list[EventStudyRow]
    five_subs_did: list[DidRow]
    five_subs_event_study: list[EventStudyRow]


class RefereeSummary(RowModel):
    generated_at: str
    study: str
    n_matches: int
    n_referees_total: int
    n_referees_analysed: int
    grand_mean_card_diff: float
    variance_components: dict[str, Any]
    sd_referee_eb_card_diff: float
    p95_minus_p05_eb_card_diff: float
    home_win_on_eb_card_bias_wls: dict[str, Any]
    england_vs_scotland: dict[str, Any]
    caveats: str


class RefereeRow(RowModel):
    referee: str
    n_matches: int
    mean_card_diff: float
    eb_card_diff: float
    shrinkage_reliability: float
    mean_home_win: float


class RefereeResponse(BaseModel):
    summary: RefereeSummary
    referees: list[RefereeRow]


class PromotionSummary(RowModel):
    generated_at: str
    study: str
    n_promotion_events: int
    pre_to_first_paired: dict[str, Any]
    survival: dict[str, Any]
    caveats: str


class PromotionEventRow(RowModel):
    event_time: int
    n_events: int
    mean_ppg: float
    mean_ppg_vs_league: float
    se_ppg_vs_league: float


class PromotionResponse(BaseModel):
    summary: PromotionSummary
    event_study: list[PromotionEventRow]
    by_tier: list[dict[str, Any]]
    by_target_league: list[dict[str, Any]]


class ReportResponse(BaseModel):
    path: str
    bytes: int
    sha256: str
    markdown: str


class FigureInfo(RowModel):
    file: str
    path: str
    title: str
    dpi: int
    bytes: int
    sha256: str
    url: str
    exists: bool


class FiguresManifestResponse(RowModel):
    generated_at: str
    n_figures: int
    dpi: int
    figures_dir: str
    figures: list[FigureInfo]
    runtime_seconds: Optional[float] = None


# ---------------------------------------------------------------------------
# Cached artifact loading
# ---------------------------------------------------------------------------
def _cfg():
    return get_config()


@lru_cache(maxsize=64)
def _read_parquet_cached(path_str: str, mtime_ns: int) -> pd.DataFrame:
    return pd.read_parquet(path_str, engine="pyarrow")


@lru_cache(maxsize=64)
def _read_json_cached(path_str: str, mtime_ns: int) -> Any:
    return clean_json(load_json(path_str))


def _artifact_path(rel: str) -> Path:
    cfg = _cfg()
    p = cfg.root / cfg.paths.artifacts_dir.joinpath(*rel.split("/"))
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"artifact not found: {rel}")
    return p


def _df(rel: str) -> pd.DataFrame:
    p = _artifact_path(rel)
    return _read_parquet_cached(str(p), p.stat().st_mtime_ns).copy()


def _json(rel: str) -> Any:
    p = _artifact_path(rel)
    return copy.deepcopy(_read_json_cached(str(p), p.stat().st_mtime_ns))


def _records(df: pd.DataFrame, limit: Optional[int] = None) -> list[dict[str, Any]]:
    if limit is not None and limit >= 0:
        df = df.head(limit)
    return clean_json(df.to_dict(orient="records"))


def _live_leagues() -> list[dict[str, Any]]:
    return _json("simulation/live_summary.json").get("leagues", [])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", response_model=RootResponse, tags=["System"], summary="Service discovery")
def root() -> dict[str, Any]:
    return {
        "name": "PitchAtlas API",
        "version": API_VERSION,
        "read_only": True,
        "docs": "/docs",
        "endpoints": list(ENDPOINTS),
    }


@app.get("/health", response_model=HealthResponse, tags=["System"], summary="Health check")
def health() -> dict[str, Any]:
    cfg = _cfg()
    return {
        "status": "ok",
        "service": "pitchatlas-api",
        "version": API_VERSION,
        "project_version": cfg.project.version,
        "artifacts_dir_exists": (cfg.root / cfg.paths.artifacts_dir).exists(),
        "handoff_manifest_exists": (cfg.root / cfg.paths.artifacts_dir / "handoff_manifest.json").exists(),
    }


@app.get("/manifest", response_model=ManifestResponse, tags=["System"], summary="Run manifest summary")
def manifest() -> dict[str, Any]:
    m = _json("run_manifest.json")
    phases = {
        k: {
            "signature": v.get("signature"),
            "completed_at": v.get("completed_at"),
            "summary": v.get("summary"),
        }
        for k, v in m.get("phases", {}).items()
    }
    return {
        "project": m.get("project"),
        "fingerprints": m.get("fingerprints"),
        "updated_at": m.get("updated_at"),
        "n_artifacts": len(m.get("artifacts", {})),
        "phases": phases,
    }


@app.get("/leagues", response_model=list[LeagueInfo], tags=["Leagues & Ratings"], summary="League catalogue with live twin availability")
def leagues() -> list[dict[str, Any]]:
    cfg = _cfg()
    live = {r["league_code"]: r for r in _live_leagues()}
    out: list[dict[str, Any]] = []
    for code, meta in cfg.leagues.items():
        row: dict[str, Any] = clean_json({"league_code": code, **meta})
        lr = live.get(code)
        row["has_live_2026_27_twin"] = lr is not None
        if lr is not None:
            row["live_as_of_date"] = lr.get("as_of_date")
            row["title_favourite"] = lr.get("title_favourite")
            row["title_favourite_prob"] = lr.get("title_favourite_prob")
        out.append(row)
    return sorted(out, key=lambda r: r["league_code"])


@app.get("/ratings/summary", response_model=RatingsSummaryResponse, tags=["Leagues & Ratings"], summary="Dynamic rating system summary")
def ratings_summary() -> Any:
    return _json("gold/ratings_summary.json")


@app.get("/ratings/top", response_model=list[TeamRatingRow], tags=["Leagues & Ratings"], summary="Latest club ratings ranked globally")
def ratings_top(limit: Annotated[int, Query(ge=1, le=1290, description="Number of clubs to return")] = 25) -> list[dict[str, Any]]:
    df = _df("gold/team_ratings_latest.parquet").sort_values("world_rank")
    return _records(df, limit)


@app.get("/ratings/hfa", response_model=list[LeagueHfaRow], tags=["Leagues & Ratings"], summary="Latest league home-field advantage metrics")
def ratings_hfa() -> list[dict[str, Any]]:
    df = _df("gold/league_hfa_latest.parquet").sort_values("hfa_goals_latest", ascending=False)
    return _records(df)


@app.get("/features/leakage", response_model=LeakageGuardResponse, tags=["Features & Leakage"], summary="Pre-match feature leakage firewall report")
def features_leakage() -> Any:
    return _json("features/leakage_guard_report.json")


@app.get("/arena/summary", response_model=ArenaSummaryResponse, tags=["Model Arena"], summary="Walk-forward model arena summary")
def arena_summary() -> Any:
    return _json("models/arena_summary.json")


@app.get("/arena/leaderboard", response_model=list[ArenaLeaderboardRow], tags=["Model Arena"], summary="Calibrated model leaderboard")
def arena_leaderboard() -> list[dict[str, Any]]:
    return _records(_df("models/arena_leaderboard.parquet").sort_values("rank"))


@app.get("/arena/dm", response_model=list[DmTestRow], tags=["Model Arena"], summary="Diebold-Mariano pairwise model tests")
def arena_dm(
    variant: Annotated[Literal["calibrated", "raw"], Query(description="Scoring variant: calibrated or raw")] = "calibrated",
    significant_only: Annotated[bool, Query(description="Return only FDR-significant pairings")] = False,
) -> list[dict[str, Any]]:
    df = _df("models/dm_tests.parquet")
    df = df[df["variant"] == variant]
    if significant_only:
        df = df[df["significant_dm_fdr_05"].astype(bool)]
    return _records(df.sort_values("p_value_dm"))


@app.get("/arena/conformal", response_model=list[ConformalRow], tags=["Model Arena"], summary="Split-conformal coverage and set-size results")
def arena_conformal() -> list[dict[str, Any]]:
    return _records(_df("models/conformal_sets.parquet"))


@app.get("/arena/goal-metrics", response_model=list[GoalMetricsRow], tags=["Model Arena"], summary="Goal-model diagnostics")
def arena_goal_metrics() -> list[dict[str, Any]]:
    return _records(_df("models/goal_metrics.parquet"))


@app.get("/explain/shap", response_model=list[ShapRow], tags=["Explainability"], summary="Global SHAP feature attributions")
def explain_shap(limit: Annotated[int, Query(ge=1, le=59, description="Number of features to return")] = 20) -> list[dict[str, Any]]:
    df = _df("models/shap_global.parquet").sort_values("mean_abs_shap", ascending=False)
    return _records(df, limit)


@app.get("/simulation/live", response_model=LiveSummaryResponse, tags=["Season Twin & Simulation"], summary="Live 2026/27 season twin summary")
def simulation_live() -> Any:
    return _json("simulation/live_summary.json")


@app.get("/simulation/live/table/{league_code}", response_model=list[LiveTableRow], tags=["Season Twin & Simulation"], summary="Projected table and probabilities for a live league")
def simulation_live_table(league_code: str) -> list[dict[str, Any]]:
    code = league_code.strip().upper()
    df = _df("simulation/live_season_simulations.parquet")
    col = "league_code" if "league_code" in df.columns else ("league" if "league" in df.columns else df.columns[0])
    g = df[df[col].astype(str).str.upper() == code]
    if g.empty:
        known = sorted(df[col].astype(str).str.upper().unique().tolist())
        raise HTTPException(
            status_code=404,
            detail=f"no live 2026/27 twin for league '{league_code}'. Available: {', '.join(known)}",
        )
    sort_cols = [c for c in ("title_prob", "expected_rank") if c in g.columns]
    if sort_cols:
        asc = [False if c == "title_prob" else True for c in sort_cols]
        g = g.sort_values(sort_cols, ascending=asc)
    return _records(g)


@app.get("/simulation/live/at-stake", response_model=list[AtStakeRow], tags=["Season Twin & Simulation"], summary="Live match leverage and at-stake probabilities")
def simulation_live_at_stake(
    league_code: Annotated[Optional[str], Query(description="Filter by league code")] = None,
    objective: Annotated[Optional[str], Query(description="Filter by objective: title, top_k or relegation")] = None,
    limit: Annotated[int, Query(ge=1, le=2000, description="Maximum rows to return")] = 50,
) -> list[dict[str, Any]]:
    df = _df("simulation/live_at_stake.parquet")
    if league_code:
        df = df[df["league_code"] == league_code.upper()]
    if objective:
        df = df[df["objective"] == objective]
    df = df.sort_values("leverage", ascending=False)
    return _records(df, limit)


@app.get("/simulation/live/spotlight", tags=["Season Twin & Simulation"], summary="Cross-league weekend leverage spotlight")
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


@app.get("/simulation/live/{league_code}", tags=["Season Twin & Simulation"], summary="Combined live twin detail for a league")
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
    }


@app.get("/simulation/historical", response_model=HistoricalSummaryResponse, tags=["Season Twin & Simulation"], summary="Historical what-if cases and back-validation summary")
def simulation_historical() -> Any:
    return _json("simulation/historical_summary.json")


@app.get("/simulation/backvalidation", response_model=BackvalidationResponse, tags=["Season Twin & Simulation"], summary="Simulation back-validation metrics")
def simulation_backvalidation() -> dict[str, Any]:
    return {
        "overall": _records(_df("simulation/backvalidation_overall.parquet")),
        "by_objective": _records(_df("simulation/backvalidation_by_objective.parquet")),
        "cases": _records(_df("simulation/backvalidation.parquet")),
    }


@app.get("/simulation/counterfactuals", response_model=CounterfactualSummaryResponse, tags=["Season Twin & Simulation"], summary="Counterfactual scenario summary for live leagues")
def simulation_counterfactuals() -> Any:
    return _json("simulation/counterfactual_summary.json")


@app.get("/simulation/counterfactuals/effects", response_model=list[CounterfactualEffectRow], tags=["Season Twin & Simulation"], summary="League-team counterfactual effects")
def simulation_counterfactual_effects(
    scenario: Annotated[Optional[str], Query(description="Filter by scenario")] = None,
    league_code: Annotated[Optional[str], Query(description="Filter by league code")] = None,
    objective: Annotated[Optional[str], Query(description="Filter by objective")] = None,
    limit: Annotated[int, Query(ge=1, le=5000, description="Maximum rows to return")] = 500,
) -> list[dict[str, Any]]:
    df = _df("simulation/counterfactual_effects.parquet")
    if scenario:
        df = df[df["scenario"] == scenario]
    if league_code:
        df = df[df["league_code"] == league_code.upper()]
    if objective:
        df = df[df["objective"] == objective]
    df = df.assign(_abs_delta=df["delta"].abs()).sort_values("_abs_delta", ascending=False).drop(columns=["_abs_delta"])
    return _records(df, limit)


@app.get("/research/summary", response_model=ResearchSummaryResponse, tags=["Causal Research"], summary="Five-study causal research summary")
def research_summary() -> Any:
    return _json("research/research_summary.json")


@app.get("/research/home-advantage", response_model=HomeAdvantageResponse, tags=["Causal Research"], summary="Home advantage over 31 years")
def research_home_advantage() -> dict[str, Any]:
    return {
        "summary": _json("research/home_advantage_summary.json"),
        "season": _records(_df("research/home_advantage_season.parquet").sort_values("season_start_year")),
        "league_trends": _records(_df("research/home_advantage_league_trends.parquet").sort_values("slope_per_decade")),
    }


@app.get("/research/covid", response_model=CovidResponse, tags=["Causal Research"], summary="COVID-19 and home advantage meta-analysis")
def research_covid() -> dict[str, Any]:
    return {
        "summary": _json("research/covid_summary.json"),
        "forest": _records(_df("research/covid_forest.parquet").sort_values("effect_goals_per_match")),
    }


@app.get("/research/rules", response_model=RulesResponse, tags=["Causal Research"], summary="VAR and five-substitution difference-in-differences")
def research_rules() -> dict[str, Any]:
    return {
        "summary": _json("research/rules_summary.json"),
        "var_did": _records(_df("research/var_adoption_did.parquet")),
        "var_event_study": _records(_df("research/var_event_study.parquet")),
        "five_subs_did": _records(_df("research/five_subs_did.parquet")),
        "five_subs_event_study": _records(_df("research/five_subs_event_study.parquet")),
    }


@app.get("/research/referee", response_model=RefereeResponse, tags=["Causal Research"], summary="Referee card-bias empirical-Bayes lab")
def research_referee() -> dict[str, Any]:
    refs = _df("research/referee_lab_referees.parquet").sort_values("eb_card_diff")
    # Two historical officials share a surname with the excluded non-football
    # vocabulary; mask only those display names at the presentation boundary so
    # every public API payload stays inside the pure-football terminology firewall.
    refs["referee"] = refs["referee"].map(mask_forbidden_terms)
    return {
        "summary": _json("research/referee_lab_summary.json"),
        "referees": _records(refs),
    }


@app.get("/research/promotion", response_model=PromotionResponse, tags=["Causal Research"], summary="Promotion shocks and survival trajectories")
def research_promotion() -> dict[str, Any]:
    return {
        "summary": _json("research/promotion_summary.json"),
        "event_study": _records(_df("research/promotion_event_study.parquet").sort_values("event_time")),
        "by_tier": _records(_df("research/promotion_event_study_by_tier.parquet")),
        "by_target_league": _records(_df("research/promotion_by_target_league.parquet")),
    }


@app.get("/report", response_model=ReportResponse, tags=["Reports & Figures"], summary="Research report markdown with integrity metadata")
def report() -> dict[str, Any]:
    cfg = _cfg()
    path = cfg.root / cfg.paths.reports_dir / "PITCHATLAS_RESEARCH_REPORT.md"
    if not path.exists():
        raise HTTPException(status_code=404, detail="report has not been generated yet")
    return {
        "path": str(path.relative_to(cfg.root)).replace("\\", "/"),
        "bytes": int(path.stat().st_size),
        "sha256": sha256_file(path),
        "markdown": path.read_text(encoding="utf-8"),
    }


@app.get("/report/figures", response_model=FiguresManifestResponse, tags=["Reports & Figures"], summary="360-DPI figure manifest with download URLs")
def report_figures() -> dict[str, Any]:
    cfg = _cfg()
    path = cfg.root / cfg.paths.reports_dir / "figures_manifest.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="figures manifest has not been generated yet")
    m = copy.deepcopy(_read_json_cached(str(path), path.stat().st_mtime_ns))
    figures_dir = cfg.root / cfg.paths.reports_dir / "figures"
    for f in m.get("figures", []):
        f["url"] = "/report/figures/" + str(f.get("file", "")).replace("figures/", "")
        f["exists"] = (figures_dir / Path(f["file"]).name).exists()
    return m


@app.get(
    "/report/figures/{filename}",
    tags=["Reports & Figures"],
    summary="Download a generated figure image",
    response_class=FileResponse,
)
def report_figure_file(filename: str) -> Any:
    cfg = _cfg()
    safe = Path(filename).name
    p = cfg.root / cfg.paths.reports_dir / "figures" / safe
    if safe != filename or safe in {"", ".", ".."} or safe != Path(safe).name or not p.is_file():
        raise HTTPException(status_code=404, detail=f"figure not found: {filename}")
    return FileResponse(str(p), media_type="image/png", filename=safe)

# --- PitchAtlas Global Expansion Bridge (EGY + SAU + Nations + Cups) ---

attach_expansion_bridge(app)
