"""Global ClubElo-inspired Dynamic Elo + Golo (Goal-Expectation Rating) engine.

Every club carries a continuous identity (``team_id``) across tiers and seasons and is
tracked online with:

* **Elo** ``R_i`` with margin-of-victory scaling, plus an uncertainty band ``sigma_i``
  that shrinks with match evidence and expands with inactivity / tier jumps.
* **Golo** latent attack ``att_i`` and defensive strength ``dfc_i`` in log-goal space:
  ``lambda_home = exp(mu_L + hfa_L + att_h - dfc_a)``,
  ``lambda_away = exp(mu_L + att_a - dfc_h)``,
  updated by online Poisson gradient steps with lazy exponential decay.
* **Dynamic league home-field advantage** ``HFA_L(t)`` (goals and Elo points), updated
  online per league with EWMA so structurally different leagues get their own HFA.
* **Cross-tier promotion / relegation bridge** across the 6 European pyramids: a club
  keeps its identity and rating but receives a bridge offset when it changes tier.

The engine emits ClubElo-grade per-match diagnostics:
``prior_delta ± sigma``, ``dynamic_hfa``, Elo ``1/X/2 %``, Golo expected score, goals,
``game_delta`` (home Elo change) and ``post_delta``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

_LOG_FACT_CACHE: dict[int, np.ndarray] = {}


def sort_matches_chrono(df: pd.DataFrame) -> pd.DataFrame:
    """Deterministic global chronological order used by every sequential rating engine."""
    d = df.copy()
    if "kickoff_time" in d.columns:
        ko = d["kickoff_time"].fillna("99:99:99").astype(str).str.slice(0, 8)
    else:
        ko = "99:99:99"
    d["_ko_sort"] = ko
    d = d.sort_values(["date", "_ko_sort", "league_code", "match_id"], kind="mergesort").reset_index(drop=True)
    return d.drop(columns=["_ko_sort"])


def _log_fact(k: np.ndarray) -> np.ndarray:
    key = int(k[-1])
    if key not in _LOG_FACT_CACHE:
        _LOG_FACT_CACHE[key] = np.array([math.lgamma(i + 1) for i in k])
    return _LOG_FACT_CACHE[key]


def poisson_1x2(home_lam: np.ndarray, away_lam: np.ndarray, max_goals: int = 10) -> np.ndarray:
    """Vectorised independent-Poisson 1X2 probabilities. Returns (N, 3) as [H, D, A]."""
    hl = np.clip(np.nan_to_num(np.asarray(home_lam, dtype=float), nan=1.3), 0.01, 12.0)
    al = np.clip(np.nan_to_num(np.asarray(away_lam, dtype=float), nan=1.1), 0.01, 12.0)
    k = np.arange(max_goals + 1)
    lf = _log_fact(k)
    out = np.empty((len(hl), 3), dtype=float)
    chunk = 20000
    for start in range(0, len(hl), chunk):
        h = hl[start:start + chunk]
        a = al[start:start + chunk]
        ph = np.exp(-h[:, None] + k[None, :] * np.log(h[:, None]) - lf[None, :])
        pa = np.exp(-a[:, None] + k[None, :] * np.log(a[:, None]) - lf[None, :])
        ph /= ph.sum(axis=1, keepdims=True)
        pa /= pa.sum(axis=1, keepdims=True)
        mat = ph[:, :, None] * pa[:, None, :]
        out[start:start + chunk, 0] = np.tril(mat, k=-1).sum(axis=(1, 2))
        out[start:start + chunk, 1] = np.trace(mat, axis1=1, axis2=2)
        out[start:start + chunk, 2] = np.triu(mat, k=1).sum(axis=(1, 2))
    out /= out.sum(axis=1, keepdims=True)
    return out


def elo_to_1x2(dr: float, draw_max: float = 0.28, draw_scale: float = 280.0) -> tuple[float, float, float]:
    """Map an Elo difference (home advantage included) to admissible 1X2 probabilities."""
    e_home = 1.0 / (1.0 + 10.0 ** (-dr / 400.0))
    p_draw = draw_max * math.exp(-((dr / draw_scale) ** 2))
    p_home = max(e_home - 0.5 * p_draw, 0.005)
    p_away = max(1.0 - e_home - 0.5 * p_draw, 0.005)
    p_draw = max(1.0 - p_home - p_away, 0.01)
    total = p_home + p_draw + p_away
    return p_home / total, p_draw / total, p_away / total


@dataclass
class _TeamState:
    elo: float
    sigma: float
    att: float
    dfc: float
    last_date_ord: int
    last_tier: int
    last_season: int
    last_league: str
    n_matches: int
    team_name: str
    country: str
    continent: str


class GlobalEloGolo:
    """Online ClubElo + Golo engine with dynamic league HFA and tier bridges."""

    def __init__(self, ratings_cfg: dict | None = None, bridge_elo: float | None = None, bridge_golo: float | None = None):
        cfg = ratings_cfg or {}
        elo_cfg = cfg.get("elo", {})
        golo_cfg = cfg.get("golo", {})
        self.initial_elo = float(elo_cfg.get("initial", 1500.0))
        self.k_base = float(elo_cfg.get("k_base", 20.0))
        self.sigma_initial = float(elo_cfg.get("sigma_initial", 90.0))
        self.sigma_min = float(elo_cfg.get("sigma_min", 18.0))
        self.sigma_process = float(elo_cfg.get("sigma_process", 2.5))
        self.tier_gap_elo = float(bridge_elo if bridge_elo is not None else elo_cfg.get("tier_gap_elo", 70.0))
        self.bridge_golo = float(bridge_golo if bridge_golo is not None else golo_cfg.get("bridge_golo", 0.12))
        self.elo_per_goal = 250.0
        self.eta = float(golo_cfg.get("learning_rate", 0.035))
        self.decay_daily = float(golo_cfg.get("decay", golo_cfg.get("decay_daily", 0.999)))
        self.mu_init = math.log(float(golo_cfg.get("initial_away_goals", 1.15)) + 0.15)
        self.hfa_goal_init = float(golo_cfg.get("hfa_initial", 0.25))
        self.alpha_hfa = 0.008
        self.alpha_mu = 0.004
        self.alpha_pts = 0.01
        self.alpha_home_win = 0.01
        self.teams: dict[str, _TeamState] = {}
        self.league_state: dict[str, dict] = {}

    def _league(self, code: str) -> dict:
        st = self.league_state.get(code)
        if st is None:
            st = {"hfa_goal": self.hfa_goal_init, "mu": self.mu_init, "home_pts_share": 0.5, "home_win": 0.45, "n": 0}
            self.league_state[code] = st
        return st

    def _get_team(self, team_id: str, tier: int, season: int, league_code: str, date_ord: int,
                  name: str, country: str, continent: str) -> tuple[_TeamState, float, float]:
        st = self.teams.get(team_id)
        if st is None:
            elo0 = self.initial_elo - self.tier_gap_elo * (tier - 1)
            st = _TeamState(elo=elo0, sigma=self.sigma_initial, att=0.0, dfc=0.0, last_date_ord=date_ord,
                            last_tier=tier, last_season=season, last_league=league_code, n_matches=0,
                            team_name=name, country=country, continent=continent)
            self.teams[team_id] = st
            return st, 0.0, 1.0
        bridge_step = 0.0
        if season != st.last_season and tier != st.last_tier:
            bridge_step = float(st.last_tier - tier)  # +1 = promoted, -1 = relegated
            st.elo -= self.tier_gap_elo * bridge_step
            st.att -= self.bridge_golo * bridge_step
            st.dfc -= self.bridge_golo * bridge_step
            st.sigma = min(160.0, math.sqrt(st.sigma ** 2 + (25.0 * bridge_step) ** 2))
        days = max(0, date_ord - st.last_date_ord)
        factor = self.decay_daily ** min(days, 3650)
        st.att *= factor
        st.dfc *= factor
        if days > 0:
            st.sigma = min(140.0, math.sqrt(st.sigma ** 2 + (self.sigma_process ** 2) * (days / 30.0)))
        return st, bridge_step, factor

    def process(self, matches: pd.DataFrame) -> dict[str, pd.DataFrame]:
        df = matches.reset_index(drop=True)
        n = len(df)
        float_cols = [
            "prior_elo_home", "prior_elo_away", "prior_delta", "sigma_home", "sigma_away",
            "dynamic_hfa_elo", "dynamic_hfa_goals", "elo_home_prob", "elo_draw_prob", "elo_away_prob",
            "golo_att_home", "golo_def_home", "golo_att_away", "golo_def_away",
            "golo_lambda_home", "golo_lambda_away", "golo_expected_score_home",
            "game_delta", "post_elo_home", "post_elo_away", "post_delta", "bridge_home_step", "bridge_away_step",
        ]
        cols = {k: np.zeros(n, dtype=float) for k in float_cols}
        hist_rows: list[tuple] = []

        team_ids_h = df["home_team_id"].to_numpy()
        team_ids_a = df["away_team_id"].to_numpy()
        date_ords = df["date"].values.astype("datetime64[D]").astype(int).tolist()
        tiers = df["tier"].to_numpy()
        seasons = df["season_start_year"].to_numpy()
        leagues = df["league_code"].to_numpy()
        countries = df["country"].to_numpy()
        continents = df["continent"].to_numpy()
        names_h = df["home_team"].to_numpy()
        names_a = df["away_team"].to_numpy()
        fthg = df["fthg"].to_numpy()
        ftag = df["ftag"].to_numpy()
        match_ids = df["match_id"].to_numpy()
        season_labels = df["season_label"].to_numpy()
        dates = df["date"].to_numpy()

        for i in range(n):
            lc = leagues[i]
            lg = self._league(lc)
            d_ord = date_ords[i]
            sh, bh, _ = self._get_team(team_ids_h[i], int(tiers[i]), int(seasons[i]), lc, d_ord, names_h[i], countries[i], continents[i])
            sa, ba, _ = self._get_team(team_ids_a[i], int(tiers[i]), int(seasons[i]), lc, d_ord, names_a[i], countries[i], continents[i])

            elo_h_pre, elo_a_pre = sh.elo, sa.elo
            sigma_h_pre, sigma_a_pre = sh.sigma, sa.sigma
            hfa_goal = lg["hfa_goal"]
            hfa_elo = self.elo_per_goal * hfa_goal
            prior_delta = elo_h_pre - elo_a_pre
            dr = prior_delta + hfa_elo
            e_home = 1.0 / (1.0 + 10.0 ** (-dr / 400.0))
            p_h, p_d, p_a = elo_to_1x2(dr)

            mu = lg["mu"]
            lam_h = math.exp(min(3.2, max(-3.2, mu + hfa_goal + sh.att - sa.dfc)))
            lam_a = math.exp(min(3.2, max(-3.2, mu + sa.att - sh.dfc)))
            att_h_pre, def_h_pre = sh.att, sh.dfc
            att_a_pre, def_a_pre = sa.att, sa.dfc

            cols["prior_elo_home"][i] = elo_h_pre
            cols["prior_elo_away"][i] = elo_a_pre
            cols["prior_delta"][i] = prior_delta
            cols["sigma_home"][i] = sigma_h_pre
            cols["sigma_away"][i] = sigma_a_pre
            cols["dynamic_hfa_elo"][i] = hfa_elo
            cols["dynamic_hfa_goals"][i] = hfa_goal
            cols["elo_home_prob"][i] = p_h
            cols["elo_draw_prob"][i] = p_d
            cols["elo_away_prob"][i] = p_a
            cols["golo_att_home"][i] = att_h_pre
            cols["golo_def_home"][i] = def_h_pre
            cols["golo_att_away"][i] = att_a_pre
            cols["golo_def_away"][i] = def_a_pre
            cols["golo_lambda_home"][i] = lam_h
            cols["golo_lambda_away"][i] = lam_a
            cols["bridge_home_step"][i] = bh
            cols["bridge_away_step"][i] = ba

            # ---- outcome & Elo update ----
            x = float(fthg[i])
            y = float(ftag[i])
            w = 1.0 if x > y else (0.5 if x == y else 0.0)
            gd = abs(x - y)
            if gd <= 1:
                g = 1.0
            elif gd == 2:
                g = 1.5
            else:
                g = min(2.2, (11.0 + gd) / 8.0)
            delta = self.k_base * g * (w - e_home)
            sh.elo = elo_h_pre + delta
            sa.elo = elo_a_pre - delta
            obs = 170.0
            sh.sigma = max(self.sigma_min, math.sqrt((sigma_h_pre ** 2 * obs ** 2) / (sigma_h_pre ** 2 + obs ** 2)))
            sa.sigma = max(self.sigma_min, math.sqrt((sigma_a_pre ** 2 * obs ** 2) / (sigma_a_pre ** 2 + obs ** 2)))

            # ---- Golo Poisson gradient update ----
            eh = x - lam_h
            ea = y - lam_a
            sh.att = att_h_pre + self.eta * eh
            sa.dfc = def_a_pre - self.eta * eh
            sa.att = att_a_pre + self.eta * ea
            sh.dfc = def_h_pre - self.eta * ea

            # ---- league dynamics ----
            lg["hfa_goal"] = (1 - self.alpha_hfa) * lg["hfa_goal"] + self.alpha_hfa * (x - y)
            lg["mu"] = (1 - self.alpha_mu) * lg["mu"] + self.alpha_mu * math.log(max(0.3, (x + y) / 2.0 + 0.15))
            home_pts = 3.0 if w == 1.0 else (1.0 if w == 0.5 else 0.0)
            lg["home_pts_share"] = (1 - self.alpha_pts) * lg["home_pts_share"] + self.alpha_pts * (home_pts / 3.0)
            lg["home_win"] = (1 - self.alpha_home_win) * lg["home_win"] + self.alpha_home_win * (1.0 if w == 1.0 else 0.0)
            lg["n"] += 1

            sh.last_date_ord = d_ord
            sa.last_date_ord = d_ord
            sh.last_tier = int(tiers[i])
            sa.last_tier = int(tiers[i])
            sh.last_season = int(seasons[i])
            sa.last_season = int(seasons[i])
            sh.last_league = lc
            sa.last_league = lc
            sh.n_matches += 1
            sa.n_matches += 1
            sh.team_name, sa.team_name = names_h[i], names_a[i]

            cols["game_delta"][i] = delta
            cols["post_elo_home"][i] = sh.elo
            cols["post_elo_away"][i] = sa.elo
            cols["post_delta"][i] = sh.elo - sa.elo

            hist_rows.append((match_ids[i], dates[i], lc, season_labels[i], int(seasons[i]), team_ids_h[i], names_h[i], "H",
                              elo_h_pre, sh.elo, elo_a_pre, sigma_h_pre, sh.sigma, att_h_pre, sh.att, def_h_pre, sh.dfc,
                              lam_h, lam_a, w, bh))
            hist_rows.append((match_ids[i], dates[i], lc, season_labels[i], int(seasons[i]), team_ids_a[i], names_a[i], "A",
                              elo_a_pre, sa.elo, elo_h_pre, sigma_a_pre, sa.sigma, att_a_pre, sa.att, def_a_pre, sa.dfc,
                              lam_a, lam_h, 1.0 - w, ba))

        out = pd.DataFrame({"match_id": match_ids})
        for k in float_cols:
            out[k] = cols[k]
        g = poisson_1x2(out["golo_lambda_home"].to_numpy(), out["golo_lambda_away"].to_numpy())
        out["golo_home_prob"] = g[:, 0]
        out["golo_draw_prob"] = g[:, 1]
        out["golo_away_prob"] = g[:, 2]
        out["golo_expected_score_home"] = g[:, 0] + 0.5 * g[:, 1]

        hist = pd.DataFrame(hist_rows, columns=[
            "match_id", "date", "league_code", "season_label", "season_start_year", "team_id", "team_name", "side",
            "elo_pre", "elo_post", "elo_opponent_pre", "sigma_pre", "sigma_post",
            "golo_att_pre", "golo_att_post", "golo_def_pre", "golo_def_post",
            "golo_lambda_for", "golo_lambda_against", "points_share", "bridge_step",
        ])
        history = hist.merge(df[["match_id", "ftr"]], on="match_id", how="left")
        latest = self._build_latest(history, df)
        hfa_history = self._league_hfa_table(df, out)
        hfa_latest = self._league_latest_table(hfa_history)
        return {"match_diag": out, "history": history, "latest": latest, "hfa_history": hfa_history, "hfa_latest": hfa_latest}

    @staticmethod
    def _build_latest(hist: pd.DataFrame, df: pd.DataFrame) -> pd.DataFrame:
        idx = hist.reset_index().groupby("team_id")["index"].max()
        latest = hist.loc[idx.values].copy()
        latest = latest.rename(columns={
            "elo_post": "elo", "golo_att_post": "golo_att", "golo_def_post": "golo_def", "sigma_post": "sigma",
            "league_code": "last_league", "season_label": "last_season",
        })
        latest["golo_net"] = latest["golo_att"] + latest["golo_def"]
        counts = hist.groupby("team_id").size().rename("n_matches")
        latest = latest.drop(columns=[c for c in ["n_matches"] if c in latest.columns]).merge(counts, on="team_id", how="left")
        latest = latest.sort_values(["elo", "team_id"], ascending=[False, True]).reset_index(drop=True)
        latest["world_rank"] = np.arange(1, len(latest) + 1)
        meta = df[["home_team_id", "country", "continent"]].drop_duplicates("home_team_id").rename(columns={"home_team_id": "team_id"})
        latest = latest.merge(meta, on="team_id", how="left")
        keep = ["world_rank", "team_id", "team_name", "country", "continent", "last_league", "last_season", "date", "n_matches",
                "elo", "sigma", "golo_att", "golo_def", "golo_net"]
        return latest[keep].reset_index(drop=True)

    @staticmethod
    def _league_hfa_table(df: pd.DataFrame, out: pd.DataFrame) -> pd.DataFrame:
        diag = out.set_index("match_id").reindex(df["match_id"])
        d = df[["match_id", "league_code", "country", "continent", "season_label", "season_start_year"]].copy()
        d["fthg_"] = df["fthg"].to_numpy()
        d["ftag_"] = df["ftag"].to_numpy()
        d["dynamic_hfa_goals"] = diag["dynamic_hfa_goals"].to_numpy()
        d["dynamic_hfa_elo"] = diag["dynamic_hfa_elo"].to_numpy()
        d["home_win"] = (d["fthg_"] > d["ftag_"]).astype(float)
        d["draw"] = (d["fthg_"] == d["ftag_"]).astype(float)
        d["away_win"] = (d["fthg_"] < d["ftag_"]).astype(float)
        d["gd_home"] = d["fthg_"] - d["ftag_"]
        d["home_pts"] = np.where(d["fthg_"] > d["ftag_"], 3.0, np.where(d["fthg_"] == d["ftag_"], 1.0, 0.0))
        d["away_pts"] = np.where(d["ftag_"] > d["fthg_"], 3.0, np.where(d["fthg_"] == d["ftag_"], 1.0, 0.0))
        g = d.groupby(["league_code", "country", "continent", "season_label", "season_start_year"], as_index=False).agg(
            n_matches=("match_id", "size"),
            home_win_pct=("home_win", "mean"),
            draw_pct=("draw", "mean"),
            away_win_pct=("away_win", "mean"),
            avg_home_goals=("fthg_", "mean"),
            avg_away_goals=("ftag_", "mean"),
            avg_goal_diff=("gd_home", "mean"),
            dynamic_hfa_goals=("dynamic_hfa_goals", "mean"),
            dynamic_hfa_elo=("dynamic_hfa_elo", "mean"),
            home_points_per_match=("home_pts", "mean"),
            away_points_per_match=("away_pts", "mean"),
        )
        g["home_points_share"] = g["home_points_per_match"] / (g["home_points_per_match"] + g["away_points_per_match"])
        g["hfa_points_share_gap"] = g["home_points_share"] - 0.5
        return g.sort_values(["season_start_year", "league_code"]).reset_index(drop=True)

    @staticmethod
    def _league_latest_table(hfa_history: pd.DataFrame) -> pd.DataFrame:
        last = hfa_history.sort_values(["season_start_year", "league_code"]).groupby("league_code").tail(1).copy()
        last = last.rename(columns={
            "season_label": "latest_season", "dynamic_hfa_goals": "hfa_goals_latest",
            "dynamic_hfa_elo": "hfa_elo_latest", "home_points_share": "home_points_share_latest",
            "home_win_pct": "home_win_pct_latest", "draw_pct": "draw_pct_latest",
            "away_win_pct": "away_win_pct_latest", "avg_goal_diff": "avg_goal_diff_latest",
        })
        return last.sort_values("hfa_goals_latest", ascending=False).reset_index(drop=True)
