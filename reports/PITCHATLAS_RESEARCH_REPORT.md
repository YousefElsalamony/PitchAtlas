# PitchAtlas Research Report

**Generated:** 2026-12-28T04:46:18Z  
**Project:** PitchAtlas v1.0.0  
**Scope:** pure-football probabilistic digital twin, dynamic rating engine, model arena and causal sports-science platform across **38 leagues**, **4 continents** and **1995-2026**.

> Every number, table and figure in this report is computed directly from the Parquet/JSON artifacts under `artifacts/`; no synthetic or externally supplied values are used.

## 0. Executive summary

- **Data:** 47 source workbooks (31 European + 16 global extra), 672 sheets and 296,200 raw match rows were reconciled to **296,196 clean Silver matches** after quarantining 4 fixtures with missing final scores. Every non-football commercial column was dropped at the Bronze-to-Silver boundary; the Silver whitelist contains 33 football columns only.
- **Entities:** 1,290 canonical clubs (from 1,324 raw strings), 1,131 canonical referee names, 1,008 partial 2026/27 rows and 468 flagged playoff rows.
- **Ratings:** global Elo is led by **Bayern Munich (2004.6)**, followed by Sp Lisbon and Arsenal; 38 league home-advantage tracks and 38 time-decayed Dixon-Coles fits satisfy all numerical invariants (maximum scoreline-matrix sum error 4.44e-16).
- **Leakage firewall:** all five causal checks pass; 59 pre-match features on 296,196 rows, temporal violations = 0, future-perturbation leakage = 0.0, forbidden feature hits = 0.
- **Model arena (62,130 out-of-sample matches, 2021/22-2025/26):** **ratings_logit** wins on calibrated RPS = **0.20868** (raw 0.20861); meta-stack has the lowest log-loss (1.01787) and ECE (0.00664). 13/15 pairwise Diebold-Mariano comparisons remain significant after BH FDR.
- **Live 2026/27 twin (10,000 simulations per league):** title favourites are AUT SK Rapid (64.2%), B1 St. Gilloise (74.0%), D1 Bayern Munich (75.9%), D2 Hertha (94.5%), DNK Midtjylland (91.0%), E0 Arsenal (87.1%), E1 Middlesbrough (47.7%), E2 Oxford (39.4%), E3 Barnet (55.1%), EC Boreham Wood (90.4%), EGY Pyramids (99.2%), F1 Paris SG (98.8%), F2 St Etienne (75.3%), G1 Panathinaikos (76.8%), I1 Inter (62.6%), I2 Palermo (79.5%), JPN FC Tokyo (84.4%), MEX Cruz Azul (83.5%), N1 PSV Eindhoven (94.7%), P1 Porto (55.7%), POL Lech Poznan (78.3%), ROU Univ. Craiova (94.5%), RUS Zenit (78.8%), SAU Al Hilal Riyadh (74.4%), SC0 Rangers (57.5%), SC1 Partick (69.8%), SC2 Ross County (100.0%), SC3 Clyde (67.6%), SP1 Barcelona (95.7%), SP2 Castellon (92.4%), SWZ Young Boys (49.6%), T1 Galatasaray (74.4%).
- **Historical back-validation:** season-end Brier skill versus the uniform base-rate forecast is positive for every objective; historical as-of cases average **0.883** skill and backtest seasons **0.795**.
- **Home advantage:** season home-goal advantage declined by **-0.0062 goals per season** (p = 1.00e-10), with first-10-cohort mean 0.445 versus last-10 mean 0.302; random-effects meta-analysis across 38 leagues gives -0.0566 per decade (I2 = 80.3%).
- **COVID-19:** 38-league difference-in-differences meta-analysis estimates a pooled home-goal-advantage change of **-0.133 goals per match** (95% CI [-0.173, -0.094], p = 4.30e-11), negative in 33/38 leagues.
- **Rules, referees and promotion:** VAR adoption shows a significant reduction in home foul differential (-0.148, p = 9.60e-05) with no significant total-goals shift; five-substitutions DiD is estimated for 5 outcomes (fouls not estimable); British referees show small but detectable home-card bias (ICC = 0.70%); promoted clubs drop 0.702 points per game relative to their promotion season (paired t = -61.8) and 48.7% are relegated within three seasons.

## 1. Data foundation and medallion lakehouse

### 1.1 Sources and reconciliation

- Bronze ingestion read **47 workbooks** (31 root European workbooks covering 1995/96-2025/26 and 16 global extra workbooks covering 2012-2026/27) with 672 sheets; 8 empty sheets were skipped.
- Excel row handling: 308,955 rows read, 12,755 blank trailing rows dropped, producing 296,200 raw match rows.
- Column governance: **30,869 non-football commercial/market columns** were discarded before Silver (30,635 European + 234 extra); Silver keeps the exact 6-check contract with zero missing final scores and zero missing results.
- Repairs and quarantine: 19 shot-count rows repaired (shots >= shots on target), 1 half-time result recomputed, 4 fixtures quarantined for missing final scores (296,196 Silver rows remain).

| Quarantined fixture | League | Season | Date | Home | Away | Reason |
|:---|:---|:---|:---|:---|:---|:---|
| BRA_2016_1892 | BRA | 2016 | 2016-12-11 | Chapecoense-SC | Atletico-MG | missing_final_score_and_result |
| F2_2025-26_11146 | F2 | 2025/26 | 2025-12-05 | Bastia | Red Star | missing_final_score_and_result |
| G1_2014-15_5199 | G1 | 2014/15 | 2015-05-10 | Niki Volos | OFI | missing_final_score_and_result |
| G1_2018-19_6122 | G1 | 2018/19 | 2019-03-17 | Panathinaikos | Olympiakos | missing_final_score_and_result |

### 1.2 Entity resolution and lineage

- Country-scoped alias resolution merged verified same-club variants (e.g. Middlesboro -> Middlesbrough; F Koln -> FC Koln; Villareal -> Villarreal) while a `do_not_merge` list protects lookalike and reserve sides; 3,113 raw team labels and 4,199 referee labels were normalised.
- Canonical `team_id = slug(country)::slug(club)` persists across tiers and seasons, producing **1,290 clubs** from 1,324 raw strings; 221,268 matches have no recorded referee (structured as missing, never imputed).
- The `team_season_lineage` table carries 16,109 club-season rows with promotion/relegation flags used by the promotion study.

![Data reconciliation](figures/fig01_data_reconciliation.png)
*Figure 1. Clean matches by league/source and season volume; annotations summarise the Bronze-to-Silver reconciliation.*

## 2. Phase 2 - Dynamic rating engine

Five complementary rating systems are updated causally in chronological match order: global ClubElo + Golo Poisson attack/defence dynamics, Glicko-2, Pi-Ratings, per-league time-decayed Dixon-Coles, and league home-advantage state. The Gold match table joins every pre-match prediction to its outcome.

- **Global ratings:** 1290 clubs and 296,196 enriched matches; final global Elo mean 1459.3, median 1446.3, range [946.4, 2004.6].
- **League HFA:** 38 league histories; latest home-goal advantage ranges from 0.214 (SC1) to 0.519 (ROU); latest home-points share spans 0.522 to 0.630.
- **Dixon-Coles:** 38 league fits with rho in [-0.200, 0.037], gamma (home advantage) in [0.102, 0.541], minimum scoreline probability 2.83e-20, and max |scoreline matrix sum - 1| = 4.44e-16.
- **Rating evaluation:** mean league-season RPS (and log-loss) - Elo 0.21191 (1.03635), Golo 0.21029 (1.02259), Glicko 0.21873 (1.05044), Pi 0.21689 (1.04225), Dixon-Coles 0.22500 (1.07741).

**Top 10 clubs by final global Elo**

| Rank | Club | Country | Last league | Elo | Glicko-2 | Pi overall |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Bayern Munich | Germany | D1 | 2004.6 | 2061.7 | 0.682 |
| 2 | Sp Lisbon | Portugal | P1 | 1965.0 | 2038.3 | 0.623 |
| 3 | Arsenal | England | E0 | 1959.3 | 2091.7 | 0.541 |
| 4 | Olympiakos | Greece | G1 | 1944.6 | 2033.1 | 0.452 |
| 5 | Benfica | Portugal | P1 | 1939.6 | 2034.1 | 0.622 |
| 6 | Barcelona | Spain | SP1 | 1937.6 | 1971.6 | 0.643 |
| 7 | Man City | England | E0 | 1935.7 | 2057.1 | 0.473 |
| 8 | Inter | Italy | I1 | 1933.2 | 1989.1 | 0.580 |
| 9 | Galatasaray | Turkey | T1 | 1930.6 | 2019.4 | 0.559 |
| 10 | PSV Eindhoven | Netherlands | N1 | 1926.6 | 1982.1 | 0.596 |

![Global club ratings](figures/fig02_global_ratings.png)
*Figure 2. Top-20 clubs by Elo (left) and agreement between Elo and Glicko-2 across all 1,290 clubs (right).*

![Dixon-Coles structure](figures/fig04_dixon_coles.png)
*Figure 4. Club attack versus defence weakness in Europe's top five leagues (left) and league home-advantage parameter gamma across all 38 fits (right).*

## 3. Phase 3 - Causal feature store, leakage firewall and model arena

### 3.1 Causal features and leakage firewall

The feature store contains **59 pre-match features** across **296,196 matches** in six families (ratings, Golo, form, season-to-date, league priors, context) with zero missing values. Rows sharing a calendar date are batched: features for every match on date D are written before any result from date D updates state, guaranteeing strict `last_match_date < date` even when a club appears twice on one date across tiers.

| Firewall check | Result | Evidence |
|:---|:---|:---|
| Temporal guard | PASS | home/away last-match dates >= current date: 0/0 of 296,196 rows |
| Self-row invariance | PASS | target-row max feature change = 0.0 (E0_2025-26_11697); subsequent rows change by up to 20.39 |
| Future perturbation | PASS | 3,813 future rows perturbed; past max change = 0.0, future max change = 366.7 |
| Forbidden feature scan | PASS | 59 features scanned; 0 hits |
| Target-shuffle canary | PASS | aligned RPS 0.20983 vs shuffled 0.22912; log-loss 1.0227 vs 1.0789; accuracy 0.4877 vs 0.4342 |

### 3.2 Out-of-sample model arena

Walk-forward evaluation uses burn-in 2020/21 and five out-of-sample season cutoffs (2021/22-2025/26 for European leagues; 2021-2025 for calendar-year leagues), giving **62,130 OOS matches** and 59 features. Seven models are compared: climatology, time-decayed Dixon-Coles, ratings-logit, LightGBM GBDT, PyTorch neural Poisson heads, a meta-stack multinomial logistic stack of the five base models, and the calibrated variants.

| Rank | Model | Calib RPS | Calib log-loss | Brier | ECE | Accuracy | Raw RPS | Raw log-loss |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | ratings_logit | 0.20868 | 1.01788 | 0.60991 | 0.00933 | 0.49198 | 0.20861 | 1.01768 |
| 2 | meta_stack | 0.20873 | 1.01787 | 0.60993 | 0.00664 | 0.49031 | 0.20873 | 1.01787 |
| 3 | neural | 0.20891 | 1.01897 | 0.61062 | 0.00918 | 0.49070 | 0.20883 | 1.01893 |
| 4 | gbdt | 0.20906 | 1.01941 | 0.61092 | 0.01147 | 0.49123 | 0.20895 | 1.01938 |
| 5 | dixon_coles | 0.21684 | 1.04534 | 0.62784 | 0.01674 | 0.46815 | 0.21793 | 1.05152 |
| 6 | climatology | 0.22812 | 1.07522 | 0.65055 | 0.01467 | 0.43586 | 0.22837 | 1.07561 |

**Goal-expectation metrics** (actual means: home 1.4915, away 1.1947)

| Model | N | Poisson deviance | MAE goals | MAE home | MAE away | Mean lambda home | Mean lambda away |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dixon_coles | 62130 | 1.2079 | 0.9227 | 0.9759 | 0.8695 | 1.4380 | 1.1467 |
| neural | 62130 | 1.1229 | 0.8979 | 0.9495 | 0.8462 | 1.4913 | 1.1804 |
| golo | 62130 | 1.1439 | 0.9106 | 0.9707 | 0.8506 | 1.5664 | 1.1626 |

**Diebold-Mariano tests:** 15 pairwise comparisons of calibrated RPS with Newey-West HAC (lag 10), block bootstrap and BH FDR; **13 pairs remain significant at q < 0.05**. The strongest separation is climatology vs ratings_logit (p = <1e-300, q = <1e-300).

**Split-conformal prediction sets (pooled 31,061 calibration / 31,069 test halves)**

| Method | Target | Mean empirical coverage | Mean set size | N test |
| :--- | ---: | ---: | ---: | ---: |
| APS | 90% | 0.9023 | 2.517 | 31069 |
| APS | 95% | 0.9513 | 2.718 | 31069 |
| LAC | 90% | 0.9013 | 2.485 | 31069 |
| LAC | 95% | 0.9506 | 2.702 | 31069 |

![Arena leaderboard](figures/fig05_arena_leaderboard.png)
*Figure 5. Out-of-sample RPS before and after post-hoc calibration (left) and season-by-season RPS trajectories (right).*

![Calibration reliability](figures/fig06_calibration_reliability.png)
*Figure 6. Reliability curves on calibrated predictions (left) and Expected Calibration Error across raw, temperature and Dirichlet scaling variants (right).*

![Conformal coverage](figures/fig07_conformal_coverage.png)
*Figure 7. Empirical-minus-target coverage in percentage points (left; green band +/-2 pp) and average prediction-set size (right) for LAC and APS conformal methods.*

### 3.3 Explainability

SHAP explanations were computed on 1,500 matches from the held-out 2024 cohort using the final GBDT booster (ok); mean |SHAP| across all 59 features is 0.0095.

| Feature | Mean |SHAP| home | Mean |SHAP| draw | Mean |SHAP| away | Mean |SHAP| overall |
| :--- | ---: | ---: | ---: | ---: |
| elo_diff_prior | 0.1630 | 0.0328 | 0.0932 | 0.0963 |
| elo_diff_hfa | 0.0437 | 0.0098 | 0.1560 | 0.0698 |
| golo_lambda_diff | 0.0462 | 0.0085 | 0.0265 | 0.0271 |
| season_gd_diff | 0.0297 | 0.0055 | 0.0209 | 0.0187 |
| home_winrate | 0.0227 | 0.0094 | 0.0165 | 0.0162 |
| away_winrate | 0.0145 | 0.0062 | 0.0272 | 0.0160 |
| matches_played_diff | 0.0271 | 0.0055 | 0.0148 | 0.0158 |
| golo_lambda_away | 0.0032 | 0.0096 | 0.0312 | 0.0147 |
| away_matches_played | 0.0163 | 0.0055 | 0.0173 | 0.0131 |
| league_home_win_prior | 0.0098 | 0.0032 | 0.0229 | 0.0119 |

Dominant signals are rating differences and the goal-expectation difference: `elo_diff_prior` (mean |SHAP| 0.0963 if present) and `elo_diff_hfa` lead both SHAP and split-gain importance, with Golo lambda difference third. Full per-feature explainability tables are in `artifacts/models/shap_global.parquet`, `feature_importance.parquet` and `permutation_importance.parquet`.

## 4. Phase 4 - Probabilistic season twin, At-Stake and counterfactuals

### 4.1 Live 2026/27 At-Stake season twin

The live twin runs 10,000 vectorised Monte Carlo season simulations per league for the 32 active 2026/27 leagues with partial 2026/27 data (AUT, B1, D1, D2, DNK, E0, E1, E2, E3, EC, EGY, F1, F2, G1, I1, I2, JPN, MEX, N1, P1, POL, ROU, RUS, SAU, SC0, SC1, SC2, SC3, SP1, SP2, SWZ, T1). Remaining fixtures are **constructed** from each league's prior-season directed pair-count template with a one-home-fixture floor per ordered pair, minus matches already played; the fixture-construction note is recorded verbatim in `artifacts/simulation/live_summary.json` and flagged in the app.

| League | As of | Played | Remaining | Teams | Title favourite | P(title) | Second favourite | P(second) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AUT | 2026-12-13 | 96 | 86 | 12 | SK Rapid | 0.642 | LASK | 0.179 |
| B1 | 2026-12-20 | 135 | 171 | 18 | St. Gilloise | 0.740 | Club Brugge | 0.257 |
| D1 | 2026-12-20 | 126 | 180 | 18 | Bayern Munich | 0.759 | Leverkusen | 0.116 |
| D2 | 2026-12-20 | 144 | 162 | 18 | Hertha | 0.945 | Magdeburg | 0.044 |
| DNK | 2026-12-07 | 102 | 72 | 12 | Midtjylland | 0.910 | FC Copenhagen | 0.039 |
| E0 | 2026-12-21 | 160 | 220 | 20 | Arsenal | 0.871 | Man City | 0.102 |
| E1 | 2026-12-19 | 264 | 288 | 24 | Middlesbrough | 0.477 | Wolves | 0.255 |
| E2 | 2026-12-22 | 232 | 320 | 24 | Oxford | 0.394 | Stockport | 0.283 |
| E3 | 2026-12-20 | 238 | 314 | 24 | Barnet | 0.551 | Chesterfield | 0.127 |
| EC | 2026-12-26 | 278 | 274 | 24 | Boreham Wood | 0.904 | Carlisle | 0.062 |
| EGY | 2026-12-28 | 122 | 68 | 20 | Pyramids | 0.992 | Al Ahly SC | 0.007 |
| F1 | 2026-12-13 | 126 | 180 | 18 | Paris SG | 0.988 | Marseille | 0.010 |
| F2 | 2026-12-14 | 135 | 171 | 18 | St Etienne | 0.753 | Reims | 0.161 |
| G1 | 2026-12-23 | 105 | 77 | 14 | Panathinaikos | 0.768 | Olympiakos | 0.127 |
| I1 | 2026-12-20 | 160 | 220 | 20 | Inter | 0.626 | Lazio | 0.195 |
| I2 | 2026-12-20 | 180 | 200 | 20 | Palermo | 0.795 | Modena | 0.190 |
| JPN | 2026-12-19 | 199 | 181 | 20 | FC Tokyo | 0.844 | Sanfrecce Hiroshima | 0.102 |
| MEX | 2026-12-14 | 167 | 174 | 18 | Cruz Azul | 0.835 | Toluca | 0.095 |
| N1 | 2026-12-20 | 151 | 155 | 18 | PSV Eindhoven | 0.947 | Ajax | 0.026 |
| P1 | 2026-12-22 | 134 | 172 | 18 | Porto | 0.557 | Benfica | 0.407 |
| POL | 2026-12-17 | 162 | 144 | 18 | Lech Poznan | 0.783 | Gornik Zabrze | 0.184 |
| ROU | 2026-12-21 | 159 | 134 | 16 | Univ. Craiova | 0.946 | FC Rapid Bucuresti | 0.035 |
| RUS | 2026-08-02 | 16 | 224 | 16 | Zenit | 0.788 | Krasnodar | 0.201 |
| SAU | 2026-12-28 | 144 | 162 | 18 | Al Hilal Riyadh | 0.744 | Qadisiya | 0.135 |
| SC0 | 2026-12-20 | 111 | 87 | 12 | Rangers | 0.575 | Celtic | 0.416 |
| SC1 | 2026-12-23 | 96 | 84 | 10 | Partick | 0.698 | Dunfermline | 0.274 |
| SC2 | 2026-12-23 | 97 | 83 | 10 | Ross County | 1.000 | Hamilton | 0.000 |
| SC3 | 2026-12-23 | 91 | 89 | 10 | Clyde | 0.676 | Stranraer | 0.322 |
| SP1 | 2026-12-21 | 172 | 208 | 20 | Barcelona | 0.957 | Real Madrid | 0.043 |
| SP2 | 2026-12-21 | 209 | 253 | 22 | Castellon | 0.924 | Almeria | 0.051 |
| SWZ | 2026-12-20 | 107 | 105 | 12 | Young Boys | 0.496 | Lugano | 0.442 |
| T1 | 2026-12-21 | 144 | 162 | 18 | Galatasaray | 0.744 | Amedspor | 0.080 |

**Highest At-Stake leverage remaining fixtures.** At-Stake leverage for a club is `|P(objective | win) - P(objective | loss)|`, re-ranking the same sampled scorelines with one fixture forced to a representative home win, draw or away win (common random numbers).

| League | Club | Opponent | Objective | Current P | P | win | P | draw | P | loss | Leverage |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 | AEK | Olympiakos | top_k | 0.4895 | 0.6820 | 0.4397 | 0.2345 | 0.4475 |
| EGY | Zamalek SC | Al Ittehad | top_k_alt | 0.5795 | 0.7710 | 0.5477 | 0.3825 | 0.3885 |
| EGY | Abo Qir Semad | Petrojet | relegation | 0.3347 | 0.1100 | 0.3118 | 0.4880 | 0.3780 |
| EGY | El Geish | El Gounah | relegation | 0.3695 | 0.2082 | 0.4293 | 0.5835 | 0.3753 |
| EGY | Al Ahly SC | Zamalek SC | top_k | 0.6028 | 0.7967 | 0.6195 | 0.4420 | 0.3547 |
| G1 | Asteras Tripolis | Atromitos | relegation | 0.4198 | 0.2057 | 0.3962 | 0.5547 | 0.3490 |
| EGY | Al Ahly SC | Al Ittehad | top_k | 0.6028 | 0.7428 | 0.5425 | 0.3945 | 0.3483 |
| SC0 | Rangers | Celtic | title | 0.5727 | 0.7400 | 0.5757 | 0.3932 | 0.3468 |

![Live At-Stake](figures/fig08_live_at_stake.png)
*Figure 8. Live 2026/27 title probabilities for each league's favourite and second favourite (left) and the highest-leverage remaining fixtures across all objectives (right).*

## 5. Historical as-of cases, back-validation and counterfactuals

### 5.1 Historical as-of cases and season-end back-validation

Six historical cases freeze the table at matchday 30 (or 28 for the 18-club Bundesliga): four showcase `historical_at_stake` cases (E0 2021/22, E0 2023/24, SP1 2024/25, D1 2023/24) and two `backtest_season` cases (E0 2024/25, E0 2025/26). For each case the twin forecasts title, top-k (k=4), top-k-alt (k=5) and relegation (3 for 18-20 club leagues, 2 otherwise), then scores the season-end outcome with Brier score and Brier skill versus the uniform base-rate forecast.

| Case type | League | Season | As of | Matchday | Played | Remaining | Teams |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| historical_at_stake | E0 | 2021/22 | 2022-04-08 | 30 | 300 | 80 | 20 |
| historical_at_stake | E0 | 2023/24 | 2024-04-03 | 30 | 300 | 80 | 20 |
| historical_at_stake | SP1 | 2024/25 | 2025-04-11 | 30 | 300 | 80 | 20 |
| historical_at_stake | D1 | 2023/24 | 2024-04-07 | 28 | 252 | 54 | 18 |
| backtest_season | E0 | 2024/25 | 2025-04-05 | 30 | 300 | 80 | 20 |
| backtest_season | E0 | 2025/26 | 2026-03-15 | 30 | 300 | 80 | 20 |

| Case type | Objective | N cases | Mean Brier | Uniform base Brier | Mean Brier skill vs base |
| :--- | ---: | ---: | ---: | ---: | ---: |
| backtest_season | relegation | 2 | 0.00885 | 0.12750 | 0.9306 |
| backtest_season | title | 2 | 0.00004 | 0.04750 | 0.9991 |
| backtest_season | top_k | 2 | 0.05072 | 0.16000 | 0.6830 |
| backtest_season | top_k_alt | 2 | 0.04757 | 0.18750 | 0.7463 |
| historical_at_stake | relegation | 4 | 0.02393 | 0.13035 | 0.8164 |
| historical_at_stake | title | 4 | 0.01652 | 0.04874 | 0.6610 |
| historical_at_stake | top_k | 4 | 0.01691 | 0.16321 | 0.8964 |
| historical_at_stake | top_k_alt | 4 | 0.00477 | 0.19078 | 0.9750 |

### 5.2 Model-conditional counterfactual simulations

Each scenario re-runs the live twin with common random numbers (the same seed and fixture set as the live baseline, which is why every baseline objective probability in `counterfactual_effects.parquet` matches the live twin exactly). Structural changes are applied to the stated focal clubs/fixtures only.

- **`xg_boost_0_2`**: Title favourite of each live league gets +0.2 expected goals in every remaining fixture it plays; opponents' lambdas unchanged.
- **`neutral_venue`**: Home-field advantage removed from all remaining fixtures via home lambda -> home lambda * exp(-gamma) from the league's time-decayed Dixon-Coles fit.
- **`promotion_shock`**: Club with highest baseline relegation probability replaced by a synthetic promoted-calibre squad (attack = league mean - 0.20, defence weakness = league mean + 0.20) inheriting its points and goal record.

| Scenario | Objective | League-team rows | Mean |delta| | Max |delta| | Mean delta (conservation) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| neutral_venue | title | 124 | 0.00321 | 0.0622 | +1.90e-18 |
| neutral_venue | top_k | 124 | 0.00495 | 0.0584 | -2.80e-20 |
| neutral_venue | relegation | 124 | 0.00365 | 0.0344 | +2.97e-20 |
| promotion_shock | title | 124 | 0.00069 | 0.0139 | +6.44e-19 |
| promotion_shock | top_k | 124 | 0.00294 | 0.0332 | +1.29e-18 |
| promotion_shock | relegation | 124 | 0.01280 | 0.5645 | +1.27e-18 |
| xg_boost_0_2 | title | 124 | 0.00952 | 0.1129 | +0.00e+00 |
| xg_boost_0_2 | top_k | 124 | 0.00268 | 0.0255 | +7.83e-19 |
| xg_boost_0_2 | relegation | 124 | 0.00149 | 0.0102 | -7.10e-19 |

**Per-league headline counterfactual shifts**

| League | Focal favourite | P(title) base | xG boost P(title) | Delta title | Neutral venue largest title drop | Promotion-shock club | Relegation base -> after |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AUT | SK Rapid | 0.642 | 0.754 | +0.112 | -0.013 | A. Lustenau | 0.997 -> 0.988 |
| DNK | Midtjylland | 0.910 | 0.954 | +0.045 | -0.019 | Lyngby | 0.966 -> 0.983 |
| JPN | FC Tokyo | 0.844 | 0.906 | +0.061 | -0.007 | Avispa Fukuoka | 0.986 -> 0.973 |
| MEX | Cruz Azul | 0.835 | 0.907 | +0.072 | -0.062 | Atlante | 0.878 -> 0.766 |
| POL | Lech Poznan | 0.783 | 0.857 | +0.075 | -0.023 | Radomiak Radom | 0.842 -> 0.874 |
| ROU | Univ. Craiova | 0.946 | 0.972 | +0.026 | -0.003 | FC Voluntari | 0.999 -> 0.997 |
| RUS | Zenit | 0.788 | 0.875 | +0.086 | -0.036 | Rodina Moscow | 0.996 -> 0.431 |
| SWZ | Young Boys | 0.496 | 0.609 | +0.113 | -0.029 | Vaduz | 0.998 -> 1.000 |

*Caveats:* All scenarios are model-conditional simulations on the constructed remaining-fixture template; they are illustrative structural what-ifs, not causal field experiments, and share Monte Carlo noise of 10,000 draws per league.

![Back-validation and counterfactuals](figures/fig09_backvalidation_counterfactuals.png)
*Figure 9. Back-validation Brier skill versus the uniform base-rate forecast by objective (left) and mean/maximum absolute counterfactual probability shifts across the eight live leagues (right).*

## 6. Phase 5 - Causal sports-science studies

### 6.1 Home Advantage over 31 years

Sample: **294,720 regular matches**, 32 season cohorts (1995/96-2026; 2026 is a calendar-year cohort for eight calendar-format leagues, while partial 2026/27 rows are excluded), 38 leagues.

- Season-level OLS trend in home-goal advantage: **-0.00619 per season** (SE 0.00096, 95% CI [-0.00807, -0.00431], p = 1.00e-10).
- Match-level league-FE regression with league-season clustered SEs: home goal difference trend **-0.00690 per season** (p = 9.36e-36); post-COVID level shift -0.00597 (p = 0.5654).
- DerSimonian-Laird random-effects meta-analysis of the 38 league-specific decade slopes: pooled **-0.0566 goals per match per decade** (95% CI [-0.0745, -0.0388], z = -6.22, p = 5.03e-10), Q = 187.83 on 37 df, I2 = 80.3%.
- Heterogeneity: 30/38 leagues have negative slopes and 18 remain significant at BH FDR 5%. First-10-cohort mean home-goal advantage is 0.445 versus 0.302 for the last 10 cohorts; peak 1996/97 (0.497), trough 2020 (0.201).
- *Caveats:* Observational league data; trend regressions condition on league fixed effects only and cannot separate rule, schedule, travel, crowd or tactical mechanisms. 2025/26 is the last complete season in the local data; 2026/27 partial live rows are excluded.

![Home advantage](figures/fig03_home_advantage.png)
*Figure 3. Season home-goal advantage with fitted linear trend (left) and latest-season home-goal advantage across 38 leagues (right).*

### 6.2 COVID-19 and home advantage: 38-league meta-analysis

Design: exposed window 2020-06-01 to 2021-05-31 (13,389 matches) versus the 2 immediately preceding completed seasons (23,070 matches), per-league Welch-style difference-in-differences with DerSimonian-Laird random effects.

| Outcome | k | Pooled effect | 95% CI | p | I2 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Home-goal advantage (goals/match) | 38 | -0.1335 | [-0.1732, -0.0938] | 4.30e-11 | 14.3% |
| Home win share | 38 | -0.0345 | [-0.0461, -0.0229] | 5.40e-09 | 15.7% |
| Home points share | 38 | -0.0331 | [-0.0434, -0.0229] | 2.79e-10 | 20.4% |

- Direction: the home-goal-advantage effect is negative in **33/38 leagues**; unweighted mean -0.1401 and median -0.1395 goals per match.
- Sensitivity excluding the three leagues that ended early (F1, F2, N1): k = 35, pooled goals -0.1325 (95% CI [-0.1702, -0.0948], p = 5.55e-12), I2 = 0.0%.
- Tier subgroups: top-tier leagues k = 27 pooled -0.1596 (p = 7.86e-12); lower-tier leagues k = 11 pooled -0.0815 (p = 0.0260).
- Largest declines: N1 -0.393; F1 -0.385; IRL -0.336; CHN -0.314; G1 -0.307. Largest increase: SWZ +0.181; F2 +0.166; SC1 +0.121.
- *Caveats:* Exposed matches span behind-closed-doors and partially attended fixtures; no individual attendance data exist in the source. Baseline seasons are the two completed seasons immediately before the first exposed season. Effects are observational differences, not randomised, and several leagues had shortened or disrupted formats.

### 6.3 VAR adoption and five-substitutions shock (DiD)

- **VAR adoption:** staggered DiD across 48,608 matches (2012-2025), treated leagues D1/I1 (2017/18), SP1/F1 (2018/19), E0 (2019/20) with controls B1, N1, P1, T1, G1, SC0. Outcome-level estimates use league and season fixed effects with league-clustered SEs.
- **Five substitutions:** DiD comparing 21 rich leagues with non-rich comparators across 132,934 matches (2015-2025) around the universal 2020/21 change.

**VAR adoption DiD estimates**

| Outcome | Coef | SE | 95% CI | p | N | Estimable |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| yellow_total | -0.0533 | 0.2157 | [-0.4760, +0.3695] | 0.8050 | 41,576 | yes |
| home_card_diff | -0.0470 | 0.0648 | [-0.1739, +0.0799] | 0.4680 | 41,576 | yes |
| fouls_total | -1.1186 | 1.5416 | [-4.1401, +1.9029] | 0.4681 | 40,619 | yes |
| home_fouls_diff | -0.1484 | 0.0381 | [-0.2230, -0.0738] | 9.60e-05 | 40,619 | yes |
| goals_total | -0.0007 | 0.0675 | [-0.1329, +0.1316] | 0.9919 | 48,608 | yes |
| home_gd | -0.0534 | 0.0386 | [-0.1290, +0.0222] | 0.1664 | 48,608 | yes |
| home_win | -0.0116 | 0.0110 | [-0.0332, +0.0101] | 0.2950 | 48,608 | yes |

**Five-substitutions DiD estimates**

| Outcome | Coef | SE | p | N | Estimable | Reason |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| goals_total | -0.0120 | 0.0436 | 0.7828 | 132,934 | yes | ok |
| home_gd | -0.0183 | 0.0244 | 0.4527 | 132,934 | yes | ok |
| home_win | -0.0022 | 0.0081 | 0.7879 | 132,934 | yes | ok |
| yellow_total | -0.6267 | 0.0804 | 6.53e-15 | 77,285 | yes | ok |
| fouls_total | n/a | n/a | n/a | 70,090 | no | no non-rich comparator league has observed fouls_total in both pre- and post-2020/21 periods |
| home_card_diff | -0.0006 | 0.0162 | 0.9695 | 77,285 | yes | ok |
| home_fouls_diff | n/a | n/a | n/a | 70,090 | no | no non-rich comparator league has observed home_fouls_diff in both pre- and post-2020/21 periods |

- Headline readings: VAR adoption is associated with lower home foul differential (-0.148, p = 9.60e-05) while total goals (-0.0007, p = 0.9919) and home win share (-0.0116, p = 0.2950) are near zero. Five-substitutions estimates for goals, home goal difference and home win are small and imprecise; the cards contrast is fragile (only EC as non-rich comparator) and fouls outcomes are not estimable because no non-rich league records fouls in both periods.
- *Caveats:* VAR adoption is staggered and non-random across leagues; comparison leagues may have adopted VAR later or used different disciplinary reporting standards, and cards/fouls are only recorded for a subset of leagues in the source data. The five-substitutions change was adopted universally in 2020/21 and coincided with COVID-19 fixture congestion, so the rich-vs-other contrast is an associational DiD, not a clean causal effect. For cards, EC (National League) is the only non-rich league with recorded cards in both periods, so that contrast is fragile; fouls are not recorded by non-rich leagues after 2020/21 and are therefore not estimable as a DiD. Standard errors cluster on league and with few clusters p-values are approximate.

### 6.4 British referee lab

Sample: 72,949 matches in 9 British leagues (E0, E1, E2, E3, EC, SC0, SC1, SC2, SC3), 980 distinct referees, 558 with at least 20 matches.

| Quantity | Estimate |
|:---|---:|
| Grand mean card differential (home minus away) | -0.3779 |
| Grand mean home win rate | 0.4363 |
| Grand mean home goal difference | +0.2957 |
| Between-referee variance (sigma2_b) | 0.02266 |
| Within-referee variance (sigma2_w) | 3.2369 |
| Intra-class correlation (ICC) | 0.695% |
| Empirical-Bayes SD of card bias | 0.0904 |
| Empirical-Bayes p95 - p05 | 0.2957 |
| WLS slope of home win rate on EB card bias | -0.0807 (SE 0.0178, p = 5.74e-06) |
| England vs Scotland mean EB bias | -0.3866 vs -0.3667 (Welch t = -2.02, p = 0.0450) |

- Most home-biased shrunk referees: A Taylor (-0.033, n=590), B Madden (-0.097, n=239), E Swallow (-0.104, n=97). Least home-biased: P Dowd (-0.665, n=424), M Fletcher (-0.652, n=144), S Tanner (-0.649, n=247).
- *Caveats:* Referee identifiers exist only for British leagues plus a few other top flights in the source data. Card differentials partly reflect team styles and match context; empirical-Bayes shrinkage corrects small-sample noise but not confounding by which clubs a referee handles.

### 6.5 Promotion shock across six national pyramids

Sample: **819 promotion events** across england, scotland, germany, italy, spain, france (england: 339, scotland: 141, italy: 93, spain: 88, france: 82, germany: 76). Event time is the season relative to the first season after promotion (event -1 is the promotion season in the lower tier; event 0 is the first top-tier season).

| Event time | N events | Mean PPG | PPG vs league | Mean GD/game | GD vs league | Share still in league |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| -1 | 819 | +1.865 | +0.505 | +0.674 | +0.674 | 0.000 |
| 0 | 819 | +1.163 | -0.206 | -0.317 | -0.317 | 1.000 |
| 1 | 788 | +1.298 | -0.069 | -0.104 | -0.104 | 0.681 |
| 2 | 752 | +1.296 | -0.070 | -0.102 | -0.102 | 0.616 |
| 3 | 709 | +1.298 | -0.069 | -0.098 | -0.098 | 0.557 |

- Paired promotion-to-first-season change: mean PPG 1.865 -> 1.163, drop **-0.702** (SE 0.011, t = -61.81); relative-to-league drop -0.711 (t = -62.34).
- Survival: 68.1% of promoted clubs remain in the promoted league in year 1 (n = 788); 31.9% leave, and 86.5% of leavers drop down a tier. Within three seasons 48.7% are relegated (n = 789) and 19.6% are promoted again.
- *Caveats:* Event-time comparisons against a different tier at -1 partly reflect tier difficulty rather than a pure causal shock; later event times condition on staying in the data and in the division (survivorship). Promoted clubs are not randomly assigned and squad investment is unobserved.

![Research synthesis](figures/fig10_research_synthesis.png)
*Figure 10. A: COVID-19 league-level home-goal effects with pooled DL estimate; B: distribution of empirical-Bayes referee card bias; C: promotion event-study points-per-game gap versus league average; D: VAR and five-substitution DiD coefficients with 95% confidence intervals.*

## 7. Verification, reproducibility and handoff

- **Pure-football contract:** Silver, Gold, Feature, model, simulation and research artifacts are checked against the whitelist and repository terminology scan; the test suite asserts zero forbidden terms across code, configs, docs, reports, app and artifacts.
- **Causal firewall:** temporal guard, self-row invariance, future perturbation, forbidden-feature scan and target-shuffle canary all pass with the values in Section 3.1.
- **Numerical invariants:** Dixon-Coles scoreline matrices sum to 1 within floating point; Elo updates are zero-sum per match; simulation objective probabilities sum to 1 per league; conditional At-Stake probabilities are bounded in [0, 1]; the live and counterfactual baselines share common random numbers.
- **Reproduce everything:**

```bash
pitchatlas all --force        # ingest -> ratings -> features -> arena -> explain -> simulate -> research -> figures -> report -> handoff
pitchatlas handoff            # rebuild manifests only
pytest -q                     # full contract, leakage, invariant and artifact test suite
uvicorn app.api:app --port 8000
streamlit run app/dashboard.py
```

- **Artifact manifests:** `artifacts/run_manifest.json` stores data/config/code fingerprints and nested phase records; `artifacts/handoff_manifest.json` inventories every headline artifact, figure and report with hashes and verification summary.
- **Runtime environment:** Python 3.13.14 on Windows 11.

## 8. Unified Global Expansion Atlas (1872–2026)

Beyond the 40-league PitchAtlas platform (508,788 clean matches · 2,367 clubs · 62,130 walk-forward tests, built on the 38-league core empirical lakehouse: 296,196 matches, 1995–2026), PitchAtlas integrates founding-era domestic archives back to 1888 (508,788 club matches across 40 leagues and 2,367 canonical clubs), full historical and live 2026/27 coverage for Egypt (`EGY`) and Saudi Arabia (`SAU`), 50,093 international fixtures (1872–2026, 119 rated nations), continental club honours across UEFA/CAF/AFC/CONMEBOL, and a Day-1 archive spanning 23 competitions and 1,203 editions (1891–2026).

![Global Executive Atlas](figures/fig11_global_atlas_overview.png)
*Figure 11. PitchAtlas global executive overview: 154-year match volume, continental footprint, goal-scoring evolution (1890–2026), and multi-domain simulation scale.*

![MENA Football Spotlight](figures/fig12_mena_egypt_saudi_spotlight.png)
*Figure 12. MENA spotlight: Egyptian Premier League and Saudi Pro League unified club Elo rankings and 10,000-run live 2026/27 digital twin projections.*

![Ten-League Live Twins](figures/fig13_live_2026_27_ten_league_twins.png)
*Figure 13. Live 2026/27 ten-league digital twin tracker: season completion progress and title-race competitiveness map.*

![International & World Cup Atlas](figures/fig14_international_world_cup_atlas.png)
*Figure 14. International football and FIFA World Cup atlas (1872–2026): current vs all-time peak national Elo (highlighting Egypt, Saudi Arabia, and Palestine), World Cup honours, and tournament match volume.*

![UCL & Continental Dynasties](figures/fig15_ucl_continental_dynasties.png)
*Figure 15. UEFA Champions League all-time dynasties (1955–2026), live 2026/27 League Phase standings, and CAF / AFC / CONMEBOL club honours.*

![Day-1 Archive & Golden Boot](figures/fig16_day1_archive_honours_era.png)
*Figure 16. Day-1 historical archive (1891–2026): all-time league champions, 2026/27 Golden Boot leaders, competition timelines, and verified individual honours.*

### Figure manifest

| File | Title | DPI | Bytes | SHA-256 |
| :--- | ---: | ---: | ---: | ---: |
| fig01_data_reconciliation.png | Unified data reconciliation: 40 leagues, 508,788 club + 50,093 international matches | 360 | 945,880 | 367736eba1b1... |
| fig02_global_ratings.png | Global club strength: unified 40-league Elo, Glicko-2 cross-check & league depth | 360 | 1,234,526 | 4c951265d168... |
| fig03_home_advantage.png | Home advantage: 31-year structural decline and all 40 unified leagues ranked | 360 | 1,096,731 | b296063bf252... |
| fig04_dixon_coles.png | Dixon-Coles club attack/defence structure and league low-score correlation | 360 | 954,092 | fefc2e7ae4ff... |
| fig05_arena_leaderboard.png | Model arena: 6-model walk-forward leaderboard, trajectories & scorecard | 360 | 1,169,751 | 7995f85a3cf3... |
| fig06_calibration_reliability.png | Calibration reliability curves and post-hoc ECE reduction | 360 | 884,425 | 812f7049eeb7... |
| fig07_conformal_coverage.png | Conformal prediction coverage guarantees and set-size efficiency | 360 | 777,136 | 93c21a934620... |
| fig08_live_at_stake.png | Live 2026/27 title probabilities (all 10 leagues incl. EGY & SAU) and At-Stake leverage | 360 | 979,300 | 3b7239648c0c... |
| fig09_backvalidation_counterfactuals.png | Historical back-validation Brier skill and counterfactual stress tests | 360 | 658,496 | 14a98fba8bc6... |
| fig10_research_synthesis.png | Causal sports-science synthesis: COVID-19, referees, promotion & rule reforms | 360 | 905,720 | e0ed046c3081... |
| fig11_global_atlas_overview.png | Global Executive Atlas: 154-year footprint, goal-scoring history & platform scale | 360 | 1,152,496 | 78907e1f0d19... |
| fig12_mena_egypt_saudi_spotlight.png | MENA Football Spotlight: Egyptian Premier League & Saudi Pro League deep-dive | 360 | 870,101 | b4a6db314ab2... |
| fig13_live_2026_27_ten_league_twins.png | 2026/27 Ten-League Live Digital Twin progress and title-race competitiveness map | 360 | 789,813 | 9069a846cda3... |
| fig14_international_world_cup_atlas.png | International football & FIFA World Cup Atlas (1872-2026, 119 rated nations) | 360 | 1,008,450 | c9338fecb6ad... |
| fig15_ucl_continental_dynasties.png | UEFA Champions League (1955-2026) and CAF/AFC/CONMEBOL continental dynasties | 360 | 881,105 | 82bb84d65b04... |
| fig16_day1_archive_honours_era.png | Day-1 historical archive (1891-2026), individual honours & 2026/27 Golden Boot races | 360 | 1,128,883 | 90e8ca89bc98... |
