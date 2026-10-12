"""Pi-Ratings with separate home and away strength (Constantinou & Fenton, 2013 adaptation).

Each club owns two latent strengths: ``pi_home`` (strength when hosting) and ``pi_away``
(strength when travelling).  Ratings live in log-strength space and are updated by a
Bradley-Terry / logistic gradient on the match points-share outcome:

    p_home = sigmoid(pi_home[home] - pi_away[away])
    pi_home[home] += lambda * (s - p_home)
    pi_away[away] -= lambda * (s - p_home),      s in {1, 0.5, 0}

with lazy exponential decay towards zero between appearances.  The resulting win-share is
mapped to 1X2 probabilities with the shared draw model.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


class PiRatingsEngine:
    def __init__(self, ratings_cfg: dict | None = None):
        p = (ratings_cfg or {}).get("pi_ratings", {})
        self.lr = float(p.get("learning_rate", 0.12))
        self.decay_daily = float(p.get("decay", 0.9995))
        self.initial = 0.0

    def process(self, matches: pd.DataFrame) -> dict[str, pd.DataFrame]:
        df = matches.reset_index(drop=True)
        n = len(df)
        keys = [
            "pi_home_strength_pre", "pi_away_strength_pre", "pi_expected_share_home",
            "pi_home_strength_post_home", "pi_home_strength_post_away",
            "pi_away_strength_post_home", "pi_away_strength_post_away",
            "pi_home_prob", "pi_draw_prob", "pi_away_prob",
        ]
        cols = {k: np.zeros(n, dtype=float) for k in keys}
        hist: dict[str, list] = {k: [] for k in [
            "match_id", "date", "league_code", "team_id", "team_name", "side",
            "pi_home_pre", "pi_home_post", "pi_away_pre", "pi_away_post", "pi_share_for", "team_points_share",
        ]}
        teams: dict[str, list[float]] = {}

        def get(tid: str, d_ord: int) -> list[float]:
            st = teams.get(tid)
            if st is None:
                st = [self.initial, self.initial, float(d_ord)]
                teams[tid] = st
            days = max(0.0, d_ord - st[2])
            if days > 0:
                f = self.decay_daily ** days
                st[0] *= f
                st[1] *= f
                st[2] = float(d_ord)
            return st

        tids_h = df["home_team_id"].to_numpy()
        tids_a = df["away_team_id"].to_numpy()
        date_ords = df["date"].values.astype("datetime64[D]").astype(int).tolist()
        fthg = df["fthg"].to_numpy()
        ftag = df["ftag"].to_numpy()
        mids = df["match_id"].to_numpy()
        dts = df["date"].to_numpy()
        lcs = df["league_code"].to_numpy()
        names_h = df["home_team"].to_numpy()
        names_a = df["away_team"].to_numpy()

        for i in range(n):
            d_ord = date_ords[i]
            sh = get(tids_h[i], d_ord)
            sa = get(tids_a[i], d_ord)
            hh_pre, ha_pre = sh[0], sh[1]
            ah_pre, aa_pre = sa[0], sa[1]
            p_home = _sigmoid(hh_pre - aa_pre)
            x, y = float(fthg[i]), float(ftag[i])
            s = 1.0 if x > y else (0.5 if x == y else 0.0)
            err = s - p_home

            cols["pi_home_strength_pre"][i] = hh_pre
            cols["pi_away_strength_pre"][i] = aa_pre
            cols["pi_expected_share_home"][i] = p_home

            sh[0] = hh_pre + self.lr * err
            sa[1] = aa_pre - self.lr * err

            cols["pi_home_strength_post_home"][i] = sh[0]
            cols["pi_home_strength_post_away"][i] = sa[0]
            cols["pi_away_strength_post_home"][i] = sh[1]
            cols["pi_away_strength_post_away"][i] = sa[1]

            e_clip = min(max(p_home, 0.01), 0.99)
            dr_eq = 400.0 * math.log10(e_clip / (1.0 - e_clip))
            p_d = 0.28 * math.exp(-((dr_eq / 280.0) ** 2))
            p_h = max(e_clip - 0.5 * p_d, 0.005)
            p_a = max(1.0 - e_clip - 0.5 * p_d, 0.005)
            p_d = max(1.0 - p_h - p_a, 0.01)
            tot = p_h + p_d + p_a
            cols["pi_home_prob"][i], cols["pi_draw_prob"][i], cols["pi_away_prob"][i] = p_h / tot, p_d / tot, p_a / tot

            # ---- history (one row per team-match with that team's own home/away ratings) ----
            hist["match_id"] += [mids[i], mids[i]]
            hist["date"] += [dts[i], dts[i]]
            hist["league_code"] += [lcs[i], lcs[i]]
            hist["team_id"] += [tids_h[i], tids_a[i]]
            hist["team_name"] += [names_h[i], names_a[i]]
            hist["side"] += ["H", "A"]
            hist["pi_home_pre"] += [hh_pre, ah_pre]
            hist["pi_home_post"] += [sh[0], sa[0]]
            hist["pi_away_pre"] += [ha_pre, aa_pre]
            hist["pi_away_post"] += [sh[1], sa[1]]
            hist["pi_share_for"] += [p_home, 1.0 - p_home]
            hist["team_points_share"] += [s, 1.0 - s]

        diag = pd.DataFrame({"match_id": mids})
        for k in keys:
            diag[k] = cols[k]
        history = pd.DataFrame(hist)
        history["pi_overall_post"] = 0.5 * (history["pi_home_post"] + history["pi_away_post"])
        idx = history.reset_index().groupby("team_id")["index"].max().values
        latest = history.loc[idx].rename(columns={"league_code": "last_league"}).copy()
        latest = latest[["team_id", "team_name", "last_league", "date", "pi_home_post", "pi_away_post", "pi_overall_post"]].rename(
            columns={"pi_home_post": "pi_home", "pi_away_post": "pi_away"})
        latest = latest.sort_values("pi_overall_post", ascending=False).reset_index(drop=True)
        latest["pi_rank"] = np.arange(1, len(latest) + 1)
        return {"match_diag": diag, "history": history, "latest": latest}
