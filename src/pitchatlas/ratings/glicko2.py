"""Bayesian Glicko-2 rating engine (Glickman 2013 / Glickman & Hennessy 1995).

Each club carries a rating ``r``, rating deviation ``rd`` and volatility ``sigma``.  A
single match is treated as a rating period for the two participants; inactivity inflates
``rd`` deterministically.  Volatility is solved with the standard Illinois / regula-falsi
iteration.  Match diagnostics include pre/post ratings, RD, volatility and a 1X2 mapping.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

SCALE = 173.7178


def _g(phi: float) -> float:
    return 1.0 / math.sqrt(1.0 + 3.0 * phi * phi / (math.pi * math.pi))


def _new_volatility(phi: float, sigma: float, v: float, delta: float, tau: float) -> float:
    a = math.log(sigma * sigma)

    def f(x: float) -> float:
        ex = math.exp(x)
        denom = 2.0 * (phi * phi + v + ex) ** 2
        return ex * (delta * delta - phi * phi - v - ex) / denom - (x - a) / (tau * tau)

    A = a
    if delta * delta > phi * phi + v:
        B = math.log(delta * delta - phi * phi - v)
    else:
        B = a - tau
        it = 0
        while f(B) < 0.0 and it < 100:
            B -= tau
            it += 1
    fA, fB = f(A), f(B)
    it = 0
    while abs(B - A) > 1e-6 and it < 100:
        C = A + (A - B) * fA / (fB - fA) if fB != fA else 0.5 * (A + B)
        fC = f(C)
        if fC * fB <= 0.0:
            A, fA = B, fB
            B, fB = C, fC
        else:
            fA = fA / 2.0
            B, fB = C, fC
        it += 1
    return math.exp(A / 2.0)


def glicko2_update(r: float, rd: float, vol: float, opp_r: float, opp_rd: float, score: float, tau: float) -> tuple[float, float, float]:
    """Single-opponent Glicko-2 update. Returns (new_r, new_rd, new_vol)."""
    mu = (r - 1500.0) / SCALE
    phi = rd / SCALE
    mu_j = (opp_r - 1500.0) / SCALE
    phi_j = opp_rd / SCALE
    g = _g(phi_j)
    e = 1.0 / (1.0 + math.exp(-g * (mu - mu_j)))
    v = 1.0 / (g * g * e * (1.0 - e))
    delta = v * g * (score - e)
    new_vol = _new_volatility(phi, vol, v, delta, tau)
    phi_star = math.sqrt(phi * phi + new_vol * new_vol)
    new_phi = 1.0 / math.sqrt(1.0 / (phi_star * phi_star) + 1.0 / v)
    new_mu = mu + new_phi * new_phi * g * (score - e)
    return SCALE * new_mu + 1500.0, SCALE * new_phi, new_vol


def _expected_score(r: float, opp_r: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-(r - opp_r) / 400.0))


class Glicko2Engine:
    """Sequential Glicko-2 pass over chronologically sorted matches."""

    def __init__(self, ratings_cfg: dict | None = None):
        g = (ratings_cfg or {}).get("glicko2", {})
        self.initial_rating = float(g.get("initial_rating", 1500.0))
        self.initial_rd = float(g.get("initial_rd", 250.0))
        self.initial_vol = float(g.get("initial_volatility", 0.06))
        self.tau = float(g.get("tau", 0.5))
        self.rd_inflation_per_day = 0.5
        self.rd_max = 350.0
        self.teams: dict[str, list[float]] = {}

    def _get(self, team_id: str) -> list[float]:
        st = self.teams.get(team_id)
        if st is None:
            st = [self.initial_rating, self.initial_rd, self.initial_vol, -1.0]
            self.teams[team_id] = st
        return st

    def process(self, matches: pd.DataFrame) -> dict[str, pd.DataFrame]:
        df = matches.reset_index(drop=True)
        n = len(df)
        keys = [
            "glicko_home_pre", "glicko_away_pre", "glicko_rd_home_pre", "glicko_rd_away_pre",
            "glicko_vol_home_pre", "glicko_vol_away_pre", "glicko_home_post", "glicko_away_post",
            "glicko_rd_home_post", "glicko_rd_away_post", "glicko_vol_home_post", "glicko_vol_away_post",
            "glicko_expected_home", "glicko_home_prob", "glicko_draw_prob", "glicko_away_prob",
        ]
        cols = {k: np.zeros(n, dtype=float) for k in keys}
        hist_rows: list[tuple] = []

        tids_h = df["home_team_id"].to_numpy()
        tids_a = df["away_team_id"].to_numpy()
        dates = df["date"].values.astype("datetime64[D]").astype(int).tolist()
        fthg = df["fthg"].to_numpy()
        ftag = df["ftag"].to_numpy()
        mids = df["match_id"].to_numpy()
        lcs = df["league_code"].to_numpy()
        names_h = df["home_team"].to_numpy()
        names_a = df["away_team"].to_numpy()
        dts = df["date"].to_numpy()

        for i in range(n):
            sh = self._get(tids_h[i])
            sa = self._get(tids_a[i])
            d_ord = dates[i]

            def inflate(st: list[float], ref_day: int) -> tuple[float, float]:
                rd_pre = st[1]
                if st[3] >= 0 and ref_day > st[3]:
                    days = ref_day - st[3]
                    rd_pre = min(self.rd_max, math.sqrt(rd_pre * rd_pre + (self.rd_inflation_per_day * days) ** 2))
                return st[0], rd_pre

            r_h_pre, rd_h_pre = inflate(sh, d_ord)
            r_a_pre, rd_a_pre = inflate(sa, d_ord)
            vol_h_pre, vol_a_pre = sh[2], sa[2]
            e_home = _expected_score(r_h_pre, r_a_pre)
            x, y = float(fthg[i]), float(ftag[i])
            s_home = 1.0 if x > y else (0.5 if x == y else 0.0)

            r_h_post, rd_h_post, vol_h_post = glicko2_update(r_h_pre, rd_h_pre, vol_h_pre, r_a_pre, rd_a_pre, s_home, self.tau)
            r_a_post, rd_a_post, vol_a_post = glicko2_update(r_a_pre, rd_a_pre, vol_a_pre, r_h_pre, rd_h_pre, 1.0 - s_home, self.tau)

            sh[:] = [r_h_post, rd_h_post, vol_h_post, float(d_ord)]
            sa[:] = [r_a_post, rd_a_post, vol_a_post, float(d_ord)]

            cols["glicko_home_pre"][i], cols["glicko_away_pre"][i] = r_h_pre, r_a_pre
            cols["glicko_rd_home_pre"][i], cols["glicko_rd_away_pre"][i] = rd_h_pre, rd_a_pre
            cols["glicko_vol_home_pre"][i], cols["glicko_vol_away_pre"][i] = vol_h_pre, vol_a_pre
            cols["glicko_home_post"][i], cols["glicko_away_post"][i] = r_h_post, r_a_post
            cols["glicko_rd_home_post"][i], cols["glicko_rd_away_post"][i] = rd_h_post, rd_a_post
            cols["glicko_vol_home_post"][i], cols["glicko_vol_away_post"][i] = vol_h_post, vol_a_post
            cols["glicko_expected_home"][i] = e_home
            # 1X2 mapping: convert expected win-share to equivalent Elo difference
            e_clip = min(max(e_home, 0.01), 0.99)
            dr_eq = 400.0 * math.log10(e_clip / (1.0 - e_clip))
            p_d = 0.28 * math.exp(-((dr_eq / 280.0) ** 2))
            p_h = max(e_clip - 0.5 * p_d, 0.005)
            p_a = max(1.0 - e_clip - 0.5 * p_d, 0.005)
            p_d = max(1.0 - p_h - p_a, 0.01)
            tot = p_h + p_d + p_a
            cols["glicko_home_prob"][i], cols["glicko_draw_prob"][i], cols["glicko_away_prob"][i] = p_h / tot, p_d / tot, p_a / tot

            hist_rows.append((mids[i], dts[i], lcs[i], tids_h[i], names_h[i], "H", r_h_pre, r_h_post, rd_h_pre, rd_h_post, vol_h_post))
            hist_rows.append((mids[i], dts[i], lcs[i], tids_a[i], names_a[i], "A", r_a_pre, r_a_post, rd_a_pre, rd_a_post, vol_a_post))

        diag = pd.DataFrame({"match_id": mids})
        for k in keys:
            diag[k] = cols[k]
        hist = pd.DataFrame(hist_rows, columns=[
            "match_id", "date", "league_code", "team_id", "team_name", "side",
            "glicko_pre", "glicko_post", "glicko_rd_pre", "glicko_rd_post", "glicko_vol_post",
        ])
        idx = hist.reset_index().groupby("team_id")["index"].max().values
        latest = hist.loc[idx].rename(columns={
            "glicko_post": "glicko", "glicko_rd_post": "glicko_rd", "glicko_vol_post": "glicko_vol", "league_code": "last_league",
        })[["team_id", "team_name", "last_league", "date", "glicko", "glicko_rd", "glicko_vol"]].copy()
        latest = latest.sort_values("glicko", ascending=False).reset_index(drop=True)
        latest["glicko_rank"] = np.arange(1, len(latest) + 1)
        return {"match_diag": diag, "history": hist, "latest": latest}
