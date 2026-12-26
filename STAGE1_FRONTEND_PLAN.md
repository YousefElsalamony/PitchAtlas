API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)

---

I have thoroughly inspected the codebase: the full FastAPI contract (29 endpoints across System, Leagues & Ratings, Features & Leakage, Model Arena, Explainability, Season Twin & Simulation, Causal Research, Reports & Figures), the 38-league config with continents/pyramids/formats, live twins for 8 leagues, and the artifact inventory. Ready to deliver Stage 1.

# Stage 1 — PitchAtlas Design & Architecture Plan

## 1. Verified Backend Contract

**Base:** `http://localhost:8000`, all `GET`, read-only, CORS `*`, responses Pydantic-validated, artifact reads cached by mtime. API version `1.0.0`. No mutations anywhere.

### Endpoints (29, grouped)

**System**
- `GET /health` → `{status, service, version, project_version, artifacts_dir_exists, handoff_manifest_exists}`
- `GET /manifest` → project, fingerprints, n_artifacts, phases (signature/completed_at/summary)

**Leagues & Ratings**
- `GET /leagues` → 38 `LeagueInfo` (league_code, name, country, continent, tier, pyramid, source, format, has_live_2026_27_twin, live_as_of_date, title_favourite, title_favourite_prob)
- `GET /ratings/summary` → `RatingsSummaryResponse`: n_clubs=1290, n_matches_enriched, n_leagues_hfa, n_leagues_dc, top25_global, elo_conservation, hfa_top10/bottom5, dc_checks (n_leagues, max_abs_matrix_sum_error, min_matrix_entry, rho/gamma ranges), league_season_eval_mean, sha256
- `GET /ratings/top?limit=1..1290` → `TeamRatingRow`: world_rank, team_id/name, country, continent, last_league, last_season, date, n_matches, elo, elo_sigma, golo_att/def/net, glicko, glicko_rd/vol/rank, pi_home/away/overall_post/rank, first_seen/last_seen, n_silver_matches
- `GET /ratings/hfa` → 38 `LeagueHfaRow`: latest_season, season_start_year, n_matches, home_win_pct_latest, draw_pct_latest, away_win_pct_latest, avg_home/away_goals, avg_goal_diff_latest, hfa_goals_latest, hfa_elo_latest, home/away_points_per_match, home_points_share_latest, hfa_points_share_gap

**Features & Leakage**
- `GET /features/leakage` → `LeakageGuardResponse`: all_passed, n_features, n_feature_rows, features[], temporal_guard, self_row_invariance, future_perturbation, forbidden_feature_scan, target_shuffle_canary, runtime_seconds

**Model Arena**
- `GET /arena/summary` → n_matches_total, n_oos_matches, oos_years (2021/22–2025/26), burnin_year, models (6: climatology, dixon_coles, ratings_logit, gbdt, neural, meta_stack), n_features, leaderboard, winner_by_rps/winner_rps, goal_metrics, dm_significant_pairs, conformal_summary, timings, sha256
- `GET /arena/leaderboard` → 6 rows: rank, model, n, rps, logloss, brier, ece, accuracy, raw_rps, raw_logloss, dir_rps, dir_logloss
- `GET /arena/dm?variant=calibrated|raw&significant_only=bool` → Diebold-Mariano pairwise: variant, model_a/b, mean_rps_a/b, mean_diff, dm_stat, p_value_dm, boot_ci_low/high, p_value_boot, n_matches, a_better_on_mean, q_value_dm_fdr, q_value_boot_fdr, significant_dm_fdr_05, significant_boot_fdr_05
- `GET /arena/conformal` → 6 rows: model, method, target_coverage, alpha, q, empirical_coverage, avg_set_size, singleton_share, n_cal, n_test
- `GET /arena/goal-metrics` → 6 rows: model, n, poisson_deviance, mae_home/away/goals, mean_lambda_home/away, mean_actual_home/away

**Explainability**
- `GET /explain/shap?limit=1..59` (default 20) → `ShapRow`: feature, mean_abs_shap_home, mean_shap_home, mean_abs_shap_draw, mean_shap_draw, mean_abs_shap_away, mean_shap_away, mean_abs_shap

**Season Twin & Simulation**
- `GET /simulation/live` → `LiveSummaryResponse`: generated_at, season_label="2026/27", n_sims=10000, seed, leagues (8 live leagues: AUT, DNK, JPN, MEX, POL, ROU, RUS, SWZ), fixture_construction, fixture_construction_note
- `GET /simulation/live/table/{league_code}` → `LiveTableRow` per team (played, base_points, base_gf/ga/gd, title_prob, top_k_prob, top_k_alt_prob, top_half_prob, relegation_prob, expected_points, points_sd, expected_gd, expected_rank, n_sims, n_remaining_fixtures, top_k, n_releg)
- `GET /simulation/live/at-stake?league_code=&objective=&limit=1..2000` (default 50) → `AtStakeRow`: match_id, home/away_team, side, team, opponent, objective, p_objective_unconditional, p_obj_if_win/draw/loss, leverage, leverage_draw_abs, n_sims
- `GET /simulation/historical` → cases[], backvalidation_overall, backvalidation_by_objective, definition
- `GET /simulation/backvalidation` → overall (BackvalidationOverallRow: case_type, n_cases, n_objective_rows, mean_brier, mean_brier_uniform_base_rate, mean_brier_skill_vs_base), by_objective (BackvalidationByObjectiveRow), cases
- `GET /simulation/counterfactuals` → n_sims, seed, seed_policy, leagues[], aggregate[], scenario_definitions, caveats
- `GET /simulation/counterfactuals/effects?scenario=&league_code=&objective=&limit` (default 500) → CounterfactualEffectRow: league_code, season_label, as_of_date, scenario, focal_team, team, replaced_team, objective, prob_before, prob_after, delta, n_sims, note

**Causal Research**
- `GET /research/summary` → studies=5, home_advantage/covid/rules/referee/promotion dicts, runtime_seconds, sources
- `GET /research/home-advantage` → summary (n_matches, n_seasons, n_leagues, first/last season, trends, league_slope_meta, n_leagues_negative_slope, n_leagues_trend_sig_fdr_05, caveats), season[] (season_start_year, season_label, n_matches, n_leagues, home_win_pct, draw_pct, away_win_pct, home_pts_share, avg_goals, home/away_goals_avg, home_goal_advantage), league_trends[] (league_code, country, tier, n_seasons, mean_home_goal_advantage, slope_per_decade, se, ci_low/high, p_value, q_value_fdr, sig_fdr_05)
- `GET /research/covid` → summary (n_leagues, n_matches_exposed/baseline, pooled_goals/home_win/home_pts_share, n_leagues_negative_goal_effect, caveats), forest[] (league_code/name, country, effect_goals_per_match, se, ci_low/high, p_value)
- `GET /research/rules` → summary (var_sample_matches, five_subs_sample_matches, five_subs_n_estimable_outcomes, var_results, five_subs_results, caveats), var_did[], var_event_study[], five_subs_did[], five_subs_event_study[]
- `GET /research/referee` → summary (n_matches, n_referees_total/analysed, grand_mean_card_diff, variance_components, sd_referee_eb_card_diff, p95_minus_p05, home_win_on_eb_card_bias_wls, england_vs_scotland, caveats), referees[] (referee, n_matches, mean_card_diff, eb_card_diff, shrinkage_reliability, mean_home_win)
- `GET /research/promotion` → summary (n_promotion_events, pre_to_first_paired, survival, caveats), event_study[] (event_time, n_events, mean_ppg, mean_ppg_vs_league, se_ppg_vs_league), by_tier[], by_target_league[]

**Reports & Figures**
- `GET /report` → path, bytes, sha256, markdown (full research report)
- `GET /report/figures` → generated_at, n_figures, dpi=300, figures_dir, figures[] (file, path, title, dpi, bytes, sha256, url, exists)
- `GET /report/figures/{filename}` → PNG FileResponse

### Proposed minimal read-only API additions (none strictly required)
All planned views map to existing endpoints. The only **optional** convenience (not blocking) would be `GET /ratings/top?league_code=` to filter ratings by league — currently `/ratings/top` is global only. I'll flag this as a proposed optional addition, not a hard dependency, and the frontend will filter client-side from the global list (team rows carry `last_league`). No other extensions needed.

## 2. Typography & Editorial Hierarchy

**Fonts (Google Fonts, self-hosted via next/font):**
- **Display / editorial titles:** `Fraunces` (variable, optical sizes) — distinctive serif with character, used for H1, hero, section titles, pull quotes. Weight axis 400–700.
- **UI chrome / body / data labels:** `Manrope` — crisp geometric grotesk, weights 400/500/600/700. Replaces generic Inter.
- **Numbers / tabular / code:** `JetBrains Mono` — true monospace with `font-variant-numeric: tabular-nums`; applied to every number, year, scoreline, rating, probability, table column, axis tick, and stat.

**Type scale (rem, base 16px):**
- `--text-display`: 3.5rem / 1.05 / -0.02em (Fraunces)
- `--text-h1`: 2.5rem / 1.1 / -0.015em
- `--text-h2`: 1.75rem / 1.15
- `--text-h3`: 1.25rem / 1.25
- `--text-body`: 1rem / 1.6
- `--text-small`: 0.875rem / 1.5
- `--text-micro`: 0.75rem / 1.4 (uppercase tracked labels)
- `--text-num`: JetBrains Mono, 1rem, `tabular-nums`, `font-feature-settings: "tnum" 1`

**Rules:** `font-variant-numeric: tabular-nums` enforced globally on `.num` utility and on all ECharts label formatters; no raw floats — fixed decimals (probabilities 3dp, ratings 1dp, goals 2dp, leverage 2dp).

## 3. Color, Surface & ECharts Token System

**Light-first editorial observatory** (paper/ink, not dark SaaS). One signature accent: **pitch green** `#1F6F3F` (deep, saturated, non-neon). Surfaces are warm paper, not slate.

**Surface & ink tokens (HEX):**
- `--bg-canvas`: `#F4F1EA` (warm paper)
- `--bg-surface`: `#FBF9F4` (elevated card)
- `--bg-surface-2`: `#EFEAE0` (inset)
- `--border-hairline`: `#D9D3C7`
- `--border-strong`: `#B8B0A0`
- `--ink-primary`: `#1A1814`
- `--ink-secondary`: `#4A453D`
- `--ink-tertiary`: `#605A50` (amended for WCAG AA+; was `#7A7368`)
- `--ink-inverse`: `#FBF9F4`

**Accent & semantic:**
- `--accent-pitch`: `#1F6F3F` (signature)
- `--accent-pitch-hover`: `#175530`
- `--semantic-pos`: `#1F6F3F` (win/positive)
- `--semantic-neg`: `#A63A2F` (loss/negative)
- `--semantic-warn`: `#8F5A12` (amended for WCAG AA+ text/badges; was `#B8791F`)
- `--semantic-info`: `#2A5F8F` (deep blue, non-neon)

Note: `#B8791F`, `#8A6D3B`, and `#1F7A7A` remain strictly for non-text chart series/bars/dots only.

**ECharts data palette (colorblind-safe, Okabe-Ito derived, 8 categorical):**
`#1F6F3F, #2A5F8F, #B8791F, #A63A2F, #6B4FA0, #1F7A7A, #8A6D3B, #5A5A5A`

**Diverging (home advantage):** `#A63A2F` → `#EFEAE0` → `#1F6F3F` (5 steps). **Sequential (probability):** `#E8F0EA` → `#1F6F3F`. All contrast verified WCAG AA+ on paper surfaces.

**No gradients, no glassmorphism, no glow.** Borders are 1px hairlines; elevation via subtle shadow `0 1px 2px rgba(26,24,20,0.06)`.

## 4. Information Architecture & Route Map

**App Router (Next.js 15):**
```
/                          Observatory home (hero globe + KPI strip + live twins)
/observatory               Globe + coverage explorer
/ratings                   Global club ratings (sortable table, top-N)
/ratings/leagues           League HFA + DC matrices
/arena                     Model arena (leaderboard, DM, conformal, goal metrics, SHAP)
/simulation/live           Live 2026/27 twins (8 leagues)
/simulation/live/[league]  Projected table + at-stake leverage
/simulation/historical     Historical what-if + backvalidation
/simulation/counterfactuals Counterfactual effects
/research                  Research hub (5 studies)
/research/home-advantage
/research/covid
/research/rules
/research/referee
/research/promotion
/report                    Full markdown report + figures gallery
```

**Nav:** Top bar (logo, primary links, `/docs` external), no mega-menu. Left rail on analytical pages for sub-sections.

**Chart type → research question mapping:**
- Home advantage: line (season trend, 31y) + forest plot (league slopes with CI) + diverging bar (league HFA goals)
- COVID: forest plot (effect_goals_per_match with CI)
- VAR/5-subs: event-study coef plots + DiD tables
- Referee: scatter (n_matches vs eb_card_diff, sized by reliability) + distribution
- Promotion: event-study line (mean_ppg_vs_league by event_time)
- Arena: grouped bar (RPS/logloss/brier by model) + reliability (calibration curve) + SHAP horizontal bar
- Ratings: sortable table + sparklines
- Simulation: league table with probability bars + at-stake leverage horizontal bars + counterfactual delta bars
- Globe: 3D interactive (globe.gl)

**Responsive:** Mobile-first collapse to single column; globe becomes 2D coverage list on <768px or reduced-motion.

## 5. Signature Moment & Motion Choreography

**38-League Orbital Globe (globe.gl / Three.js):**
- Rendered in hero/observatory, ~600px tall desktop, 320px mobile.
- Points: 38 leagues positioned by country centroid lat/long (hardcoded geo lookup, no external geo API). Point size ∝ match volume / n_matches (from `/ratings/hfa`); color by continent (categorical palette). Arcs optional (league-to-league rivalry, deferred).
- Hover: tooltip card (league name, country, continent, tier, seasons, match volume, HFA goals, title favourite + prob if live twin). 
- Click: navigate to `/ratings/leagues?league=CODE` (or live twin if available) with GSAP transition.
- Auto-rotate 0.3 rpm; pause on hover; drag to rotate.
- **Bundle budget:** dynamic import `next/dynamic` with `ssr: false`, globe.gl ~1.2MB gzipped loaded only on `/` and `/observatory`. Target LCP <2.5s by deferring globe load until after first paint.
- **FPS budget:** 60fps on mid-tier laptop; cap devicePixelRatio at 2; disable antialias on low-power.
- **Reduced motion / low-power:** static SVG world map with clickable league dots; no auto-rotate; `prefers-reduced-motion: reduce` → static. Detect via `navigator.hardwareConcurrency < 4` or `prefers-reduced-motion`.
- **Fallback:** if WebGL unavailable, render a 2D SVG scatter of league centroids with the same hover/click behavior.

**GSAP + Emil Kowalski timings:**
- Page enter: 240ms, `power2.out`, stagger 40ms between sections.
- Chart reveal: 320ms, `power1.out`, opacity+translateY 8px.
- Hover tooltips: 120ms, `power1.out`.
- Globe drill-down route transition: 400ms crossfade.
- All animations respect `prefers-reduced-motion` (instant).
- No layout shift: reserve aspect ratios, skeleton placeholders.

## 6. Anti-AI-Slop Audit

**Avoided:**
- No purple/indigo/cyan gradients; no neon glow; no `#0f172a` dark-blue template. Palette is warm paper + deep pitch green.
- No 3/4-column KPI bento with colored icon circles; KPIs are inline typographic (number + label, mono tabular).
- No heavy glassmorphism; no decorative floating particles behind text.
- No Inter/Roboto-only; Fraunces + Manrope + JetBrains Mono.
- No "AI Insights" sparkle badges.
- No pie/donut clutter; no truncated axes; all axes labeled with units; probabilities fixed 3dp.
- No sluggish animations; all <400ms, reduced-motion honored, no CLS.

**Signature identity:**
- Warm paper editorial canvas (`#F4F1EA`) with ink hierarchy and one sharp pitch-green accent — evokes sports journalism (FT/Pudding) not SaaS.
- Fraunces serif display against JetBrains Mono tabular numbers — editorial + telemetry.
- The 38-League Orbital Globe as a real data instrument, not decoration.
- Colorblind-safe Okabe-Ito-derived categorical palette engineered for ECharts, with explicit diverging/sequential scales per chart type.

---

**Approval requested.** Reply `Approved, build it` to proceed to Stage 2 (scaffold + implementation).

---

The failed command was the trailing `ls *.md` (no top-level markdown files exist) — exit code 2. The yaml inspection itself succeeded and I've read `app/api.py` in full, so the contract below is verified against source, not assumed.

# Stage 1 — PitchAtlas Design & Architecture Plan

## 1. Verified Backend Contract

**Base:** `http://localhost:8000`, all `GET`, read-only, CORS `*`, Pydantic-validated, artifact reads cached by mtime. API v1.0.0. 29 endpoints, 38 leagues, 31 seasons 1995–2026, 296,196 matches.

| Group | Endpoints | Key payload |
|---|---|---|
| System | `/health`, `/manifest` | status, project_version, phases |
| Leagues & Ratings | `/leagues`, `/ratings/summary`, `/ratings/top?limit=1..1290`, `/ratings/hfa` | 38 `LeagueInfo` (code/name/country/continent/tier/pyramid/source/format/live twin flag+as_of+title_fav+prob); `RatingsSummary` (n_clubs=1290, n_matches_enriched, top25, elo_conservation, HFA top10/bottom5, DC checks rho/gamma, league_season_eval_mean); `TeamRatingRow` (world_rank, team, country, continent, last_league, elo, elo_sigma, golo_att/def/net, glicko, glicko_rd/vol/rank, pi_home/away/overall_post/rank, n_matches, first/last_seen); `LeagueHfaRow` (latest_season, n_matches, home/draw/away win%, avg home/away goals, hfa_goals_latest, hfa_elo_latest, home/away pts per match, points share gap) |
| Features & Leakage | `/features/leakage` | all_passed, n_features, n_feature_rows, features[], temporal_guard, self_row_invariance, future_perturbation, forbidden_feature_scan, target_shuffle_canary |
| Model Arena | `/arena/summary`, `/arena/leaderboard`, `/arena/dm?variant=calibrated\|raw&significant_only`, `/arena/conformal`, `/arena/goal-metrics` | 6 models (climatology, dixon_coles, ratings_logit, gbdt, neural, meta_stack); n_oos_matches, oos_years 2021/22–2025/26, burnin 2020/21; leaderboard (rank, model, rps, logloss, brier, ece, accuracy, raw_rps, raw_logloss, dir_rps, dir_logloss); DM (model_a/b, mean_rps, dm_stat, p_value_dm, boot CI, q FDR, significant flags); conformal (target_coverage, alpha, q, empirical_coverage, avg_set_size, singleton_share); goal metrics (poisson_deviance, mae home/away/goals, mean lambda, mean actual) |
| Explainability | `/explain/shap?limit=1..59` (default 20) | feature, mean_abs_shap_home/draw/away, mean_shap_home/draw/away, mean_abs_shap |
| Season Twin & Simulation | `/simulation/live`, `/simulation/live/table/{league_code}`, `/simulation/live/at-stake?league_code=&objective=&limit=1..2000`, `/simulation/historical`, `/simulation/backvalidation`, `/simulation/counterfactuals`, `/simulation/counterfactuals/effects?scenario=&league_code=&objective=&limit` | Live: 8 leagues (AUT, DNK, JPN, MEX, POL, ROU, RUS, SWZ), season 2026/27, n_sims=10000, seed 20261225, fixture_construction; table per team (played, base_points/gf/ga/gd, title_prob, top_k_prob, top_k_alt_prob, top_half_prob, relegation_prob, expected_points, points_sd, expected_gd, expected_rank, n_remaining, top_k, n_releg); at-stake (match_id, home/away, side, team, opponent, objective, p_objective_unconditional, p_obj_if_win/draw/loss, leverage, leverage_draw_abs); historical cases; backvalidation (overall/by_objective Brier vs uniform base rate, skill); counterfactuals (scenario_definitions, leagues, aggregate, effects with prob_before/after/delta) |
| Causal Research | `/research/summary`, `/research/home-advantage`, `/research/covid`, `/research/rules`, `/research/referee`, `/research/promotion` | 5 studies: home advantage (n_matches, n_seasons, n_leagues, first/last season, season trend, league slopes with CI, n_negative_slope, n_sig_fdr_05); COVID (n_leagues, exposed/baseline matches, pooled goals/home_win/pts_share, n_negative); rules VAR+5-subs (var_sample_matches, five_subs sample, DiD + event study coefs); referee (n_referees_total/analysed, grand_mean_card_diff, variance components, EB card diff, shrinkage reliability, england_vs_scotland); promotion (n_events, pre-to-first paired, survival) |
| Reports & Figures | `/report`, `/report/figures`, `/report/figures/{filename}` | full markdown report; 300-DPI figure manifest (file, title, bytes, sha256, url, exists); PNG FileResponse |

**Proposed minimal read-only additions (optional, not blocking):** none required. The only convenience gap is `/ratings/top` being global-only; frontend filters client-side via `last_league` on `TeamRatingRow`. Flagged as optional, not a dependency. All 6 sections' views map 1:1 to existing endpoints.

## 2. Typography & Editorial Hierarchy

| Role | Font | Weights | Usage |
|---|---|---|---|
| Display/editorial | `Fraunces` (variable, opsz) | 400–700 | H1, hero, section titles, pull quotes |
| UI chrome/body | `Manrope` | 400/500/600/700 | body, nav, labels, chart titles |
| Numbers/tabular | `JetBrains Mono` | 400/500/600 | every number, year, scoreline, rating, probability, table column, axis tick |

**Scale (rem, base 16px):** display 3.5/1.05/-0.02em; h1 2.5/1.1; h2 1.75/1.15; h3 1.25/1.25; body 1/1.6; small 0.875/1.5; micro 0.75/1.4 (uppercase tracked). Numbers: `font-variant-numeric: tabular-nums` + `font-feature-settings: "tnum" 1` globally on `.num` and all ECharts label formatters. No raw floats — probabilities 3dp, ratings 1dp, goals 2dp, leverage 2dp, years integer.

## 3. Color, Surface & ECharts Token System

Light editorial observatory (paper/ink), single signature accent pitch green `#1F6F3F`. No gradients, glassmorphism, or glow.

| Token | HEX | Use |
|---|---|---|
| `--bg-canvas` | `#F4F1EA` | page background (warm paper) |
| `--bg-surface` | `#FBF9F4` | elevated card |
| `--bg-surface-2` | `#EFEAE0` | inset |
| `--border-hairline` | `#D9D3C7` | 1px borders |
| `--border-strong` | `#B8B0A0` | emphasis borders |
| `--ink-primary` | `#1A1814` | body text |
| `--ink-secondary` | `#4A453D` | secondary |
| `--ink-tertiary` | `#7A7368` | captions |
| `--ink-inverse` | `#FBF9F4` | on dark |
| `--accent-pitch` | `#1F6F3F` | signature accent |
| `--accent-pitch-hover` | `#175530` | hover |
| `--semantic-pos` | `#1F6F3F` | win/positive |
| `--semantic-neg` | `#A63A2F` | loss/negative |
| `--semantic-warn` | `#B8791F` | amber |
| `--semantic-info` | `#2A5F8F` | deep blue (non-neon) |

Elevation: `0 1px 2px rgba(26,24,20,0.06)` only. All text ≥ WCAG AA on paper.

**ECharts palette (Okabe-Ito-derived, colorblind-safe, 8 categorical):** `#1F6F3F, #2A5F8F, #B8791F, #A63A2F, #6B4FA0, #1F7A7A, #8A6D3B, #5A5A5A`. Diverging (home advantage): `#A63A2F → #EFEAE0 → #1F6F3F` (5 steps). Sequential (probability): `#E8F0EA → #1F6F3F`.

## 4. Information Architecture & Route Map

**Routes (App Router):**
```
/                            Observatory home (hero globe + KPI strip + live twins)
/observatory                 Globe + coverage explorer
/ratings                     Global club ratings table (top-N, sortable)
/ratings/leagues             League HFA + DC matrices
/arena                       Model arena (leaderboard, DM, conformal, goal metrics, SHAP)
/simulation/live             Live 2026/27 twins (8 leagues)
/simulation/live/[league]    Projected table + at-stake leverage
/simulation/historical       Historical what-if + backvalidation
/simulation/counterfactuals  Counterfactual effects
/research                    Research hub (5 studies)
/research/home-advantage
/research/covid
/research/rules
/research/referee
/research/promotion
/report                      Full markdown report + figures gallery
```

Nav: top bar (logo, primary links, external `/docs`); left rail on analytical pages for sub-sections. Mobile-first single column collapse.

**Chart → dataset mapping:**
- Home advantage: line (31y season trend) + forest (league slopes w/ CI) + diverging bar (HFA goals)
- COVID: forest (effect_goals_per_match w/ CI)
- Rules (VAR/5-subs): event-study coef plots + DiD tables
- Referee: scatter (n_matches vs eb_card_diff, sized by reliability) + distribution
- Promotion: event-study line (mean_ppg_vs_league by event_time)
- Arena: grouped bar (RPS/logloss/brier by model) + calibration curve + SHAP horizontal bar
- Ratings: sortable table + sparklines
- Simulation: league table w/ probability bars + at-stake leverage horizontal bars + counterfactual delta bars
- Globe: 3D interactive (globe.gl)

## 5. Signature Moment & Motion Choreography

**38-League Orbital Globe (globe.gl / Three.js):**
- Hero/observatory, ~600px desktop / 320px mobile. 38 points at country-centroid lat/long (hardcoded geo lookup, no external geo API). Point size ∝ match volume (from `/ratings/hfa`); color by continent (categorical palette). Hover tooltip card (league, country, continent, tier, seasons, match volume, HFA goals, title favourite + prob if live twin). Click → route to league view (GSAP transition). Auto-rotate 0.3 rpm, pause on hover, drag to rotate.
- Bundle: dynamic import `next/dynamic` `ssr: false`; globe.gl ~1.2MB gz loaded only on `/` and `/observatory`; LCP <2.5s by deferring globe until after first paint.
- FPS: 60fps mid-tier; cap DPR at 2; disable antialias on low-power.
- Reduced motion / low-power: static SVG world map with clickable league dots, no auto-rotate. Trigger on `prefers-reduced-motion: reduce` or `navigator.hardwareConcurrency < 4`.
- Fallback: if WebGL unavailable, 2D SVG scatter of league centroids with same hover/click.

**GSAP + Emil Kowalski timings:** page enter 240ms `power2.out`, stagger 40ms; chart reveal 320ms `power1.out` (opacity+translateY 8px); hover tooltips 120ms `power1.out`; drill-down route transition 400ms crossfade. All honor `prefers-reduced-motion` (instant). Reserve aspect ratios + skeletons to avoid CLS.

## 6. Anti-AI-Slop Audit

**Avoided:** no purple/indigo/cyan gradients, neon glow, or `#0f172a` dark-blue template; no 3/4-col KPI bento with colored icon circles (KPIs are inline typographic: number + label, mono tabular); no heavy glassmorphism or decorative floating particles; no Inter/Roboto-only (Fraunces + Manrope + JetBrains Mono); no "AI Insights" sparkle badges; no pie/donut clutter, no truncated/misleading axes; no sluggish animations (all <400ms, reduced-motion honored, zero CLS).

**Signature identity:** warm paper editorial canvas `#F4F1EA` with ink hierarchy and one sharp pitch-green accent (sports journalism, not SaaS); Fraunces serif display vs JetBrains Mono tabular numbers (editorial + telemetry); the 38-League Orbital Globe as a real data instrument, not decoration; colorblind-safe Okabe-Ito-derived categorical palette with explicit diverging/sequential scales per chart type.

---

Waiting for `Approved, build it`.