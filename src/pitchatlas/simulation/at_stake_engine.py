"""At-stake engine: dynamic leverage of remaining fixtures on season objectives.

For each league-season state (live partial 2026/27 or historical as-of matchday) the season
twin is run with 10,000 simulations; for every remaining fixture the twin is re-ranked under
each forced outcome (home win 2-1, draw 1-1, away win 1-2) with all other scorelines held
fixed (common random numbers).  The At-Stake leverage of a fixture for a club and objective is

    leverage = |P(objective | club wins) - P(objective | club loses)|.
"""

from __future__ import annotations

import time
from collections import Counter

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig
from pitchatlas.ingest.lakehouse import Lakehouse
from pitchatlas.logging import get_logger
from pitchatlas.ratings.dixon_coles import DixonColesModel, fit_dixon_coles
from pitchatlas.simulation.season_twin import FixtureSet, TwinCore, at_stake_rows, build_core
from pitchatlas.utils import save_json, utc_now, write_parquet

log = get_logger("pitchatlas.simulation.at_stake")

LIVE_LEAGUES = ["AUT", "DNK", "JPN", "MEX", "POL", "ROU", "RUS", "SWZ"]
LIVE_SEASON = "2026/27"


def _chrono(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"])
    d["_ko"] = d["kickoff_time"].fillna("99:99").astype(str) if "kickoff_time" in d.columns else "99:99"
    return d.sort_values(["date", "_ko", "match_id"], kind="mergesort").reset_index(drop=True)


def league_table(matches: pd.DataFrame, teams: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (played, points, gf, ga) per team for the given team order."""
    index = {t: i for i, t in enumerate(teams)}
    T = len(teams)
    pts = np.zeros(T)
    gf = np.zeros(T)
    ga = np.zeros(T)
    played = np.zeros(T, dtype=int)
    for r in matches.itertuples(index=False):
        h = index[r.home_team]
        a = index[r.away_team]
        x, y = float(r.fthg), float(r.ftag)
        played[h] += 1
        played[a] += 1
        gf[h] += x
        gf[a] += y
        ga[h] += y
        ga[a] += x
        if x > y:
            pts[h] += 3
        elif x < y:
            pts[a] += 3
        else:
            pts[h] += 1
            pts[a] += 1
    return played, pts, gf, ga


def fixtures_from_frame(remaining: pd.DataFrame, teams: list[str], model: DixonColesModel,
                        lam_floor: float = 0.15, lam_cap: float = 4.0, id_prefix: str = "") -> FixtureSet:
    index = {t: i for i, t in enumerate(teams)}
    home_idx = remaining["home_team"].map(index).to_numpy(dtype=int)
    away_idx = remaining["away_team"].map(index).to_numpy(dtype=int)
    lam_h = np.empty(len(remaining))
    lam_a = np.empty(len(remaining))
    for i, r in enumerate(remaining.itertuples(index=False)):
        lh, la = model.expected_goals(r.home_team, r.away_team)
        lam_h[i] = lh
        lam_a[i] = la
    lam_h = np.clip(lam_h, lam_floor, lam_cap)
    lam_a = np.clip(lam_a, lam_floor, lam_cap)
    if "match_id" in remaining.columns:
        mids = [str(x) for x in remaining["match_id"].tolist()]
    else:
        mids = [f"{id_prefix}_{i:04d}" for i in range(len(remaining))]
    return FixtureSet(home_idx=home_idx, away_idx=away_idx, lam_home=lam_h, lam_away=lam_a,
                      teams=list(teams), match_ids=mids)


def fixtures_frame(fx: FixtureSet) -> pd.DataFrame:
    return pd.DataFrame({
        "match_id": fx.match_ids,
        "home_team": [fx.teams[i] for i in fx.home_idx],
        "away_team": [fx.teams[i] for i in fx.away_idx],
        "lambda_home": fx.lam_home,
        "lambda_away": fx.lam_away,
    })


def construct_live_remaining(league_df: pd.DataFrame, season_label: str) -> tuple[pd.DataFrame, dict]:
    """Build unplayed fixtures for a live partial season.

    Template: directed (home, away) pair counts from the most recent complete season; pairs
    unseen in that template (newly promoted clubs) receive a floor of one home fixture per
    ordered pair (double round-robin floor).  Remaining = max(template - played, 0).
    If the template leaves any club with zero remaining fixtures while the season is clearly
    incomplete, fall back to a pure double-round-robin minus played.
    """
    cur = league_df[league_df["season_label"] == season_label]
    prior_labels = [s for s in league_df["season_label"].unique() if s != season_label]
    # choose the most recent completed season by maximum date
    last_label = max(prior_labels, key=lambda s: league_df.loc[league_df["season_label"] == s, "date"].max())
    prev = league_df[league_df["season_label"] == last_label]
    teams = sorted(set(cur["home_team"]) | set(cur["away_team"]))
    pc = Counter(zip(prev["home_team"], prev["away_team"]))
    played = Counter(zip(cur["home_team"], cur["away_team"]))
    use_fallback = False

    def build(template_floor: int) -> tuple[list[tuple[str, str]], dict[str, int]]:
        pairs: list[tuple[str, str]] = []
        per_team: dict[str, int] = {t: 0 for t in teams}
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                target = pc.get((h, a), 0)
                if template_floor is not None:
                    target = max(target, template_floor)
                r = max(target - played.get((h, a), 0), 0)
                for _ in range(r):
                    pairs.append((h, a))
                    per_team[h] += 1
                    per_team[a] += 1
        return pairs, per_team

    pairs, per_team = build(template_floor=1)
    if min(per_team.values()) == 0 and len(cur) < 0.85 * (len(cur) + len(pairs)):
        use_fallback = True
        pairs, per_team = build(template_floor=1)
        # pure double round-robin floor = 1 per ordered pair (identical floor, but without
        # prior pair inflation)
        pairs = []
        per_team = {t: 0 for t in teams}
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                r = max(1 - played.get((h, a), 0), 0)
                for _ in range(r):
                    pairs.append((h, a))
                    per_team[h] += 1
                    per_team[a] += 1
    df = pd.DataFrame(pairs, columns=["home_team", "away_team"])
    df["match_id"] = [f"LIVE_{season_label.replace('/', '-')}_{i:04d}" for i in range(len(df))]
    info = {
        "template_season": str(last_label), "played_matches": int(len(cur)), "remaining_fixtures": int(len(df)),
        "teams": len(teams), "remaining_min_per_team": int(min(per_team.values())) if per_team else 0,
        "remaining_max_per_team": int(max(per_team.values())) if per_team else 0,
        "fallback_double_round_robin": bool(use_fallback),
    }
    return df, info


def _fit_model(history: pd.DataFrame, ref_date: pd.Timestamp, xi: float) -> DixonColesModel:
    return fit_dixon_coles(history, xi_per_day=xi, ref_date=ref_date, maxiter=600)


# ---------------------------------------------------------------------------
# Live 2026/27 showcase
# ---------------------------------------------------------------------------
def run_live_at_stake(silver: pd.DataFrame, cfg: PipelineConfig, lh: Lakehouse, n_sims: int | None = None,
                      seed: int | None = None) -> dict:
    sim_cfg = cfg.simulation
    n_sims = int(n_sims if n_sims is not None else sim_cfg.get("n_sims", 10000))
    seed = int(seed if seed is not None else sim_cfg.get("seed", 20261225))
    top_k = int(sim_cfg.get("top_k", 4))
    top_k_alt = int(sim_cfg.get("top_k_alt", 5))
    xi = float(cfg.arena.get("dixon_coles", {}).get("xi_per_day", 0.0045))

    obj_frames, pos_frames, at_frames, fx_frames, dc_frames, info_by_league, summary_rows = [], [], [], [], [], {}, []
    for li, code in enumerate(LIVE_LEAGUES):
        t0 = time.time()
        g = _chrono(silver[silver["league_code"] == code])
        cur = g[g["season_label"] == LIVE_SEASON].reset_index(drop=True)
        if len(cur) == 0:
            log.warning("at_stake.no_live_rows", league=code)
            continue
        remaining, info = construct_live_remaining(g, LIVE_SEASON)
        teams = sorted(set(cur["home_team"]) | set(cur["away_team"]))
        played, pts, gf, ga = league_table(cur, teams)
        ref = cur["date"].max() + pd.Timedelta(days=1)
        hist = g[(g["season_start_year"] >= int(cur["season_start_year"].iloc[0]) - 2)].reset_index(drop=True)
        model = _fit_model(hist, ref, xi)
        dc_export = model.to_export_frame()
        dc_export.insert(0, "league_code", code)
        dc_export["fit_seasons_min"] = int(hist["season_start_year"].min())
        dc_export["fit_seasons_max"] = int(hist["season_start_year"].max())
        dc_frames.append(dc_export)
        fx = fixtures_from_frame(remaining, teams, model, id_prefix=f"{code}_{LIVE_SEASON}")
        core: TwinCore = build_core(teams, pts, gf, ga, fx, n_sims, seed + li * 101, top_k=top_k, top_k_alt=top_k_alt)
        pos = core.positions()
        obj, pos_dist = core.summarize_positions(pos)
        as_of = str(cur["date"].max().date())
        obj_df = pd.DataFrame({
            "league_code": code, "season_label": LIVE_SEASON, "as_of_date": as_of,
            "team": teams, "played": played, "base_points": pts, "base_gf": gf, "base_ga": ga, "base_gd": gf - ga,
            "title_prob": obj["title"], "top_k_prob": obj["top_k"], "top_k_alt_prob": obj["top_k_alt"],
            "top_half_prob": obj["top_half"], "relegation_prob": obj["relegation"],
            "expected_points": core.pts.mean(axis=0), "points_sd": core.pts.std(axis=0),
            "expected_gd": core.gd.mean(axis=0), "expected_rank": pos.mean(axis=0),
            "n_sims": n_sims, "n_remaining_fixtures": len(fx), "top_k": core.top_k, "n_releg": core.n_releg,
        }).sort_values(["league_code", "expected_rank"]).reset_index(drop=True)
        obj_frames.append(obj_df)

        pd_long = pos_dist.stack().rename("probability").reset_index()
        pd_long.columns = ["team", "final_position", "probability"]
        pd_long.insert(0, "league_code", code)
        pd_long.insert(1, "season_label", LIVE_SEASON)
        pos_frames.append(pd_long)

        at = at_stake_rows(core, code, LIVE_SEASON, as_of, n_sims)
        at_frames.append(at)

        fxf = fixtures_frame(fx)
        fxf.insert(0, "league_code", code)
        fxf.insert(1, "season_label", LIVE_SEASON)
        fx_frames.append(fxf)
        info_by_league[code] = info
        obj_sorted = obj_df.sort_values("title_prob", ascending=False)
        summary_rows.append({
            "league_code": code, "as_of_date": as_of, "played_matches": len(cur), "n_remaining": len(fx),
            "teams": len(teams), "title_favourite": str(obj_sorted.iloc[0]["team"]),
            "title_favourite_prob": float(obj_sorted.iloc[0]["title_prob"]),
            "second_favourite": str(obj_sorted.iloc[1]["team"]),
            "second_favourite_prob": float(obj_sorted.iloc[1]["title_prob"]),
            "top4_favourite": str(obj_df.sort_values("top_k_prob", ascending=False).iloc[0]["team"]),
            "n_sims": n_sims, "seconds": round(time.time() - t0, 1),
        })
        log.info("at_stake.live.done", league=code, remaining=len(fx), title_fav=summary_rows[-1]["title_favourite"],
                 p=round(summary_rows[-1]["title_favourite_prob"], 3), seconds=round(time.time() - t0, 1))

    live_objects = pd.concat(obj_frames, ignore_index=True)
    live_pos = pd.concat(pos_frames, ignore_index=True)
    live_at = pd.concat(at_frames, ignore_index=True)
    live_fx = pd.concat(fx_frames, ignore_index=True)
    live_dc = pd.concat(dc_frames, ignore_index=True)
    write_parquet(live_objects, lh.path("simulation", "live_season_simulations.parquet"))
    write_parquet(live_pos, lh.path("simulation", "live_position_distributions.parquet"))
    write_parquet(live_at, lh.path("simulation", "live_at_stake.parquet"))
    write_parquet(live_fx, lh.path("simulation", "live_remaining_fixtures.parquet"))
    write_parquet(live_dc, lh.path("simulation", "live_dc_params.parquet"))
    live_info = {
        "generated_at": utc_now(), "season_label": LIVE_SEASON, "n_sims": n_sims, "seed": seed,
        "leagues": summary_rows, "fixture_construction": info_by_league,
        "fixture_construction_note": "Remaining fixtures are constructed (not present in source data): prior-season directed pair-count template with a one-home-fixture floor per ordered pair, minus matches already played in the partial 2026/27 season; residual per-team imbalance reflects split formats and promotions.",
    }
    save_json(live_info, lh.path("simulation", "live_summary.json"))
    return live_info


# ---------------------------------------------------------------------------
# Historical as-of matchday showcase + season-end back-validation
# ---------------------------------------------------------------------------
def run_one_historical(silver: pd.DataFrame, cfg: PipelineConfig, league_code: str, season_label: str,
                       as_of_matchday: int, n_sims: int, seed: int, top_k: int = 4, top_k_alt: int = 5):
    g = _chrono(silver[silver["league_code"] == league_code])
    season = g[g["season_label"] == season_label].reset_index(drop=True)
    teams = sorted(set(season["home_team"]) | set(season["away_team"]))
    T = len(teams)
    rnd = max(1, T // 2)
    n_cut = int(min(len(season) - 1, as_of_matchday * rnd))
    played = season.iloc[:n_cut].reset_index(drop=True)
    remaining = season.iloc[n_cut:].reset_index(drop=True)
    played_tbl, pts, gf, ga = league_table(played, teams)
    cutoff_date = played["date"].max()
    ref = cutoff_date + pd.Timedelta(days=1)
    sy = int(season["season_start_year"].iloc[0])
    xi = float(cfg.arena.get("dixon_coles", {}).get("xi_per_day", 0.0045))
    hist = g[(g["season_start_year"] >= sy - 2) & (g["date"] <= cutoff_date)].reset_index(drop=True)
    model = _fit_model(hist, ref, xi)
    fx = fixtures_from_frame(remaining, teams, model)
    core = build_core(teams, pts, gf, ga, fx, n_sims, seed, top_k=top_k, top_k_alt=top_k_alt)
    pos = core.positions()
    obj, pos_dist = core.summarize_positions(pos)
    as_of = str(cutoff_date.date())
    obj_df = pd.DataFrame({
        "league_code": league_code, "season_label": season_label, "as_of_date": as_of, "as_of_matchday": as_of_matchday,
        "team": teams, "played": played_tbl, "base_points": pts, "base_gf": gf, "base_ga": ga, "base_gd": gf - ga,
        "title_prob": obj["title"], "top_k_prob": obj["top_k"], "top_k_alt_prob": obj["top_k_alt"],
        "top_half_prob": obj["top_half"], "relegation_prob": obj["relegation"],
        "expected_points": core.pts.mean(axis=0), "points_sd": core.pts.std(axis=0),
        "expected_gd": core.gd.mean(axis=0), "expected_rank": pos.mean(axis=0),
        "n_sims": n_sims, "n_remaining_fixtures": len(fx), "top_k": core.top_k, "n_releg": core.n_releg,
    }).sort_values("expected_rank").reset_index(drop=True)
    pos_long = pos_dist.stack().rename("probability").reset_index()
    pos_long.columns = ["team", "final_position", "probability"]
    pos_long.insert(0, "league_code", league_code)
    pos_long.insert(1, "season_label", season_label)
    pos_long.insert(2, "as_of_date", as_of)
    at = at_stake_rows(core, league_code, season_label, as_of, n_sims)

    # ---- actual final standings (season end) for back-validation ----
    _, final_pts, final_gf, final_ga = league_table(season, teams)
    final_gd = final_gf - final_ga
    final_tbl = pd.DataFrame({"team": teams, "pts": final_pts, "gd": final_gd, "gf": final_gf})
    final_tbl = final_tbl.sort_values(["pts", "gd", "gf", "team"], ascending=[False, False, False, True]).reset_index(drop=True)
    final_rank = {t: i + 1 for i, t in enumerate(final_tbl["team"])}
    n_releg = core.n_releg
    actual_title = np.array([1.0 if final_rank[t] == 1 else 0.0 for t in teams])
    actual_top = np.array([1.0 if final_rank[t] <= core.top_k else 0.0 for t in teams])
    actual_top_alt = np.array([1.0 if final_rank[t] <= core.top_k_alt else 0.0 for t in teams])
    actual_releg = np.array([1.0 if final_rank[t] > T - n_releg else 0.0 for t in teams])
    bv_rows = []
    case_key = f"{league_code}_{season_label}"
    for obj_name, probs, actual in [
        ("title", obj["title"], actual_title), ("top_k", obj["top_k"], actual_top),
        ("top_k_alt", obj["top_k_alt"], actual_top_alt), ("relegation", obj["relegation"], actual_releg),
    ]:
        brier = float(np.mean((probs - actual) ** 2))
        base_rate = float(actual.mean())
        brier_base = float(np.mean((base_rate - actual) ** 2))
        bv_rows.append({
            "league_code": league_code, "season_label": season_label, "case_key": case_key,
            "as_of_date": as_of, "as_of_matchday": as_of_matchday,
            "objective": obj_name, "brier": brier, "brier_uniform_base_rate": brier_base,
            "brier_skill_vs_base": 1.0 - brier / brier_base if brier_base > 0 else np.nan,
            "n_teams": T, "n_remaining_fixtures": len(fx), "n_sims": n_sims,
        })
    bv = pd.DataFrame(bv_rows)
    meta = {
        "league_code": league_code, "season_label": season_label, "as_of_date": as_of, "as_of_matchday": as_of_matchday,
        "played_matches": int(len(played)), "remaining_matches": int(len(remaining)), "teams": T,
        "top_k": core.top_k, "n_releg": n_releg,
    }
    return obj_df, pos_long, at, bv, final_tbl, meta, len(fx)


def run_historical(cfg: PipelineConfig, silver: pd.DataFrame, lh: Lakehouse, n_sims: int | None = None,
                   seed: int | None = None) -> dict:
    sim_cfg = cfg.simulation
    n_sims = int(n_sims if n_sims is not None else sim_cfg.get("n_sims", 10000))
    seed = int(seed if seed is not None else sim_cfg.get("seed", 20261225))
    top_k = int(sim_cfg.get("top_k", 4))
    top_k_alt = int(sim_cfg.get("top_k_alt", 5))
    cases = list(sim_cfg.get("historical_at_stake", []))
    seen = {(c["league"], c["season"]) for c in cases}

    obj_frames, pos_frames, at_frames, bv_frames, case_metas = [], [], [], [], []
    for i, c in enumerate(cases):
        t0 = time.time()
        obj, posl, at, bv, final_tbl, meta, nfx = run_one_historical(
            silver, cfg, c["league"], c["season"], int(c["as_of_matchday"]), n_sims, seed + 500 + i * 37,
            top_k=top_k, top_k_alt=top_k_alt)
        obj_frames.append(obj)
        pos_frames.append(posl)
        at_frames.append(at)
        bv_frames.append(bv.assign(case_type="historical_at_stake"))
        meta["case_type"] = "historical_at_stake"
        meta["seconds"] = round(time.time() - t0, 1)
        meta["final_table_top4"] = final_tbl.head(4).to_dict(orient="records")
        case_metas.append(meta)
        log.info("at_stake.historical.done", league=c["league"], season=c["season"], seconds=meta["seconds"])

    # ---- extra season-end back-test seasons (E0 unless already covered) ----
    back_seasons = list(sim_cfg.get("backtest_seasons", []))
    for j, sl in enumerate(back_seasons):
        if ("E0", sl) in seen:
            continue
        t0 = time.time()
        obj, posl, at, bv, final_tbl, meta, nfx = run_one_historical(
            silver, cfg, "E0", sl, 30, n_sims, seed + 900 + j * 41, top_k=top_k, top_k_alt=top_k_alt)
        obj_frames.append(obj)
        pos_frames.append(posl)
        bv_frames.append(bv.assign(case_type="backtest_season"))
        meta["case_type"] = "backtest_season"
        meta["seconds"] = round(time.time() - t0, 1)
        meta["final_table_top4"] = final_tbl.head(4).to_dict(orient="records")
        case_metas.append(meta)
        log.info("at_stake.backtest.done", league="E0", season=sl, seconds=meta["seconds"])

    hist_objs = pd.concat(obj_frames, ignore_index=True)
    hist_pos = pd.concat(pos_frames, ignore_index=True)
    hist_at = pd.concat(at_frames, ignore_index=True)
    backval = pd.concat(bv_frames, ignore_index=True)

    # aggregate back-validation summary
    agg = backval.groupby(["case_type", "objective"], as_index=False).agg(
        n_cases=("brier", "size"), mean_brier=("brier", "mean"), mean_brier_uniform_base_rate=("brier_uniform_base_rate", "mean"))
    agg["mean_brier_skill_vs_base"] = 1.0 - agg["mean_brier"] / agg["mean_brier_uniform_base_rate"]
    overall = backval.groupby("case_type", as_index=False).agg(
        n_cases=("case_key", "nunique"), n_objective_rows=("brier", "size"),
        mean_brier=("brier", "mean"), mean_brier_uniform_base_rate=("brier_uniform_base_rate", "mean"))
    overall["mean_brier_skill_vs_base"] = 1.0 - overall["mean_brier"] / overall["mean_brier_uniform_base_rate"]

    write_parquet(hist_objs, lh.path("simulation", "historical_season_simulations.parquet"))
    write_parquet(hist_pos, lh.path("simulation", "historical_position_distributions.parquet"))
    write_parquet(hist_at, lh.path("simulation", "historical_at_stake.parquet"))
    write_parquet(backval, lh.path("simulation", "backvalidation.parquet"))
    write_parquet(agg, lh.path("simulation", "backvalidation_by_objective.parquet"))
    write_parquet(overall, lh.path("simulation", "backvalidation_overall.parquet"))
    hist_info = {
        "generated_at": utc_now(),
        "n_sims": n_sims, "seed": seed,
        "cases": case_metas,
        "backvalidation_overall": overall.to_dict(orient="records"),
        "backvalidation_by_objective": agg.to_dict(orient="records"),
        "definition": "As-of state = first as_of_matchday * floor(n_teams/2) matches in chronological order. Actual season-end standings use points, goal difference, goals scored, then club name. Objectives: title, top_k, top_k_alt, relegation (bottom n_releg: 3 for 18-20 club leagues, 2 for <=17 clubs). Brier skill compares against the uniform base-rate forecast of each objective.",
    }
    save_json(hist_info, lh.path("simulation", "historical_summary.json"))
    return hist_info
