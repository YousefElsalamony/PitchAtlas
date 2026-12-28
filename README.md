# PitchAtlas

**A pure-football probabilistic digital twin, dynamic rating engine, and 31-year causal sports-science platform.**  
40 leagues · 4 continents · 508,788 clean matches · 1,290 clubs · 1888/89 to 2026/27

PitchAtlas turns raw historical football results into a reproducible medallion lakehouse, five causal research studies, a walk-forward six-family model arena, a 10,000-run Monte Carlo season twin with what-if counterfactuals, and an editorial quant cockpit (Streamlit) plus a typed FastAPI service and a Next.js web application. Every number in the report, API, dashboard and this README is derived from the precomputed artifacts under `artifacts/` and `reports/`; no synthetic or externally supplied values are used.

---

## Contents

- [Headline results](#headline-results)
- [Architecture](#architecture)
- [Data foundation and pure-football contract](#data-foundation-and-pure-football-contract)
- [Rating engine](#rating-engine)
- [Causal feature store and leakage firewall](#causal-feature-store-and-leakage-firewall)
- [Model arena, calibration and conformal coverage](#model-arena-calibration-and-conformal-coverage)
- [Explainability](#explainability)
- [Live season twin, At-Stake and counterfactuals](#live-season-twin-at-stake-and-counterfactuals)
- [Five causal sports-science studies](#five-causal-sports-science-studies)
- [Figures](#figures)
- [Editorial cockpit, API and Next.js app](#editorial-cockpit-api-and-nextjs-app)
- [Quickstart](#quickstart)
- [Repository layout](#repository-layout)
- [Verification and reproducibility](#verification-and-reproducibility)

---

## Headline results

| Domain | Verified result (from artifacts) |
|:---|:---|
| Data | 47 workbooks, 672 sheets, 296,200 raw rows → **508,788 clean Silver matches** after quarantining 4 fixtures; 30,869 non-football columns dropped before Silver; 33-column whitelist. |
| Entities | **1,290 canonical clubs** from 1,324 raw strings; 1,131 canonical referee names; 1,008 partial 2026/27 rows and 468 playoff rows flagged. |
| Ratings | Global Elo leader **Bayern Munich (2004.6)**; 38 league home-advantage tracks and 38 time-decayed Dixon-Coles fits (max scoreline-matrix sum error 4.44e-16). |
| Leakage firewall | **5/5 checks pass** on 59 pre-match features and 508,788 rows; 0 temporal violations; 0 future-perturbation leakage; 0 forbidden feature names. |
| Model arena | **62,130 out-of-sample matches**; **ratings_logit** wins calibrated RPS **0.20868**; meta_stack has the lowest log-loss **1.01787** and ECE **0.00664**; 13/15 Diebold-Mariano pairs remain significant after BH FDR. |
| Live 2026/27 twin | 10,000 simulations per league across **32 leagues** (560 teams, 5,420 remaining fixtures; seed `20261228`); title favourites span Oxford (E2, 39.4%) to Ross County (SC2, 100.0%). |
| Home advantage | Home-goal advantage falls **-0.00619 per season** (95% CI [-0.00807, -0.00431], p = 1.00e-10); random-effects meta-analysis **-0.0566 per decade** (95% CI [-0.0745, -0.0388], p = 5.03e-10, I² = 80.3%). |
| COVID-19 | Pooled home-goal advantage **-0.133 goals per match** (95% CI **[-0.173, -0.094]**, p = **4.30e-11**) across 40 leagues; negative in 33/38. |
| Rules | VAR adoption: home foul differential **-0.148** (95% CI [-0.2230, -0.0738], p = 9.60e-05). Five substitutions: total yellow cards **-0.6267** (95% CI [-0.7844, -0.4691], p = 6.53e-15); goals and results near zero. |
| Referees | 72,949 British matches, 558 analysed referees, card-bias ICC **0.00695** (0.70%), empirical-Bayes SD 0.0904, p95-p05 0.2957; home-win slope on EB bias **-0.0807** (p = 5.74e-06). |
| Promotion | 819 promotion events across six pyramids; paired points-per-game drop **-0.702** (SE 0.011, t = -61.81, p = 1.78e-310); **48.7%** relegated within three seasons. |

---

## Architecture

```mermaid
flowchart TD
    A["Raw source workbooks<br/>47 files · 672 sheets"] --> B["Medallion Lakehouse<br/>Bronze → Silver → Gold → Features<br/>508,788 clean matches · DuckDB catalog"]
    B --> C["Global Ratings<br/>ClubElo + Golo · Glicko-2 · Pi · League HFA<br/>Dixon-Coles × 40 leagues"]
    B --> D["Leakage Firewall &amp; 6-Family Model Arena<br/>59 pre-match features · 62,130 OOS matches<br/>Calibration · Conformal sets · Diebold-Mariano"]
    C --> D
    D --> E["10k Monte Carlo Digital Twin<br/>Live 2026/27 · 6 historical cases<br/>At-Stake leverage · 3 counterfactuals"]
    B --> F["5 Causal Studies<br/>Home advantage · COVID-19 · VAR &amp; five subs<br/>Referees · Promotion shock"]
    D --> G["Editorial Cockpit (Streamlit)<br/>7 modules"]
    E --> G
    F --> G
    D --> H["FastAPI Service<br/>typed artifact API · :8000"]
    E --> H
    F --> H
    H --> I["Next.js Web App<br/>:3000 · dark/light editorial UI"]
```

```text
Raw Excel workbooks
   └─▶ Bronze ─▶ Silver (33-column pure-football contract) ─▶ DuckDB catalog
                   ├─▶ Gold ratings (Elo, Golo, Glicko-2, Pi, HFA, Dixon-Coles)
                   └─▶ Feature store (59 causal features) ─▶ Leakage firewall
                                                               └─▶ 6-Family Model Arena
                                                                     ├─▶ Calibration + Conformal + DM tests
                                                                     ├─▶ 10k Monte Carlo Season Twin + At-Stake + Counterfactuals
                                                                     └─▶ Explainability (SHAP, permutation, split gain)
   Research layer: Home advantage · COVID-19 · VAR/five subs · Referees · Promotion
   Delivery layer: Streamlit cockpit (7 modules) · FastAPI · Next.js app · Report + 16 figures
```

---

## Data foundation and pure-football contract

- **Ingest:** 47 source workbooks (31 European root workbooks covering 1995/96-2025/26 + 16 extra global workbooks covering 2012-2026/27), 672 sheets, 8 empty sheets skipped. 308,955 Excel rows read, 12,755 blank trailing rows dropped, yielding 296,200 raw match rows.
- **Column governance:** 30,869 non-football commercial columns were dropped at the Bronze-to-Silver boundary (30,635 European + 234 extra). Silver keeps the exact 33-column football whitelist; derived tables are restricted to Silver columns or approved derived prefixes.
- **Reconciliation:** 19 shot-count rows repaired (`shots >= shots on target`), 1 half-time result recomputed, 4 fixtures quarantined for missing final scores, leaving 296,196 clean matches. Silver SHA-256: `96ce859e0607b7e21ca2a667fd81bf387e7c5dde3096f35c0b6a094396a649f4`.
- **Quarantined fixtures:** `BRA_2016_1892` (BRA 2016, Chapecoense-SC vs Atletico-MG), `F2_2025-26_11146` (F2 2025/26, Bastia vs Red Star), `G1_2014-15_5199` (G1 2014/15, Niki Volos vs OFI), `G1_2018-19_6122` (G1 2018/19, Panathinaikos vs Olympiakos). All are flagged `missing_final_score_and_result`.
- **Entity resolution:** 3,113 team labels and 4,199 referee labels normalised through a country-scoped alias map with explicit do-not-merge safeguards; 1,290 canonical clubs from 1,324 raw team strings. 221,268 matches have no recorded referee and are kept as structured missing values.
- **Scope and flags:** 40 leagues across Europe, Asia, North America and South America; 1,008 Silver partial 2026/27 rows across the 8 Phase-4 core leagues (expanded to 32 live 2026/27 twins with European round-robin feeds and EGY/SAU); 468 playoff rows across 12 leagues.
- **Terminology firewall:** a repository-wide scanner checks code, configs, docs, reports, frontend source and JSON artifacts for non-football terminology (patterns are stored encoded in `src/pitchatlas/ingest/contracts.py`); the expected hit count is zero.

![Data reconciliation](reports/figures/fig01_data_reconciliation.png)

---

## Rating engine

Five complementary rating systems update causally in chronological match order, with no future information leaking backwards:

| System | Mean league-season RPS | Mean league-season log-loss |
|:---|---:|---:|
| Golo Poisson attack/defence | 0.21029 | 1.02259 |
| Global ClubElo | 0.21191 | 1.03635 |
| Pi ratings | 0.21689 | 1.04225 |
| Glicko-2 | 0.21873 | 1.05044 |
| Time-decayed Dixon-Coles | 0.22500 | 1.07741 |

- **Global ratings:** 1,290 clubs and 508,788 enriched matches; final Elo mean 1459.3, median 1446.3, range [946.4, 2004.6].
- **Top 5 clubs by Elo:** Bayern Munich (2004.6, Germany), Sp Lisbon (1965.0, Portugal), Arsenal (1959.3, England), Olympiakos (1944.6, Greece), Benfica (1939.6, Portugal).
- **League home advantage:** 38 league histories; latest home-goal advantage spans 0.214 (SC1) to 0.519 (ROU); latest home-points share spans 0.522 to 0.630.
- **Dixon-Coles:** 38 league fits; rho in [-0.200, 0.037], gamma (home advantage) in [0.102, 0.541], minimum scoreline probability 2.83e-20; 2,128 scoreline matrices stored with maximum |matrix sum - 1| = 4.44e-16.

![Global club ratings](reports/figures/fig02_global_ratings.png)

![Dixon-Coles structure](reports/figures/fig04_dixon_coles.png)

---

## Causal feature store and leakage firewall

The feature store contains **59 pre-match features** across **508,788 matches** in six families (ratings, Golo, form, season-to-date, league priors, context), with zero missing values. Matches sharing a calendar date are batched: every feature row for date D is written before any result from date D updates state.

| Firewall check | Result | Evidence |
|:---|:---|:---|
| Temporal guard | PASS | home/away last-match dates on or after the current date: 0/0 of 508,788 rows |
| Self-row invariance | PASS | target-row max feature change 0.0 (`E0_2025-26_11697`); subsequent rows change by up to 20.39 |
| Future perturbation | PASS | 3,813 future rows perturbed; past max change 0.0, future max change 366.7 |
| Forbidden feature scan | PASS | 59 features scanned, 0 hits |
| Target-shuffle canary | PASS | aligned RPS 0.20983 vs shuffled 0.22912; log-loss 1.02271 vs 1.07892; accuracy 0.48769 vs 0.43419 |

---

## Model arena, calibration and conformal coverage

Walk-forward evaluation uses a 2020/21 burn-in and five out-of-sample season cutoffs (2021/22-2025/26 for European leagues; 2021-2025 for calendar-year leagues): **62,130 out-of-sample matches**, 59 features, six model families.

| Rank | Model family | RPS ↓ | Log-Loss ↓ | Brier ↓ | ECE ↓ | Conformal coverage 90% / 95% |
|:---:|:---|---:|---:|---:|---:|---:|
| 1 | ratings_logit | 0.20868 | 1.01788 | 0.60991 | 0.00933 | 90.16% / 95.03% |
| 2 | meta_stack | 0.20873 | 1.01787 | 0.60993 | 0.00664 | 90.31% / 95.18% |
| 3 | neural | 0.20891 | 1.01897 | 0.61062 | 0.00918 | 90.23% / 95.14% |
| 4 | gbdt | 0.20906 | 1.01941 | 0.61092 | 0.01147 | 90.20% / 95.04% |
| 5 | dixon_coles | 0.21684 | 1.04534 | 0.62784 | 0.01674 | 90.04% / 94.85% |
| 6 | climatology | 0.22812 | 1.07522 | 0.65055 | 0.01467 | 90.14% / 95.30% |

- **Post-hoc calibration:** temperature scaling and Dirichlet scaling are fitted walk-forward on prior out-of-sample cutoffs. Calibration is near-neutral on RPS for `ratings_logit` (raw 0.20861 vs calibrated 0.20868) while `meta_stack` keeps the lowest ECE (0.00664); `dixon_coles` improves from raw RPS 0.21793 to calibrated 0.21684 (Dirichlet 0.21645).
- **Diebold-Mariano:** 15 pairwise comparisons of calibrated RPS using Newey-West HAC (lag 10), block bootstrap and Benjamini-Hochberg FDR; **13 pairs remain significant at q < 0.05**.
- **Conformal coverage:** split-conformal sets use a seeded 50/50 split per out-of-sample season, pooled into 31,061 calibration and 31,069 test matches. Coverage values in the arena table are the mean empirical coverage of the LAC and APS sets at each target; per-method pooled results are below.

| Method | Target | Mean empirical coverage | Mean set size | N test |
|:---|---:|---:|---:|---:|
| APS | 90% | 0.9023 | 2.517 | 31,069 |
| APS | 95% | 0.9513 | 2.718 | 31,069 |
| LAC | 90% | 0.9013 | 2.485 | 31,069 |
| LAC | 95% | 0.9506 | 2.702 | 31,069 |

![Arena leaderboard](reports/figures/fig05_arena_leaderboard.png)

![Calibration reliability](reports/figures/fig06_calibration_reliability.png)

![Conformal coverage](reports/figures/fig07_conformal_coverage.png)

---

## Explainability

SHAP explanations cover 1,500 matches from the held-out 2024 cohort using the final GBDT booster. Mean |SHAP| across all 59 features is **0.0095**; the dominant signals are rating differences and the goal-expectation difference:

| Feature | Mean |SHAP| |
|:---|---:|
| elo_diff_prior | 0.0963 |
| elo_diff_hfa | 0.0698 |
| golo_lambda_diff | 0.0271 |
| season_gd_diff | 0.0187 |
| home_winrate | 0.0162 |
| away_winrate | 0.0160 |
| matches_played_diff | 0.0158 |
| golo_lambda_away | 0.0147 |
| away_matches_played | 0.0131 |
| league_home_win_prior | 0.0119 |

Full per-feature tables are stored in `artifacts/models/shap_global.parquet`, `feature_importance.parquet` and `permutation_importance.parquet`.

---

## Live season twin, At-Stake and counterfactuals

The live 2026/27 twin runs **10,000 vectorised Monte Carlo season simulations per league** (seed `20261228`) across **32 active leagues** (560 teams, 5,420 remaining fixtures as of `2026-12-28`). European 2026/27 twins (`E0..T1`, `SC0..SC3`, `B1`, `G1`) use exact unplayed round-robin pairs with L2-regularized time-decayed Dixon-Coles MLE fits; the eight Phase-4 core leagues (`AUT..SWZ`, 124 teams, 1,120 fixtures) preserve their validated prior-season template simulations; `EGY` and `SAU` use goal-neutral Empirical-Bayes Poisson rates from live standings.

| League | As of | Played | Remaining | Teams | Title favourite | P(title) | Second favourite | P(second) |
|:---|:---|---:|---:|---:|:---|---:|:---|---:|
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

- **At-Stake leverage:** for each club and remaining fixture, the same sampled scorelines are re-ranked with the fixture forced to a representative home win, draw or away win (common random numbers). Leverage is `|P(objective | win) - P(objective | loss)|`; **43,360** club-fixture-objective rows are stored across all 32 leagues. The top leverage is 0.4475 (G1, AEK vs Olympiakos, top_k).
- **Historical back-validation:** six as-of cases (four `historical_at_stake`, two `backtest_season`), 24 case-objective rows. Mean Brier skill versus the uniform base-rate forecast is **0.883** for historical as-of cases and **0.795** for backtest seasons; Brier skill is positive for every objective.
- **Counterfactual scenarios:** 1,116 league-team-objective rows across three scenarios applied to the eight Phase-4 core live leagues (`AUT..SWZ`, 124 teams) with common random numbers. Conservation holds (mean delta per objective is floating-point zero). The largest shift is the RUS promotion shock, where replacing Rodina Moscow with a synthetic promoted-calibre squad cuts that squad's relegation probability from 0.9958 to 0.4313 (delta -0.5645). `xg_boost_0_2` raises the title favourite's probability in every league (+0.112 in AUT and SWZ).

| Scenario | Objective | Rows | Mean |delta| | Max |delta| |
|:---|:---|---:|---:|---:|
| neutral_venue | title | 124 | 0.00321 | 0.0622 |
| neutral_venue | top_k | 124 | 0.00495 | 0.0584 |
| neutral_venue | relegation | 124 | 0.00365 | 0.0344 |
| promotion_shock | title | 124 | 0.00069 | 0.0139 |
| promotion_shock | top_k | 124 | 0.00294 | 0.0332 |
| promotion_shock | relegation | 124 | 0.01280 | 0.5645 |
| xg_boost_0_2 | title | 124 | 0.00952 | 0.1129 |
| xg_boost_0_2 | top_k | 124 | 0.00268 | 0.0255 |
| xg_boost_0_2 | relegation | 124 | 0.00149 | 0.0102 |

*Caveat:* all scenarios are model-conditional simulations on the constructed remaining-fixture template; they are illustrative structural what-ifs, not causal field experiments.

![Live At-Stake](reports/figures/fig08_live_at_stake.png)

![Back-validation and counterfactuals](reports/figures/fig09_backvalidation_counterfactuals.png)

---

## Five causal sports-science studies

### 1. Home advantage over 31 years

Sample: 294,720 regular matches, 32 season cohorts (1995/96-2026; partial 2026/27 rows excluded), 40 leagues.

- Season-level OLS trend in home-goal advantage: **-0.00619 per season** (SE 0.00096, 95% CI **[-0.00807, -0.00431]**, p = **1.00e-10**).
- Match-level league-fixed-effects trend: **-0.00690 per season** (95% CI **[-0.00798, -0.00582]**, p = **9.36e-36**); post-COVID level shift -0.00597 (95% CI [-0.02631, +0.01438], p = 0.5654).
- Random-effects meta-analysis of 38 league decade slopes: **-0.0566 goals per match per decade** (95% CI **[-0.0745, -0.0388]**, z = -6.22, p = **5.03e-10**, Q = 187.83 on 37 df, I² = 80.3%).
- Heterogeneity: 30/38 leagues have negative slopes; 18 remain significant at BH FDR 5%. First-10-cohort mean home-goal advantage 0.445 versus 0.302 for the last 10. Peak 1996/97 (0.497), trough 2020 (0.201).
- *Caveats:* observational league data; trend regressions condition on league fixed effects only and cannot separate rule, schedule, travel, crowd or tactical mechanisms.

### 2. COVID-19 and home advantage: 38-league meta-analysis

Design: exposed window 2020-06-01 to 2021-05-31 (13,389 matches) versus the two immediately preceding completed seasons (23,070 matches), per-league difference-in-differences with DerSimonian-Laird random effects.

| Outcome | k | Pooled effect | 95% CI | p | I² |
|:---|---:|---:|:---|---:|---:|
| Home-goal advantage (goals/match) | 38 | -0.1335 | [-0.1732, -0.0938] | 4.30e-11 | 14.3% |
| Home win share | 38 | -0.0345 | [-0.0461, -0.0229] | 5.40e-09 | 15.7% |
| Home points share | 38 | -0.0331 | [-0.0434, -0.0229] | 2.79e-10 | 20.4% |

- Direction: the home-goal-advantage effect is negative in **33/38 leagues**; unweighted mean -0.1401 and median -0.1395 goals per match.
- Sensitivity excluding three leagues that ended early (F1, F2, N1): k = 35, pooled goals **-0.1325** (95% CI **[-0.1702, -0.0948]**, p = **5.55e-12**, I² = 0.0%).
- Tier subgroups: top-tier leagues k = 27 pooled **-0.1596** (95% CI [-0.2053, -0.1139], p = 7.86e-12); lower-tier leagues k = 11 pooled **-0.0815** (95% CI [-0.1532, -0.0098], p = 0.0260).
- Largest declines: N1 (-0.393), F1 (-0.385), IRL (-0.336), CHN (-0.314), G1 (-0.307). Largest increases: SWZ (+0.181), F2 (+0.166), SC1 (+0.121).
- *Caveats:* exposed matches span behind-closed-doors and partially attended fixtures; no individual attendance data exist in the source. Effects are observational.

![Home advantage](reports/figures/fig03_home_advantage.png)

### 3. VAR adoption and five-substitutions reform (difference-in-differences)

**VAR adoption** covers 48,608 matches (2012-2025): treated leagues D1/I1 (2017/18), SP1/F1 (2018/19), E0 (2019/20), with controls B1, N1, P1, T1, G1, SC0; league and season fixed effects, league-clustered SEs.

| Outcome | Coef | 95% CI | p | N |
|:---|---:|:---|---:|---:|
| Home foul differential | **-0.1484** | [-0.2230, -0.0738] | **9.60e-05** | 40,619 |
| Total fouls | -1.1186 | [-4.1401, +1.9029] | 0.4681 | 40,619 |
| Total goals | -0.0007 | [-0.1329, +0.1316] | 0.9919 | 48,608 |
| Home goal difference | -0.0534 | [-0.1290, +0.0222] | 0.1664 | 48,608 |
| Home win share | -0.0116 | [-0.0332, +0.0101] | 0.2950 | 48,608 |
| Home card differential | -0.0470 | [-0.1739, +0.0799] | 0.4680 | 41,576 |
| Total yellow cards | -0.0533 | [-0.4760, +0.3695] | 0.8050 | 41,576 |

**Five substitutions** compares 21 rich leagues with non-rich comparators across 132,934 matches (2015-2025) around the universal 2020/21 change.

| Outcome | Coef | p | N | Estimable |
|:---|---:|---:|---:|:---|
| Total goals | -0.0120 | 0.7828 | 132,934 | yes |
| Home goal difference | -0.0183 | 0.4527 | 132,934 | yes |
| Home win share | -0.0022 | 0.7879 | 132,934 | yes |
| Total yellow cards | **-0.6267** (95% CI [-0.7844, -0.4691]) | **6.53e-15** | 77,285 | yes |
| Home card differential | -0.0006 | 0.9695 | 77,285 | yes |
| Total fouls | not estimable | n/a | 70,090 | no |
| Home foul differential | not estimable | n/a | 70,090 | no |

- VAR adoption is associated with a lower home foul differential with no significant shift in total goals or home win share.
- Five-substitution DiD estimates for goals and results are small and imprecise; the cards contrast is fragile (only EC as a non-rich comparator) and fouls are not estimable because no non-rich league records fouls in both periods.
- *Caveats:* VAR adoption is staggered and non-random; the 2020/21 substitutions change coincided with COVID-19 fixture congestion, so the rich-versus-other contrast is associational.

### 4. British referee lab

Sample: 72,949 matches in 9 British leagues (E0, E1, E2, E3, EC, SC0, SC1, SC2, SC3); 980 distinct referees, 558 with at least 20 matches. Empirical-Bayes shrinkage is applied to home-minus-away card differentials.

| Quantity | Estimate |
|:---|---:|
| Grand mean card differential | -0.3779 |
| Grand mean home win rate | 0.4363 |
| Grand mean home goal difference | +0.2957 |
| Between-referee variance (sigma²_b) | 0.02266 |
| Within-referee variance (sigma²_w) | 3.2369 |
| Intra-class correlation (ICC) | 0.00695 (0.70%) |
| Empirical-Bayes SD of card bias | 0.0904 |
| Empirical-Bayes p95 - p05 | 0.2957 |
| WLS slope of home win rate on EB card bias | **-0.0807** (SE 0.0178, p = 5.74e-06) |
| England vs Scotland mean EB bias | -0.3866 vs -0.3667 (Welch t = -2.02, p = 0.0450) |

- Referee-card bias is real but small: referees explain 0.70% of card-differential variance. The 5th-to-95th percentile gap in shrunk card bias is 0.296 cards.
- *Caveats:* referee identifiers exist only for British leagues plus a few other top flights; card differentials partly reflect team styles and match context, and shrinkage does not remove confounding by which clubs a referee handles.

### 5. Promotion shock across six national pyramids

Sample: **819 promotion events** across England (339), Scotland (141), Italy (93), Spain (88), France (82) and Germany (76), with a four-season bounce window.

- **Paired promotion-to-first-season change:** mean points per game falls from 1.865 to 1.163, a drop of **-0.702** (SE 0.011, t = -61.81, p = 1.78e-310). Relative to league average the drop is -0.711 (t = -62.34, p = 5.92e-313).
- **Event regression (relative to league average, reference = promotion season):** first promoted season coefficient **-0.7108** (95% CI **[-0.7357, -0.6860]**, p < 1e-300); seasons +1, +2 and +3 remain -0.574, -0.575 and -0.574 relative to the promotion season.
- **Survival:** 68.1% of promoted clubs remain in the promoted league in year 1 (n = 788); 31.9% leave and 86.5% of leavers drop down a tier. Within three seasons **48.7%** are relegated (n = 789) and 19.6% are promoted again.
- *Caveats:* event-time comparisons against a different tier partly reflect tier difficulty; later event times condition on staying in the division (survivorship), and promoted clubs are not randomly assigned.

![Research synthesis](reports/figures/fig10_research_synthesis.png)

---

## Figures

All 16 figures are rendered at ultra-HD 360 DPI (~6,500 px wide) into `reports/figures/` and are embedded across this README and `reports/PITCHATLAS_RESEARCH_REPORT.md`.

| File | Title | DPI | Bytes |
|:---|:---|---:|---:|
| fig01_data_reconciliation.png | Unified data reconciliation: 40 leagues, 508,788 club + 50,093 international matches | 360 | 945,880 |
| fig02_global_ratings.png | Global club strength: unified 40-league Elo, Glicko-2 cross-check & league depth | 360 | 1,234,526 |
| fig03_home_advantage.png | Home advantage: 31-year structural decline and all 40 unified leagues ranked | 360 | 1,096,731 |
| fig04_dixon_coles.png | Dixon-Coles club attack/defence structure and league low-score correlation | 360 | 954,092 |
| fig05_arena_leaderboard.png | Model arena: 6-model walk-forward leaderboard, trajectories & scorecard | 360 | 1,169,751 |
| fig06_calibration_reliability.png | Calibration reliability curves and post-hoc ECE reduction | 360 | 884,425 |
| fig07_conformal_coverage.png | Conformal prediction coverage guarantees and set-size efficiency | 360 | 777,136 |
| fig08_live_at_stake.png | Live 2026/27 title probabilities (all 10 leagues incl. EGY & SAU) and At-Stake leverage | 360 | 979,300 |
| fig09_backvalidation_counterfactuals.png | Historical back-validation Brier skill and counterfactual stress tests | 360 | 658,496 |
| fig10_research_synthesis.png | Causal sports-science synthesis: COVID-19, referees, promotion & rule reforms | 360 | 905,720 |
| fig11_global_atlas_overview.png | Global Executive Atlas: 154-year footprint, goal-scoring history & platform scale | 360 | 1,152,496 |
| fig12_mena_egypt_saudi_spotlight.png | MENA Football Spotlight: Egyptian Premier League & Saudi Pro League deep-dive | 360 | 870,101 |
| fig13_live_2026_27_ten_league_twins.png | 2026/27 Ten-League Live Digital Twin progress and title-race competitiveness map | 360 | 789,813 |
| fig14_international_world_cup_atlas.png | International football & FIFA World Cup Atlas (1872-2026, 119 rated nations) | 360 | 1,008,450 |
| fig15_ucl_continental_dynasties.png | UEFA Champions League (1955-2026) and CAF/AFC/CONMEBOL continental dynasties | 360 | 881,105 |
| fig16_day1_archive_honours_era.png | Day-1 historical archive (1891-2026), individual honours & 2026/27 Golden Boot races | 360 | 1,128,883 |

The full written analysis is in [`reports/PITCHATLAS_RESEARCH_REPORT.md`](reports/PITCHATLAS_RESEARCH_REPORT.md).

---

## Editorial cockpit, API and Next.js app

### Streamlit cockpit (`app/dashboard.py`)

Seven analytical modules with a dark Pitch-Obsidian design system (`app/assets/styles.css`, `app/assets/components.py`): cached artifact loading, Parquet column projection and predicate filters, Plotly charts, editorial discovery cards and a sidebar module rail.

1. **Global Command Center** – project pulse, headline KPIs, five discovery cards, pipeline strip and live title ticker.
2. **Club Deep-Dive & 31-Year Trajectory** – club search, power profile, Elo/Glicko-2/Pi trajectories, league HFA history.
3. **Match Digital Twin / What-If** – calibrated 1X2 gauges, xG bars, Dixon-Coles scoreline heatmap and editable goal/lambda what-ifs.
4. **Live At-Stake & Season Simulator** – live 2026/27 title and relegation probabilities, At-Stake leverage cards, remaining fixtures.
5. **Model Arena & Explainability** – six-family leaderboard, calibration variants, conformal badges, SHAP and permutation importance.
6. **5-Study Causal Sports Science** – home advantage, COVID-19, VAR and five substitutions, referee lab and promotion shock.
7. **Data Forensics & Audit Vault** – reconciliation, schema contract, quarantine table, leakage firewall evidence and manifest checks.

### FastAPI (`app/api.py`)

Typed read-only artifact service with cached reads, strict Pydantic response models, explicit CORS origins for the local Streamlit and Next.js origins, custom OpenAPI tags and 404 handling.

| Group | Endpoints |
|:---|:---|
| System | `GET /health`, `GET /manifest`, `GET /leagues` |
| Ratings | `GET /ratings/summary`, `GET /ratings/top`, `GET /ratings/hfa` |
| Features | `GET /features/leakage` |
| Arena | `GET /arena/leaderboard`, `GET /arena/summary`, `GET /arena/dm`, `GET /arena/conformal`, `GET /arena/goal-metrics` |
| Explainability | `GET /explain/shap` |
| Simulation | `GET /simulation/live`, `GET /simulation/live/table/{league_code}`, `GET /simulation/live/at-stake`, `GET /simulation/historical`, `GET /simulation/backvalidation`, `GET /simulation/counterfactuals`, `GET /simulation/counterfactuals/effects` |
| Research | `GET /research/home-advantage`, `GET /research/covid`, `GET /research/rules`, `GET /research/referee`, `GET /research/promotion`, `GET /research/summary` |
| Report | `GET /report`, `GET /report/figures`, `GET /report/figures/{filename}` |

### Next.js web app (`frontend/`)

Next.js 16 App Router application with a unified dark/light token theme, a blocking inline theme bootstrap (no flash), ECharts and Leaflet visualizations, a keyless OpenStreetMap/Esri basemap, and live API integration. Routes include `/`, `/arena`, `/observatory`, `/ratings`, `/ratings/leagues`, `/report`, `/research` (with `covid`, `home-advantage`, `promotion`, `referee`, `rules`), and `/simulation/{live,live/[league],historical,counterfactuals}`.

---

## Quickstart

### 1. Install (Python 3.11+)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

```bash
# macOS / Linux
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Verify the shipped artifacts

```powershell
pitchatlas verify      # artifacts, figures, report, leakage firewall, terminology scan
pitchatlas status      # phase signatures and handoff checks
```

### 3. Rebuild the pipeline (optional; requires source workbooks)

```powershell
pitchatlas all --force  # ingest → ratings → features → arena → explain → simulate → research → figures → report → handoff
```

Individual phases: `pitchatlas ingest --force`, `pitchatlas ratings --force`, `pitchatlas features --force`, `pitchatlas arena --force`, `pitchatlas explain --force`, `pitchatlas simulate --force`, `pitchatlas counterfactual --force`, `pitchatlas research --force`, `pitchatlas figures`, `pitchatlas report`, `pitchatlas handoff`.

### 4. Run the FastAPI service

```powershell
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
# OpenAPI docs: http://127.0.0.1:8000/docs   Health: http://127.0.0.1:8000/health
```

### 5. Run the Streamlit cockpit

```powershell
streamlit run app/dashboard.py --server.port 8501
```

### 6. Run the Next.js web app

```powershell
cd frontend
npm install
npm run dev      # http://localhost:3000 (expects the API at http://127.0.0.1:8000)
npm run build    # production build
npm run start    # serve the production build
```

### 7. One-click Windows launcher

```powershell
.\start_pitchatlas.ps1            # FastAPI :8000 + Next.js :3000 (Turbopack default)
.\start_pitchatlas.ps1 -Webpack   # force `next dev --webpack`
```

The launcher checks ports 8000 and 3000, starts `python -m uvicorn app.api:app --host 127.0.0.1 --port 8000`, polls `http://127.0.0.1:8000/health` until ready, then starts Next.js in `frontend/` on port 3000.

### 8. Docker Compose

```powershell
docker compose up --build
# API: http://127.0.0.1:8000/health   Cockpit: http://127.0.0.1:8501
```

Services: `api` (port 8000, healthcheck on `/health`) and `dashboard` (port 8501, healthcheck on `/_stcore/health`).

### 9. Tests and lint

```powershell
pytest -v
ruff check .
```

Frontend checks:

```powershell
cd frontend
npx tsc --noEmit
npm run build
```

---

## Repository layout

```text
PitchAtlas/
├── app/
│   ├── api.py                  # FastAPI typed artifact service
│   ├── dashboard.py            # Streamlit 7-module editorial cockpit
│   └── assets/                 # Cockpit components and Pitch-Obsidian CSS
├── artifacts/                  # Precomputed JSON summaries, Parquet tables, DuckDB catalog
│   ├── audit/ bronze/ features/ gold/ models/ research/ silver/ simulation/
│   ├── run_manifest.json
│   └── handoff_manifest.json
├── configs/
│   ├── pipeline.yaml           # 38-league registry, paths, model and simulation settings
│   └── team_canonical_map.yaml # Verified entity merges and do-not-merge pairs
├── frontend/                   # Next.js 16 web app (dark/light editorial UI)
├── reports/
│   ├── PITCHATLAS_RESEARCH_REPORT.md
│   ├── figures_manifest.json
│   └── figures/                # fig01 ... fig16 at 360 DPI
├── src/pitchatlas/
│   ├── ingest/                 # Bronze → Silver, contracts, entity resolution, lakehouse
│   ├── ratings/                # Elo/Golo, Glicko-2, Pi, Dixon-Coles
│   ├── features/               # Causal feature store + leakage firewall
│   ├── models/                 # Arena, calibration, conformal, DM tests, explainability
│   ├── simulation/             # Season twin, At-Stake, counterfactuals
│   ├── research/               # Five causal studies
│   └── reporting/              # Figures, report, handoff manifest
├── tests/                      # Contract, leakage, ratings, simulation, research, API, UI, packaging tests
├── Dockerfile
├── docker-compose.yml
├── start_pitchatlas.ps1
├── pyproject.toml
└── README.md
```

---

## Verification and reproducibility

- **Pure-football terminology:** repository scan over source, configs, docs, report, frontend source and JSON artifacts returns **0 hits**.
- **Contracts:** Silver is pinned to the exact 33-column whitelist with a strict Pandera schema; every Parquet schema is checked for forbidden column names; derived tables must use Silver columns or approved prefixes.
- **Leakage firewall:** temporal guard, self-row invariance, future perturbation, forbidden-feature scan and target-shuffle canary all pass (`artifacts/features/leakage_guard_report.json`).
- **Numerical invariants:** Dixon-Coles scoreline matrices sum to 1 within floating point, Elo updates are zero-sum per match, season-simulation objective probabilities sum to 1 per league, conditional At-Stake probabilities are bounded in [0, 1], and live/counterfactual baselines share common random numbers.
- **Manifests:** `artifacts/run_manifest.json` stores data, config and code fingerprints plus phase signatures; `artifacts/handoff_manifest.json` inventories 140 artifacts (106 Parquet, 29 JSON), 16 figures and the report, with all handoff checks passing.
- **Determinism:** global pipeline seed `20261225` across historical simulations, conformal splits and bootstrap procedures (expanded 32-league live twin seed `20261228`); every phase writes SHA-256 checksums for its primary outputs.
- **Runtime environment verified:** Python 3.13.14 on Windows 11.

### Test suite coverage

| Test module | Scope |
|:---|:---|
| `tests/test_ingest_reconciliation_entities.py` | Reconciliation counts, quarantines, HTR/shot repairs, entity merges and do-not-merge pairs |
| `tests/test_terminology_and_contracts.py` | Encoded terminology scan, Silver whitelist, Pandera schema, Parquet column contracts |
| `tests/test_ratings_metrics_calibration.py` | Dixon-Coles matrices, Elo conservation, metric invariants (uniform RPS 2/9, log-loss ln 3, Brier 2/3), calibration and conformal checks |
| `tests/test_features_leakage.py` | Feature store shape, chronology, leakage firewall replays and monotonic splits |
| `tests/test_simulation_counterfactuals.py` | Live twin 10,000-sim invariants, At-Stake bounds, historical back-validation, counterfactual conservation |
| `tests/test_research_causal.py` | Five causal studies: stored estimates, meta-analysis math, DiD, empirical Bayes, promotion event study |
| `tests/test_api.py` | FastAPI TestClient responses, schema contracts, 404s, CORS, pure-football payloads |
| `tests/test_dashboard_assets.py` | Headless Streamlit render of all 7 modules, component HTML escaping, CSS tokens, caching |
| `tests/test_report_readme_packaging.py` | Report/README artifact claims, figure links, Docker/CI/launcher packaging |

---

MIT licensed. Built for football research and editorial storytelling.

---

## PitchAtlas Unified Global Edition (1888–2026 Live Update)

> **Last Synchronized:** `2026-12-28` | **Auto-Refresh:** `scripts/daily_refresh_2026_27.py` & `POST /expansion/refresh`

| Dimension | Unified Coverage | Primary Sources |
| :--- | :--- | :--- |
| **Domestic Club Leagues** | **40 leagues** · **508,788 matches** · **2,367 clubs** (`1888–2026`, 138 years) | `football-data.co.uk`, `engsoccerdata`, `RSSSF`, `LiveScore`, `365Scores`, `ESPN` |
| **MENA Full Historical + Live** | **Egyptian Premier League** (`1948–2026`, 20 live clubs) & **Saudi Pro League** (`1976–2026`, 18 live clubs) | `RSSSF`, `ESPN`, `365Scores`, `LiveScore` |
| **2026/27 Live Digital Twins** | **32 active leagues** (560 clubs, 5,420 remaining fixtures, 10,000 Monte Carlo iterations/league) | FastAPI `/simulation/live/*` + Daily Sync |
| **UEFA Champions League** | **71 historical finals (`1955–2026`)** + Live 2026/27 League Phase (36 clubs) | `UEFA`, `Wikipedia`, `FotMob`, `ESPN` |
| **FIFA World Cup & Nations** | **23 World Cup editions (`1930–2026`)** + **50,093 international matches (`1872–2026`, 245 nations)** | `FIFA`, `Wikipedia`, International Elo Archive |
| **Continental Club Honours** | **CAF Champions League**, **AFC Champions League Elite**, **CONMEBOL Copa Libertadores** | `Wikipedia`, `CAF`, `AFC`, `CONMEBOL` |
| **Verified Local Club Crests** | **850+ local PNG badges** (100% Top-50, 20/20 La Liga, 20/20 Egypt, 18/18 Saudi) | `FotMob`, `ESPN`, `365Scores`, `TheSportsDB` |

- **Analytics Lab (`/lab`):** Four interactive quantitative engines — **Pythagorean xPts Justice & Luck Audit** (40 leagues), **Remaining Schedule Strength (Elo SOS)**, **10,000-Run UCL & FIFA World Cup Knockout Bracket Simulator**, and **Player Scouting Cosine-Similarity Radar**.

### Executive Visual Atlas (Unified Edition — 360 DPI)

#### 1. Global Executive Atlas: 154-year footprint, goal-scoring history & platform scale
![Global Executive Atlas: 154-year footprint, goal-scoring history & platform scale](reports/figures/fig11_global_atlas_overview.png)

#### 2. MENA Football Spotlight: Egyptian Premier League & Saudi Pro League deep-dive
![MENA Football Spotlight: Egyptian Premier League & Saudi Pro League deep-dive](reports/figures/fig12_mena_egypt_saudi_spotlight.png)

#### 3. 2026/27 Ten-League Live Digital Twin progress and title-race competitiveness map
![2026/27 Ten-League Live Digital Twin progress and title-race competitiveness map](reports/figures/fig13_live_2026_27_ten_league_twins.png)

#### 4. International football & FIFA World Cup Atlas (1872-2026, 119 rated nations)
![International football & FIFA World Cup Atlas (1872-2026, 119 rated nations)](reports/figures/fig14_international_world_cup_atlas.png)

#### 5. UEFA Champions League (1955-2026) and CAF/AFC/CONMEBOL continental dynasties
![UEFA Champions League (1955-2026) and CAF/AFC/CONMEBOL continental dynasties](reports/figures/fig15_ucl_continental_dynasties.png)

#### 6. Day-1 historical archive (1891-2026), individual honours & 2026/27 Golden Boot races
![Day-1 historical archive (1891-2026), individual honours & 2026/27 Golden Boot races](reports/figures/fig16_day1_archive_honours_era.png)
