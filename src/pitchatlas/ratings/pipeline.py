"""Phase 2 orchestration: run all rating engines on the pure-football Silver table and
materialise Gold rating artifacts (match-enriched history, latest tables, HFA tables,
Dixon-Coles parameters and exact scoreline matrices)."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.contracts import assert_pure_football_columns
from pitchatlas.ingest.entity_resolution import attach_team_ids
from pitchatlas.ingest.lakehouse import Lakehouse, is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.ratings.dixon_coles import DixonColesModel, fit_dixon_coles, predict_probs_batch
from pitchatlas.ratings.glicko2 import Glicko2Engine
from pitchatlas.ratings.global_elo_golo import GlobalEloGolo, sort_matches_chrono
from pitchatlas.ratings.pi_ratings import PiRatingsEngine
from pitchatlas.utils import load_json, save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.ratings.pipeline")


def load_silver(cfg: PipelineConfig) -> pd.DataFrame:
    p = cfg.artifact("silver", "matches.parquet")
    df = pd.read_parquet(p, engine="pyarrow")
    df["date"] = pd.to_datetime(df["date"])
    if "home_team_id" not in df.columns:
        df = attach_team_ids(df)
    return df


def run_ratings(cfg: PipelineConfig | None = None, force: bool = False) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "ratings_v1"}, upstream=["silver/matches.parquet"])
    required = [
        "gold/matches_enriched.parquet", "gold/team_ratings_latest.parquet", "gold/ratings_history.parquet",
        "gold/league_hfa_history.parquet", "gold/league_hfa_latest.parquet",
        "gold/dc_league_params.parquet", "gold/dc_matrices/leagues.json", "gold/ratings_summary.json",
    ]
    if not force and is_fresh(cfg, "ratings", sig, required):
        log.info("ratings.cached", signature=sig[:12])
        return load_json(cfg.artifact("gold", "ratings_summary.json"))

    log.info("ratings.start")
    lh = Lakehouse(cfg)
    silver = load_silver(cfg)
    chrono = sort_matches_chrono(silver)
    log.info("ratings.sorted", rows=len(chrono))

    # ---------------- Global ClubElo + Golo ----------------
    t1 = time.time()
    elo_engine = GlobalEloGolo(cfg.ratings)
    elo = elo_engine.process(chrono)
    diag = elo["match_diag"]
    log.info("ratings.elo_golo.done", seconds=round(time.time() - t1, 1))

    # ---------------- Glicko-2 ----------------
    t1 = time.time()
    glicko = Glicko2Engine(cfg.ratings).process(chrono)
    log.info("ratings.glicko2.done", seconds=round(time.time() - t1, 1))

    # ---------------- Pi-Ratings ----------------
    t1 = time.time()
    pi = PiRatingsEngine(cfg.ratings).process(chrono)
    log.info("ratings.pi.done", seconds=round(time.time() - t1, 1))

    # ---------------- Per-league time-decayed Dixon-Coles ----------------
    t1 = time.time()
    dc_cfg = cfg.arena.get("dixon_coles", {}) if isinstance(cfg.arena, dict) else {}
    xi = float(dc_cfg.get("xi_per_day", 0.0045))
    window = int(dc_cfg.get("train_window_seasons", 4))
    dc_models: dict[str, DixonColesModel] = {}
    dc_param_rows = []
    matrix_json: dict = {}
    for code, g in silver.groupby("league_code", sort=True):
        g = g.sort_values(["season_start_year", "date"])
        ys = sorted(g["season_start_year"].unique())
        win_years = ys[-window:] if len(ys) > window else ys
        sub = g[g["season_start_year"].isin(win_years)]
        # Refit at each season end for the arena later is done in the arena module; here fit on
        # the most recent window (up to the latest date in the league) for the published matrix.
        ref_date = sub["date"].max() + pd.Timedelta(days=1)
        model = fit_dixon_coles(sub, xi_per_day=xi, ref_date=ref_date, maxiter=800)
        dc_models[code] = model
        p = model.to_export_frame()
        p.insert(0, "league_code", code)
        dc_param_rows.append(p)
    dc_params = pd.concat(dc_param_rows, ignore_index=True)

    # exact scoreline matrices for every league's top-6 clubs by attack (sanity + API artifact)
    for code, model in dc_models.items():
        p = dc_params[dc_params["league_code"] == code].sort_values("attack", ascending=False)
        teams = p["team"].head(8).tolist()
        entries = []
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                mat = model.scoreline_matrix(h, a, max_goals=8)
                entries.append({
                    "home": h, "away": a,
                    "lambda_home": round(model.expected_goals(h, a)[0], 4),
                    "lambda_away": round(model.expected_goals(h, a)[1], 4),
                    "matrix_sum": float(mat.sum()),
                    "min_entry": float(mat.min()),
                    "p_home": float(np.tril(mat, -1).sum()),
                    "p_draw": float(np.trace(mat)),
                    "p_away": float(np.triu(mat, 1).sum()),
                    "top_scoreline": f"{int(np.unravel_index(mat.argmax(), mat.shape)[0])}-{int(np.unravel_index(mat.argmax(), mat.shape)[1])}",
                })
        matrix_json[code] = {
            "gamma": model.gamma, "rho": model.rho, "xi": model.xi, "n_matches": model.n_matches,
            "train_start": model.train_start, "train_end": model.train_end,
            "teams": teams, "matrices": entries,
            "max_abs_sum_error": float(max(abs(e["matrix_sum"] - 1.0) for e in entries)),
        }

    # full-league DC prediction for every match using each league's fitted (most recent) model
    dc_prob = np.full((len(chrono), 3), np.nan)
    for code, model in dc_models.items():
        mask = (chrono["league_code"] == code).to_numpy()
        pr = predict_probs_batch(model, chrono.loc[mask, "home_team"].to_numpy(), chrono.loc[mask, "away_team"].to_numpy())
        dc_prob[mask] = pr["probs"]
    log.info("ratings.dixon_coles.done", leagues=len(dc_models), seconds=round(time.time() - t1, 1))

    # ---------------- Merge into Gold match table ----------------
    gold = chrono.copy()
    add = diag.drop(columns=["match_id"])
    gold = pd.concat([gold, add.reset_index(drop=True)], axis=1)
    for src in [glicko["match_diag"], pi["match_diag"]]:
        gold = pd.concat([gold, src.drop(columns=["match_id"]).reset_index(drop=True)], axis=1)
    gold["dc_home_prob"] = dc_prob[:, 0]
    gold["dc_draw_prob"] = dc_prob[:, 1]
    gold["dc_away_prob"] = dc_prob[:, 2]

    # Enriched internal columns (allowed prefixes are checked on the pure-football subset)
    gold["home_team_id"] = chrono["home_team_id"].to_numpy()
    gold["away_team_id"] = chrono["away_team_id"].to_numpy()
    gold["elo_for_home"] = gold["prior_elo_home"]
    gold["elo_for_away"] = gold["prior_elo_away"]

    # ---------------- History / latest rating tables ----------------
    elo_hist = elo["history"].copy()
    # world rank history: rank each team's elo_post after each date
    elo_hist["world_rank_post"] = elo_hist.groupby("date")["elo_post"].rank(ascending=False, method="min").astype(int)
    elo_latest = elo["latest"].copy()
    elo_latest["model"] = "clubelo_golo"

    glicko_hist = glicko["history"]
    glicko_latest = glicko["latest"]
    pi_hist = pi["history"]
    pi_latest = pi["latest"]

    # combined latest table
    latest = elo_latest.rename(columns={
        "elo": "elo", "sigma": "elo_sigma", "golo_att": "golo_att", "golo_def": "golo_def", "golo_net": "golo_net",
    })[["world_rank", "team_id", "team_name", "country", "continent", "last_league", "last_season", "date",
        "n_matches", "elo", "elo_sigma", "golo_att", "golo_def", "golo_net"]].copy()
    latest = latest.merge(
        glicko_latest[["team_id", "glicko", "glicko_rd", "glicko_vol", "glicko_rank"]], on="team_id", how="left"
    ).merge(
        pi_latest[["team_id", "pi_home", "pi_away", "pi_overall_post", "pi_rank"]], on="team_id", how="left"
    )
    # also add each team's most recent Elo history point over time already in elo_hist
    team_meta = silver.groupby("home_team_id").agg(
        first_seen=("date", "min"), last_seen=("date", "max"), n_silver_matches=("match_id", "size")
    ).reset_index().rename(columns={"home_team_id": "team_id"})
    latest = latest.merge(team_meta, on="team_id", how="left")
    latest["world_rank"] = latest["elo"].rank(ascending=False, method="min").astype(int)
    latest = latest.sort_values(["world_rank", "team_id"]).reset_index(drop=True)

    # ---------------- Persist ----------------
    # Pure-football contract check on a projected silver-compatible frame + derived prefixes
    from pitchatlas.ingest.contracts import SILVER_COLUMNS, find_forbidden_columns
    forbidden = find_forbidden_columns(list(gold.columns))
    assert not forbidden, f"forbidden columns in gold: {forbidden}"
    gold_silver_part = gold[SILVER_COLUMNS]
    assert_pure_football_columns(gold_silver_part, table="gold.silver_projection")

    write_parquet(gold, lh.path("gold", "matches_enriched.parquet"))
    write_parquet(elo_hist, lh.path("gold", "ratings_history.parquet"))
    write_parquet(latest, lh.path("gold", "team_ratings_latest.parquet"))
    write_parquet(glicko_hist, lh.path("gold", "glicko_history.parquet"))
    write_parquet(pi_hist, lh.path("gold", "pi_history.parquet"))
    write_parquet(elo["hfa_history"], lh.path("gold", "league_hfa_history.parquet"))
    write_parquet(elo["hfa_latest"], lh.path("gold", "league_hfa_latest.parquet"))
    write_parquet(dc_params, lh.path("gold", "dc_league_params.parquet"))
    save_json(matrix_json, lh.path("gold", "dc_matrices", "leagues.json"))

    # league-season dynamic Elo/HFA summary for 38 leagues (replace Glicko/DC diagnostics for key summaries)
    hfa_hist = elo["hfa_history"]
    # add Glicko/DC 1X2 league-season RPS for each league-season using diagnostic predictions
    eval_df = gold[["league_code", "season_label", "season_start_year", "ftr", "dc_home_prob", "dc_draw_prob", "dc_away_prob",
                    "glicko_home_prob", "glicko_draw_prob", "glicko_away_prob", "elo_home_prob", "elo_draw_prob", "elo_away_prob",
                    "pi_home_prob", "pi_draw_prob", "pi_away_prob", "golo_home_prob", "golo_draw_prob", "golo_away_prob"]].copy()
    y = eval_df["ftr"].map({"H": 0, "D": 1, "A": 2}).to_numpy()
    for prefix in ["elo", "golo", "glicko", "pi", "dc"]:
        P = eval_df[[f"{prefix}_home_prob", f"{prefix}_draw_prob", f"{prefix}_away_prob"]].to_numpy()
        P = np.clip(P / P.sum(axis=1, keepdims=True), 1e-9, 1.0)
        onehot = np.eye(3)[y]
        rps = 0.5 * ((np.cumsum(P, axis=1) - np.cumsum(onehot, axis=1)) ** 2).sum(axis=1)
        ll = -np.log(P[np.arange(len(y)), y])
        eval_df[f"{prefix}_rps"] = rps
        eval_df[f"{prefix}_logloss"] = ll
        eval_df[f"{prefix}_correct"] = (P.argmax(axis=1) == y).astype(float)
    agg = eval_df.groupby(["league_code", "season_label", "season_start_year"], as_index=False).agg(
        n_matches=("ftr", "size"),
        **{f"{p}_{m}": (f"{p}_{m}", "mean") for p in ["elo", "golo", "glicko", "pi", "dc"] for m in ["rps", "logloss", "correct"]},
    )
    league_season = agg.merge(hfa_hist, on=["league_code", "season_label", "season_start_year"], how="left")

    # summary
    top25 = latest.head(25)[["world_rank", "team_name", "country", "last_league", "elo", "elo_sigma", "glicko", "pi_overall_post"]].to_dict(orient="records")
    hfa_latest = elo["hfa_latest"]
    summary = {
        "generated_at": utc_now(),
        "n_clubs": int(len(latest)),
        "n_matches_enriched": int(len(gold)),
        "n_leagues_hfa": int(len(hfa_latest)),
        "n_leagues_dc": int(len(dc_models)),
        "top25_global": top25,
        "elo_conservation": {
            "mean_elo_latest": float(latest["elo"].mean()),
            "median_elo_latest": float(latest["elo"].median()),
            "max_elo": float(latest["elo"].max()),
            "min_elo": float(latest["elo"].min()),
            "mean_golo_att": float(latest["golo_att"].mean()),
            "mean_golo_def": float(latest["golo_def"].mean()),
        },
        "hfa_top10_goals": hfa_latest.head(10)[["league_code", "country", "latest_season", "hfa_goals_latest", "home_win_pct_latest", "draw_pct_latest", "home_points_share_latest"]].to_dict(orient="records"),
        "hfa_bottom5_goals": hfa_latest.tail(5)[["league_code", "country", "latest_season", "hfa_goals_latest", "home_win_pct_latest", "draw_pct_latest", "home_points_share_latest"]].to_dict(orient="records"),
        "dc_checks": {
            "n_leagues": len(matrix_json),
            "max_abs_matrix_sum_error": float(max(v["max_abs_sum_error"] for v in matrix_json.values())),
            "min_matrix_entry": float(min(m["min_entry"] for v in matrix_json.values() for m in v["matrices"])),
            "rho_range": [float(dc_params.groupby("league_code")["rho"].first().min()), float(dc_params.groupby("league_code")["rho"].first().max())],
            "gamma_range": [float(dc_params.groupby("league_code")["gamma"].first().min()), float(dc_params.groupby("league_code")["gamma"].first().max())],
        },
        "league_season_eval_mean": league_season[[f"{p}_{m}" for p in ["elo", "golo", "glicko", "pi", "dc"] for m in ["rps", "logloss"]]]
        .mean().round(5).to_dict(),
        "sha256": {
            "matches_enriched": sha256_file(lh.path("gold", "matches_enriched.parquet")),
            "team_ratings_latest": sha256_file(lh.path("gold", "team_ratings_latest.parquet")),
            "ratings_history": sha256_file(lh.path("gold", "ratings_history.parquet")),
            "league_hfa_history": sha256_file(lh.path("gold", "league_hfa_history.parquet")),
        },
    }
    save_json(summary, lh.path("gold", "ratings_summary.json"))
    write_parquet(league_season, lh.path("gold", "league_season_ratings.parquet"))
    write_parquet(eval_df, lh.path("gold", "match_rating_diagnostics.parquet"))

    manifest = load_json(cfg.artifact("run_manifest.json"))
    manifest.setdefault("artifacts", {}).update({
        "gold/matches_enriched.parquet": {"rows": int(len(gold)), "sha256": summary["sha256"]["matches_enriched"]},
        "gold/team_ratings_latest.parquet": {"rows": int(len(latest)), "sha256": summary["sha256"]["team_ratings_latest"]},
        "gold/ratings_history.parquet": {"rows": int(len(elo_hist)), "sha256": summary["sha256"]["ratings_history"]},
        "gold/league_hfa_history.parquet": {"rows": int(len(hfa_hist)), "sha256": summary["sha256"]["league_hfa_history"]},
    })
    phases = manifest.setdefault("phases", {})
    phases["ratings"] = {"signature": sig, "completed_at": utc_now(),
                         "summary": {"n_clubs": len(latest), "seconds": round(time.time() - t0, 1)}}
    save_json(manifest, cfg.artifact("run_manifest.json"))
    lh.refresh_views()
    log.info("ratings.done", clubs=len(latest), seconds=round(time.time() - t0, 1))
    return summary


def print_ratings_summary(summary: dict, cfg: PipelineConfig | None = None) -> None:
    cfg = cfg or get_config()
    print("\nPHASE 2 - GLOBAL CLUBELO + GOLO: TOP 25 CLUBS")
    t = pd.DataFrame(summary["top25_global"])
    print(t.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
    print("\nDYNAMIC HOME-FIELD ADVANTAGE (goals) - highest 10 leagues")
    h = pd.DataFrame(summary["hfa_top10_goals"])
    print(h.to_string(index=False))
    print("Lowest 5 leagues:")
    print(pd.DataFrame(summary["hfa_bottom5_goals"]).to_string(index=False))
    print("\nTOTAL LEAGUES:", summary["n_leagues_hfa"], "| Elo mean:", round(summary["elo_conservation"]["mean_elo_latest"], 1))
    print("Dixon-Coles matrix checks:", summary["dc_checks"])
    print("League-season mean metrics:", summary["league_season_eval_mean"])
