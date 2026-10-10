"""Causal football feature store: every feature for match *m* uses ONLY matches strictly
earlier than *m* in deterministic chronological order (kickoff-aware ordering).

No target column ever enters the feature matrix: pre-match features are computed from
running team / league state BEFORE the match row is consumed, then the state is updated
with that match's result afterwards (classic ``shift(1)`` in event time, expressed as an
online expanding pass so it is exact and leak-free by construction).
"""

from __future__ import annotations

from collections import deque
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.ingest.contracts import forbidden_pattern
from pitchatlas.ratings.glicko2 import Glicko2Engine
from pitchatlas.ratings.global_elo_golo import GlobalEloGolo, sort_matches_chrono
from pitchatlas.ratings.pi_ratings import PiRatingsEngine

KEY_COLUMNS = [
    "match_id", "date", "kickoff_time", "league_code", "season_label", "season_start_year",
    "country", "continent", "home_team", "away_team", "home_team_id", "away_team_id",
]
AUDIT_COLUMNS = ["home_last_match_date", "away_last_match_date"]

FEATURE_COLUMNS: list[str] = [
    # Elo / Glicko / Pi rating priors (all strictly pre-match)
    "elo_home_prior", "elo_away_prior", "elo_diff_prior", "elo_diff_hfa", "dynamic_hfa_elo",
    "sigma_home", "sigma_away", "glicko_home_pre", "glicko_away_pre", "glicko_diff",
    "glicko_rd_home_pre", "glicko_rd_away_pre", "pi_home_pre", "pi_away_pre", "pi_diff",
    # Golo latent attack / defence / expected goals
    "golo_att_home", "golo_def_home", "golo_att_away", "golo_def_away",
    "golo_lambda_home", "golo_lambda_away", "golo_lambda_diff", "dynamic_hfa_goals",
    # Team form (online EWMA + last-5 + rates + rest)
    "home_ppg_ewma", "away_ppg_ewma", "home_gf_ewma", "away_gf_ewma", "home_ga_ewma", "away_ga_ewma",
    "home_gd_ewma", "away_gd_ewma", "home_form5", "away_form5", "form5_diff",
    "home_winrate", "away_winrate", "home_drawrate", "away_drawrate",
    "home_rest_days", "away_rest_days", "rest_days_diff",
    "home_matches_played", "away_matches_played", "matches_played_diff",
    # Season-to-date (current season only, before the match)
    "home_season_ppg", "away_season_ppg", "home_season_gd", "away_season_gd",
    "home_season_matches", "away_season_matches", "season_ppg_diff", "season_gd_diff",
    # League priors (expanding, leave-current-match-out)
    "league_home_win_prior", "league_draw_prior", "league_away_win_prior",
    "league_avg_goals_prior", "league_home_goals_prior", "league_away_goals_prior",
    "tier",
]

EWMA_ALPHA = 0.12


def _new_team_state() -> dict[str, Any]:
    return {
        "n": 0, "wins": 0, "draws": 0, "pts": 0.0, "gf": 0.0, "ga": 0.0,
        "ewma_ppg": 1.0, "ewma_gf": 1.25, "ewma_ga": 1.25, "ewma_gd": 0.0,
        "last_date": None, "last5": deque(maxlen=5),
        "season_year": None, "s_n": 0, "s_pts": 0.0, "s_gf": 0.0, "s_ga": 0.0,
    }


def _league_prior(st: dict[str, float]) -> tuple[float, float, float, float, float, float]:
    n = st["n"]
    hw = (st["home_wins"] + 2.0) / (n + 5.0)
    dr = (st["draws"] + 1.25) / (n + 5.0)
    aw = max(0.02, 1.0 - hw - dr)
    avg_goals = (st["goals_h"] + st["goals_a"] + 2.6 * 2.0) / (n + 2.0)
    h_goals = (st["goals_h"] + 1.5 * 2.0) / (n + 2.0)
    a_goals = (st["goals_a"] + 1.1 * 2.0) / (n + 2.0)
    return hw, dr, aw, avg_goals, h_goals, a_goals


def _attach_rating_priors(df: pd.DataFrame, ratings_cfg: dict | None) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Run the causal ratings engines on the chronologically sorted frame; return priors."""
    elo = GlobalEloGolo(ratings_cfg or {}).process(df)["match_diag"]
    glicko = Glicko2Engine(ratings_cfg or {}).process(df)["match_diag"]
    pi = PiRatingsEngine(ratings_cfg or {}).process(df)["match_diag"]
    n = len(df)
    P = np.empty((n, 15), dtype=float)
    P[:, 0] = elo["prior_elo_home"].to_numpy()
    P[:, 1] = elo["prior_elo_away"].to_numpy()
    P[:, 2] = elo["prior_delta"].to_numpy()
    P[:, 3] = elo["prior_delta"].to_numpy() + elo["dynamic_hfa_elo"].to_numpy()
    P[:, 4] = elo["dynamic_hfa_elo"].to_numpy()
    P[:, 5] = elo["sigma_home"].to_numpy()
    P[:, 6] = elo["sigma_away"].to_numpy()
    P[:, 7] = glicko["glicko_home_pre"].to_numpy()
    P[:, 8] = glicko["glicko_away_pre"].to_numpy()
    P[:, 9] = P[:, 7] - P[:, 8]
    P[:, 10] = glicko["glicko_rd_home_pre"].to_numpy()
    P[:, 11] = glicko["glicko_rd_away_pre"].to_numpy()
    P[:, 12] = pi["pi_home_strength_pre"].to_numpy()
    P[:, 13] = pi["pi_away_strength_pre"].to_numpy()
    P[:, 14] = P[:, 12] - P[:, 13]
    golo = np.empty((n, 8), dtype=float)
    golo[:, 0] = elo["golo_att_home"].to_numpy()
    golo[:, 1] = elo["golo_def_home"].to_numpy()
    golo[:, 2] = elo["golo_att_away"].to_numpy()
    golo[:, 3] = elo["golo_def_away"].to_numpy()
    golo[:, 4] = elo["golo_lambda_home"].to_numpy()
    golo[:, 5] = elo["golo_lambda_away"].to_numpy()
    golo[:, 6] = golo[:, 4] - golo[:, 5]
    golo[:, 7] = elo["dynamic_hfa_goals"].to_numpy()
    return np.hstack([P, golo]), P, golo


def _team_feats(st: dict[str, Any], date: pd.Timestamp, season_year: int, prefix: str, out: dict[str, np.ndarray], i: int) -> None:
    """Write pre-match team features (does NOT mutate state)."""
    n = st["n"]
    out[f"{prefix}_ppg_ewma"][i] = st["ewma_ppg"]
    out[f"{prefix}_gf_ewma"][i] = st["ewma_gf"]
    out[f"{prefix}_ga_ewma"][i] = st["ewma_ga"]
    out[f"{prefix}_gd_ewma"][i] = st["ewma_gd"]
    out[f"{prefix}_form5"][i] = float(np.mean(st["last5"])) if len(st["last5"]) else 1.0
    out[f"{prefix}_winrate"][i] = (st["wins"] + 1.0) / (n + 3.0)
    out[f"{prefix}_drawrate"][i] = (st["draws"] + 0.8) / (n + 3.0)
    if st["last_date"] is None:
        rest = 7.0
    else:
        rest = float(np.clip((date - st["last_date"]).days, 0, 60))
    out[f"{prefix}_rest_days"][i] = rest
    out[f"{prefix}_matches_played"][i] = float(np.log1p(n))
    if st["season_year"] == season_year and st["s_n"] > 0:
        out[f"{prefix}_season_ppg"][i] = st["s_pts"] / st["s_n"]
        out[f"{prefix}_season_gd"][i] = (st["s_gf"] - st["s_ga"]) / st["s_n"]
        out[f"{prefix}_season_matches"][i] = float(st["s_n"])
    else:
        out[f"{prefix}_season_ppg"][i] = 1.0
        out[f"{prefix}_season_gd"][i] = 0.0
        out[f"{prefix}_season_matches"][i] = 0.0


def _update_team(st: dict[str, Any], date: pd.Timestamp, season_year: int, gf: float, ga: float) -> None:
    pts = 3.0 if gf > ga else (1.0 if gf == ga else 0.0)
    st["n"] += 1
    st["pts"] += pts
    st["gf"] += gf
    st["ga"] += ga
    if gf > ga:
        st["wins"] += 1
    elif gf == ga:
        st["draws"] += 1
    a = EWMA_ALPHA
    st["ewma_ppg"] = (1 - a) * st["ewma_ppg"] + a * pts
    st["ewma_gf"] = (1 - a) * st["ewma_gf"] + a * gf
    st["ewma_ga"] = (1 - a) * st["ewma_ga"] + a * ga
    st["ewma_gd"] = (1 - a) * st["ewma_gd"] + a * (gf - ga)
    st["last5"].append(pts)
    st["last_date"] = date
    if st["season_year"] != season_year:
        st["season_year"] = season_year
        st["s_n"] = 0
        st["s_pts"] = 0.0
        st["s_gf"] = 0.0
        st["s_ga"] = 0.0
    st["s_n"] += 1
    st["s_pts"] += pts
    st["s_gf"] += gf
    st["s_ga"] += ga


def build_causal_features(
    matches: pd.DataFrame,
    ratings_cfg: dict | None = None,
    only_features: bool = False,
) -> pd.DataFrame:
    """Build the leak-free pre-match feature table for ``matches``.

    Parameters
    ----------
    matches : Silver-compatible frame (must include ``home_team_id``/``away_team_id`` and
        final scores/goals for state updates; those targets are NEVER read into features
        of the same row).
    ratings_cfg : ratings section of pipeline config (passed to the online rating engines).
    only_features : if True return only FEATURE_COLUMNS (used by invariance tests).
    """
    df = sort_matches_chrono(matches)
    if "home_team_id" not in df.columns or "away_team_id" not in df.columns:
        raise ValueError("build_causal_features requires home_team_id/away_team_id columns")
    n = len(df)
    # rating priors computed causally by the online rating engines
    priors_all, _, _ = _attach_rating_priors(df, ratings_cfg)

    out: dict[str, np.ndarray] = {c: np.empty(n, dtype=float) for c in FEATURE_COLUMNS}
    # placeholders for rating/golo block, filled after loop copy
    home_last = np.empty(n, dtype="datetime64[ns]")
    away_last = np.empty(n, dtype="datetime64[ns]")

    states: dict[str, dict[str, Any]] = {}
    league_states: dict[str, dict[str, float]] = {}
    date_py = pd.to_datetime(df["date"]).dt.normalize().values.astype("datetime64[D]")
    seasons = df["season_start_year"].to_numpy()
    tiers = df["tier"].to_numpy()
    leagues = df["league_code"].to_numpy()
    tids_h = df["home_team_id"].to_numpy()
    tids_a = df["away_team_id"].to_numpy()
    fthg = df["fthg"].to_numpy(dtype=float)
    ftag = df["ftag"].to_numpy(dtype=float)

    i = 0
    while i < n:
        # Group all matches on the same calendar date. Features for every row on date d
        # are computed BEFORE any result on date d updates state, so the audit columns
        # satisfy last_match_date < date strictly even for source rows where the same
        # club label appears twice on one date across tiers.
        d0 = date_py[i]
        j = i + 1
        while j < n and date_py[j] == d0:
            j += 1

        for k in range(i, j):
            lc = leagues[k]
            d_norm = pd.Timestamp(date_py[k])
            sy = int(seasons[k])
            hs = states.get(tids_h[k])
            as_ = states.get(tids_a[k])
            if hs is None:
                hs = _new_team_state()
                states[tids_h[k]] = hs
            if as_ is None:
                as_ = _new_team_state()
                states[tids_a[k]] = as_

            home_last[k] = np.datetime64("NaT") if hs["last_date"] is None else np.datetime64(hs["last_date"])
            away_last[k] = np.datetime64("NaT") if as_["last_date"] is None else np.datetime64(as_["last_date"])

            # ---- pre-match features (state untouched by any match on this date) ----
            _team_feats(hs, d_norm, sy, "home", out, k)
            _team_feats(as_, d_norm, sy, "away", out, k)
            out["form5_diff"][k] = out["home_form5"][k] - out["away_form5"][k]
            out["rest_days_diff"][k] = out["home_rest_days"][k] - out["away_rest_days"][k]
            out["matches_played_diff"][k] = out["home_matches_played"][k] - out["away_matches_played"][k]
            out["season_ppg_diff"][k] = out["home_season_ppg"][k] - out["away_season_ppg"][k]
            out["season_gd_diff"][k] = out["home_season_gd"][k] - out["away_season_gd"][k]
            out["tier"][k] = float(tiers[k])

            ls = league_states.get(lc)
            if ls is None:
                ls = {"n": 0.0, "home_wins": 0.0, "draws": 0.0, "goals_h": 0.0, "goals_a": 0.0}
                league_states[lc] = ls
            hw, dr, aw, ag, hg, agv = _league_prior(ls)
            out["league_home_win_prior"][k] = hw
            out["league_draw_prior"][k] = dr
            out["league_away_win_prior"][k] = aw
            out["league_avg_goals_prior"][k] = ag
            out["league_home_goals_prior"][k] = hg
            out["league_away_goals_prior"][k] = agv

        # ---- consume this date's results to update state AFTER feature extraction ----
        for k in range(i, j):
            lc = leagues[k]
            d_norm = pd.Timestamp(date_py[k])
            sy = int(seasons[k])
            hs = states[tids_h[k]]
            as_ = states[tids_a[k]]
            ls = league_states[lc]
            x, y = float(fthg[k]), float(ftag[k])
            _update_team(hs, d_norm, sy, x, y)
            _update_team(as_, d_norm, sy, y, x)
            ls["n"] += 1.0
            if x > y:
                ls["home_wins"] += 1.0
            elif x == y:
                ls["draws"] += 1.0
            ls["goals_h"] += x
            ls["goals_a"] += y
        i = j

    # rating + golo features straight from pre-match engine diagnostics
    for j, c in enumerate(FEATURE_COLUMNS[:15 + 8]):
        out[c] = priors_all[:, j].astype(float)

    feat = pd.DataFrame(out)
    if only_features:
        return feat

    keys = df[KEY_COLUMNS].copy().reset_index(drop=True)
    keys["home_last_match_date"] = pd.to_datetime(home_last)
    keys["away_last_match_date"] = pd.to_datetime(away_last)
    result = pd.concat([keys, feat], axis=1)
    return result


def assert_feature_contract(features: pd.DataFrame, feature_cols: list[str] | None = None) -> None:
    """Fail if any target/forbidden column is present among the model features."""
    cols = feature_cols if feature_cols is not None else [c for c in FEATURE_COLUMNS if c in features.columns]
    banned = {"fthg", "ftag", "ftr", "hthg", "htag", "htr", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af",
              "hy", "ay", "hr", "ar", "match_id", "date", "home_team", "away_team"}
    bad = [c for c in cols if c in banned or forbidden_pattern().search(c)]
    if bad:
        raise AssertionError(f"feature contract violated: {bad}")
    missing = [c for c in FEATURE_COLUMNS if c not in features.columns]
    if missing:
        raise AssertionError(f"missing feature columns: {missing[:10]}")
