export type AnyDict = Record<string, unknown>;

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  project_version: string;
  artifacts_dir_exists: boolean;
  handoff_manifest_exists: boolean;
}

export interface ManifestPhase {
  signature?: string | null;
  completed_at?: string | null;
  summary?: Record<string, unknown>;
}

export interface ManifestResponse {
  project: Record<string, unknown>;
  fingerprints: Record<string, unknown>;
  updated_at?: string | null;
  n_artifacts: number;
  phases: Record<string, ManifestPhase>;
}

export interface LeagueInfo {
  league_code: string;
  name: string;
  country: string;
  continent: string;
  tier: number;
  pyramid?: string | null;
  source: string;
  format: string;
  has_live_2026_27_twin: boolean;
  live_as_of_date?: string | null;
  title_favourite?: string | null;
  title_favourite_prob?: number | null;
}

export interface TeamRatingRow {
  world_rank: number;
  team_id: string;
  team_name: string;
  country: string;
  continent?: string | null;
  last_league: string;
  last_season?: string | null;
  date?: string | null;
  n_matches: number;
  elo: number;
  elo_sigma?: number | null;
  golo_att?: number | null;
  golo_def?: number | null;
  golo_net?: number | null;
  glicko?: number | null;
  glicko_rd?: number | null;
  glicko_vol?: number | null;
  glicko_rank?: number | null;
  pi_home?: number | null;
  pi_away?: number | null;
  pi_overall_post?: number | null;
  pi_rank?: number | null;
  first_seen?: string | null;
  last_seen?: string | null;
  n_silver_matches?: number | null;
}

export interface LeagueHfaRow {
  league_code: string;
  country: string;
  continent?: string | null;
  latest_season: string;
  season_start_year?: number | null;
  n_matches: number;
  home_win_pct_latest: number;
  draw_pct_latest: number;
  away_win_pct_latest: number;
  avg_home_goals: number;
  avg_away_goals: number;
  avg_goal_diff_latest: number;
  hfa_goals_latest: number;
  hfa_elo_latest?: number | null;
  home_points_per_match?: number | null;
  away_points_per_match?: number | null;
  home_points_share_latest?: number | null;
  hfa_points_share_gap?: number | null;
}

export interface TopGlobalRow {
  world_rank: number;
  team_name: string;
  country: string;
  last_league: string;
  elo: number;
  elo_sigma?: number | null;
  glicko?: number | null;
  pi_overall_post?: number | null;
}

export interface DcChecks {
  n_leagues: number;
  max_abs_matrix_sum_error: number;
  min_matrix_entry: number;
  rho_range: number[];
  gamma_range: number[];
}

export interface RatingsSummaryResponse {
  generated_at: string;
  n_clubs: number;
  n_matches_enriched: number;
  n_leagues_hfa: number;
  n_leagues_dc: number;
  top25_global: TopGlobalRow[];
  elo_conservation: AnyDict;
  hfa_top10_goals: AnyDict[];
  hfa_bottom5_goals: AnyDict[];
  dc_checks: DcChecks;
  league_season_eval_mean: AnyDict;
  sha256?: Record<string, unknown>;
}

export interface LeakageGuardResponse {
  generated_at: string;
  all_passed: boolean;
  n_features: number;
  n_feature_rows: number;
  features: string[];
  temporal_guard: AnyDict;
  self_row_invariance: AnyDict;
  future_perturbation: AnyDict;
  forbidden_feature_scan: AnyDict;
  target_shuffle_canary: AnyDict;
  runtime_seconds?: number | null;
}

export interface ArenaLeaderboardRow {
  rank: number;
  model: string;
  n?: number | null;
  rps: number;
  logloss: number;
  brier: number;
  ece: number;
  accuracy: number;
  raw_rps: number;
  raw_logloss: number;
  dir_rps?: number | null;
  dir_logloss?: number | null;
}

export interface GoalMetricsRow {
  model: string;
  n: number;
  poisson_deviance: number;
  mae_home_goals: number;
  mae_away_goals: number;
  mae_goals: number;
  mean_lambda_home: number;
  mean_lambda_away: number;
  mean_actual_home: number;
  mean_actual_away: number;
}

export interface ConformalRow {
  model: string;
  method: string;
  target_coverage: number;
  alpha: number;
  q: number;
  empirical_coverage: number;
  avg_set_size: number;
  singleton_share: number;
  n_cal: number;
  n_test: number;
}

export interface DmTestRow {
  variant: "raw" | "calibrated";
  model_a: string;
  model_b: string;
  mean_rps_a: number;
  mean_rps_b: number;
  mean_diff_a_minus_b: number;
  dm_stat: number;
  p_value_dm: number;
  boot_ci_low: number;
  boot_ci_high: number;
  p_value_boot: number;
  n_matches: number;
  a_better_on_mean: boolean;
  q_value_dm_fdr: number;
  q_value_boot_fdr: number;
  significant_dm_fdr_05: boolean;
  significant_boot_fdr_05: boolean;
}

export interface ArenaSummaryResponse {
  generated_at: string;
  n_matches_total: number;
  n_oos_matches: number;
  oos_years: number[];
  burnin_year: number;
  oos_years_note: string;
  models: string[];
  n_features: number;
  leaderboard: ArenaLeaderboardRow[];
  winner_by_rps: string;
  winner_rps: number;
  goal_metrics: GoalMetricsRow[];
  dm_significant_pairs_calibrated_fdr_05?: number | null;
  dm_n_pairs?: number | null;
  conformal_summary: AnyDict[];
  timings_seconds: AnyDict;
  runtime_seconds?: number | null;
  sha256?: Record<string, unknown>;
}

export interface ShapRow {
  feature: string;
  mean_abs_shap_home: number;
  mean_shap_home: number;
  mean_abs_shap_draw: number;
  mean_shap_draw: number;
  mean_abs_shap_away: number;
  mean_shap_away: number;
  mean_abs_shap: number;
}

export interface LiveLeagueRow {
  league_code: string;
  as_of_date: string;
  played_matches: number;
  n_remaining: number;
  teams: number;
  title_favourite: string;
  title_favourite_prob: number;
  second_favourite?: string | null;
  second_favourite_prob?: number | null;
  top4_favourite?: string | null;
  n_sims: number;
}

export interface LiveSummaryResponse {
  generated_at: string;
  season_label: string;
  n_sims: number;
  seed: number;
  leagues: LiveLeagueRow[];
  fixture_construction: AnyDict;
  fixture_construction_note: string;
}

export interface LiveTableRow {
  league_code: string;
  season_label: string;
  as_of_date: string;
  team: string;
  played: number;
  base_points: number;
  base_gf: number;
  base_ga: number;
  base_gd: number;
  title_prob: number;
  top_k_prob: number;
  top_k_alt_prob: number;
  top_half_prob: number;
  relegation_prob: number;
  expected_points: number;
  points_sd: number;
  expected_gd: number;
  expected_rank: number;
  n_sims: number;
  n_remaining_fixtures: number;
  top_k: number;
  n_releg: number;
}

export interface AtStakeRow {
  league_code: string;
  season_label: string;
  as_of_date: string;
  match_id: string;
  home_team: string;
  away_team: string;
  side: string;
  team: string;
  opponent: string;
  objective: string;
  p_objective_unconditional: number;
  p_obj_if_win: number;
  p_obj_if_draw: number;
  p_obj_if_loss: number;
  leverage: number;
  leverage_draw_abs: number;
  n_sims: number;
}

export interface HistoricalSummaryResponse {
  generated_at: string;
  n_sims: number;
  seed: number;
  cases: AnyDict[];
  backvalidation_overall: AnyDict[];
  backvalidation_by_objective: AnyDict[];
  definition: string;
}

export interface BackvalidationOverallRow {
  case_type: string;
  n_cases: number;
  n_objective_rows: number;
  mean_brier: number;
  mean_brier_uniform_base_rate: number;
  mean_brier_skill_vs_base: number;
}

export interface BackvalidationByObjectiveRow {
  case_type: string;
  objective: string;
  n_cases: number;
  mean_brier: number;
  mean_brier_uniform_base_rate: number;
  mean_brier_skill_vs_base: number;
}

export interface BackvalidationResponse {
  overall: BackvalidationOverallRow[];
  by_objective: BackvalidationByObjectiveRow[];
  cases: AnyDict[];
}

export interface CounterfactualSummaryResponse {
  generated_at: string;
  n_sims: number;
  seed: number;
  seed_policy: string;
  leagues: AnyDict[];
  aggregate: AnyDict[];
  scenario_definitions: Record<string, string>;
  caveats: string;
  runtime_seconds?: number | null;
  sha256?: Record<string, unknown>;
}

export interface CounterfactualEffectRow {
  league_code: string;
  season_label: string;
  as_of_date: string;
  scenario: string;
  focal_team?: string | null;
  team: string;
  replaced_team?: string | null;
  objective: string;
  prob_before: number;
  prob_after: number;
  delta: number;
  n_sims: number;
  note?: string | null;
}

export interface ResearchSummaryResponse {
  generated_at: string;
  studies: number;
  home_advantage: AnyDict;
  covid: AnyDict;
  rules: AnyDict;
  referee: AnyDict;
  promotion: AnyDict;
  runtime_seconds: number;
  sources: AnyDict;
}

export interface HomeAdvantageSummary {
  generated_at: string;
  study: string;
  n_matches: number;
  n_seasons: number;
  n_leagues: number;
  first_season: AnyDict;
  last_season: AnyDict;
  season_home_goal_advantage_trend: AnyDict;
  match_fe_trend_home_gd: AnyDict;
  match_fe_post_covid_home_gd: AnyDict;
  league_slope_meta: AnyDict;
  n_leagues_negative_slope: number;
  n_leagues_trend_sig_fdr_05: number;
  caveats: string;
}

export interface HomeAdvantageSeasonRow {
  season_start_year: number;
  season_label: string;
  n_matches: number;
  n_leagues: number;
  home_win_pct: number;
  draw_pct: number;
  away_win_pct: number;
  home_pts_share: number;
  avg_goals: number;
  home_goals_avg: number;
  away_goals_avg: number;
  home_goal_advantage: number;
}

export interface HomeAdvantageLeagueTrendRow {
  league_code: string;
  country: string;
  tier: number;
  n_seasons: number;
  mean_home_goal_advantage: number;
  slope_per_decade: number;
  se_per_decade: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
  q_value_fdr?: number | null;
  sig_fdr_05: boolean;
}

export interface HomeAdvantageResponse {
  summary: HomeAdvantageSummary;
  season: HomeAdvantageSeasonRow[];
  league_trends: HomeAdvantageLeagueTrendRow[];
}

export interface CovidSummary {
  generated_at: string;
  study: string;
  n_leagues: number;
  n_matches_exposed: number;
  n_matches_baseline: number;
  pooled_goals: AnyDict;
  pooled_home_win: AnyDict;
  pooled_home_pts_share: AnyDict;
  n_leagues_negative_goal_effect: number;
  caveats: string;
}

export interface CovidForestRow {
  league_code: string;
  league_name: string;
  country: string;
  effect_goals_per_match: number;
  se_goals: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
}

export interface CovidResponse {
  summary: CovidSummary;
  forest: CovidForestRow[];
}

export interface RulesSummary {
  generated_at: string;
  study: string;
  var_sample_matches: number;
  five_subs_sample_matches: number;
  five_subs_n_estimable_outcomes: number;
  var_results: AnyDict;
  five_subs_results: AnyDict;
  caveats: string;
}

export interface DidRow {
  study: string;
  outcome: string;
  term: string;
  coef?: number | null;
  std_err?: number | null;
  p_value?: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  n_obs: number;
}

export interface EventStudyRow {
  outcome: string;
  term: string;
  coef?: number | null;
  std_err?: number | null;
  p_value?: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  event_label?: string | null;
}

export interface RulesResponse {
  summary: RulesSummary;
  var_did: DidRow[];
  var_event_study: EventStudyRow[];
  five_subs_did: DidRow[];
  five_subs_event_study: EventStudyRow[];
}

export interface RefereeSummary {
  generated_at: string;
  study: string;
  n_matches: number;
  n_referees_total: number;
  n_referees_analysed: number;
  grand_mean_card_diff: number;
  variance_components: AnyDict;
  sd_referee_eb_card_diff: number;
  p95_minus_p05_eb_card_diff: number;
  home_win_on_eb_card_bias_wls: AnyDict;
  england_vs_scotland: AnyDict;
  caveats: string;
}

export interface RefereeRow {
  referee: string;
  n_matches: number;
  mean_card_diff: number;
  eb_card_diff: number;
  shrinkage_reliability: number;
  mean_home_win: number;
}

export interface RefereeResponse {
  summary: RefereeSummary;
  referees: RefereeRow[];
}

export interface PromotionSummary {
  generated_at: string;
  study: string;
  n_promotion_events: number;
  pre_to_first_paired: AnyDict;
  survival: AnyDict;
  caveats: string;
}

export interface PromotionEventRow {
  event_time: number;
  n_events: number;
  mean_ppg: number;
  mean_ppg_vs_league: number;
  se_ppg_vs_league: number;
}

export interface PromotionResponse {
  summary: PromotionSummary;
  event_study: PromotionEventRow[];
  by_tier: AnyDict[];
  by_target_league: AnyDict[];
}

export interface ReportResponse {
  path: string;
  bytes: number;
  sha256: string;
  markdown: string;
}

export interface FigureInfo {
  file: string;
  path: string;
  title: string;
  dpi: number;
  bytes: number;
  sha256: string;
  url: string;
  exists: boolean;
}

export interface FiguresManifestResponse {
  generated_at: string;
  n_figures: number;
  dpi: number;
  figures_dir: string;
  figures: FigureInfo[];
  runtime_seconds?: number | null;
}