"""Vectorised Monte Carlo season twin (10,000 simulations per league-season).

Given a current league table state and a list of remaining fixtures with goal expectations
(home/away lambdas), the twin samples all remaining scorelines with one NumPy Poisson draw,
accumulates points / goals via matrix products and ranks all simulated final tables at once.
Common random numbers can be reused for conditional "at-stake" probability queries.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class FixtureSet:
    home_idx: np.ndarray
    away_idx: np.ndarray
    lam_home: np.ndarray
    lam_away: np.ndarray
    teams: list[str]
    match_ids: list[str] = field(default_factory=list)
    meta: pd.DataFrame | None = None

    def __len__(self) -> int:
        return len(self.home_idx)


def _one_hot(idx: np.ndarray, n_teams: int) -> np.ndarray:
    M = np.zeros((len(idx), n_teams), dtype=np.float32)
    M[np.arange(len(idx)), idx] = 1.0
    return M


def _points_from_scores(gh: np.ndarray, ga: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    hp = np.where(gh > ga, 3.0, np.where(gh == ga, 1.0, 0.0)).astype(np.float32)
    ap = np.where(ga > gh, 3.0, np.where(gh == ga, 1.0, 0.0)).astype(np.float32)
    return hp, ap


def sample_scores(fx: FixtureSet, n_sims: int, seed: int = 20261225) -> tuple[np.ndarray, np.ndarray]:
    """Single vectorised Poisson draw for every (simulation, fixture)."""
    rng = np.random.default_rng(seed)
    gh = rng.poisson(np.clip(fx.lam_home, 0.01, 8.0), size=(n_sims, len(fx))).astype(np.int16)
    ga = rng.poisson(np.clip(fx.lam_away, 0.01, 8.0), size=(n_sims, len(fx))).astype(np.int16)
    return gh, ga


class TwinCore:
    """Holds sampled scorelines and base table state; answers objective queries.

    ``objectives(override=(fixture_pos, outcome))`` re-ranks the simulated season with that
    single fixture forced to a representative outcome (0=home win 2-1, 1=draw 1-1,
    2=away win 1-2) while keeping every other sampled scoreline fixed (common random numbers).
    """

    def __init__(self, teams: list[str], base_points: np.ndarray, base_gf: np.ndarray, base_ga: np.ndarray,
                 fx: FixtureSet, gh: np.ndarray, ga: np.ndarray, top_k: int = 4, top_k_alt: int = 5,
                 n_releg: int | None = None, n_sims: int | None = None):
        self.teams = list(teams)
        self.T = len(teams)
        self.fx = fx
        self.gh = gh
        self.ga = ga
        self.n_sims = int(gh.shape[0]) if n_sims is None else int(n_sims)
        self.top_k = min(int(top_k), self.T)
        self.top_k_alt = min(int(top_k_alt), self.T)
        self.n_releg = int(n_releg) if n_releg is not None else (3 if self.T >= 18 else 2)
        self.base_points = np.asarray(base_points, dtype=np.float32)
        self.base_gf = np.asarray(base_gf, dtype=np.float32)
        self.base_ga = np.asarray(base_ga, dtype=np.float32)
        self.H = _one_hot(fx.home_idx, self.T)
        self.A = _one_hot(fx.away_idx, self.T)
        hp, ap = _points_from_scores(gh, ga)
        self.hpts, self.apts = hp, ap
        self.pts = self.base_points[None, :] + hp @ self.H + ap @ self.A
        self.gf = self.base_gf[None, :] + gh.astype(np.float32) @ self.H + ga.astype(np.float32) @ self.A
        self.ga_tot = self.base_ga[None, :] + ga.astype(np.float32) @ self.H + gh.astype(np.float32) @ self.A
        self.gd = self.gf - self.ga_tot
        self._tiebreak = ((self.T - np.arange(self.T)) * 1e-3).astype(np.float64)[None, :]

    def _rank(self, pts: np.ndarray, gf: np.ndarray, ga_tot: np.ndarray) -> np.ndarray:
        key = pts.astype(np.float64) * 1e6 + (gf.astype(np.float64) - ga_tot.astype(np.float64) + 500.0) * 1e3 + gf.astype(np.float64) + self._tiebreak
        order = np.argsort(-key, axis=1, kind="stable")
        pos = np.empty_like(order)
        np.put_along_axis(pos, order, np.broadcast_to(np.arange(1, self.T + 1, dtype=order.dtype), order.shape), axis=1)
        return pos

    def positions(self, override: tuple[int, int] | None = None) -> np.ndarray:
        if override is None:
            return self._rank(self.pts, self.gf, self.ga_tot)
        m, code = override
        pts = self.pts.copy()
        gf = self.gf.copy()
        ga_tot = self.ga_tot.copy()
        h = int(self.fx.home_idx[m])
        a = int(self.fx.away_idx[m])
        c_hp, c_ap, c_hgf, c_hga = [(3.0, 0.0, 2.0, 1.0), (1.0, 1.0, 1.0, 1.0), (0.0, 3.0, 1.0, 2.0)][code]
        pts[:, h] += np.float32(c_hp) - self.hpts[:, m]
        pts[:, a] += np.float32(c_ap) - self.apts[:, m]
        gf[:, h] += np.float32(c_hgf) - self.gh[:, m].astype(np.float32)
        ga_tot[:, h] += np.float32(c_hga) - self.ga[:, m].astype(np.float32)
        gf[:, a] += np.float32(c_hga) - self.ga[:, m].astype(np.float32)
        ga_tot[:, a] += np.float32(c_hgf) - self.gh[:, m].astype(np.float32)
        return self._rank(pts, gf, ga_tot)

    def summarize_positions(self, pos: np.ndarray) -> tuple[dict[str, np.ndarray], pd.DataFrame]:
        T = self.T
        obj = {
            "title": (pos == 1).mean(axis=0),
            "top_k": (pos <= self.top_k).mean(axis=0),
            "top_k_alt": (pos <= self.top_k_alt).mean(axis=0),
            "top_half": (pos <= int(np.ceil(T / 2))).mean(axis=0),
            "relegation": (pos > T - self.n_releg).mean(axis=0),
        }
        pos_dist = np.zeros((T, T), dtype=float)
        for t in range(T):
            pos_dist[t] = np.bincount(pos[:, t], minlength=T + 1)[1:] / self.n_sims
        return obj, pd.DataFrame(pos_dist, index=self.teams, columns=np.arange(1, T + 1))

    def objectives(self, override: tuple[int, int] | None = None) -> dict[str, np.ndarray]:
        """Objective probabilities only (no position-distribution table); fast path for overrides."""
        pos = self.positions(override)
        T = self.T
        return {
            "title": (pos == 1).mean(axis=0),
            "top_k": (pos <= self.top_k).mean(axis=0),
            "top_k_alt": (pos <= self.top_k_alt).mean(axis=0),
            "top_half": (pos <= int(np.ceil(T / 2))).mean(axis=0),
            "relegation": (pos > T - self.n_releg).mean(axis=0),
        }


@dataclass
class SeasonTwinResult:
    teams: list[str]
    n_sims: int
    top_k: int
    top_k_alt: int
    n_releg: int
    objectives: pd.DataFrame
    position_distribution: pd.DataFrame
    points_mean: np.ndarray
    points_sd: np.ndarray
    gd_mean: np.ndarray


def build_core(teams: list[str], base_points, base_gf, base_ga, fx: FixtureSet, n_sims: int, seed: int,
               top_k: int = 4, top_k_alt: int = 5, n_releg: int | None = None) -> TwinCore:
    gh, ga = sample_scores(fx, n_sims, seed=seed)
    return TwinCore(teams, base_points, base_gf, base_ga, fx, gh, ga, top_k=top_k, top_k_alt=top_k_alt, n_releg=n_releg)


def simulate_season(teams: list[str], base_points, base_gf, base_ga, fx: FixtureSet, n_sims: int = 10000,
                    seed: int = 20261225, top_k: int = 4, top_k_alt: int = 5, n_releg: int | None = None) -> SeasonTwinResult:
    core = build_core(teams, base_points, base_gf, base_ga, fx, n_sims, seed, top_k=top_k, top_k_alt=top_k_alt, n_releg=n_releg)
    if len(fx) == 0:
        pos = core.positions()
    else:
        pos = core.positions()
    obj, pos_dist = core.summarize_positions(pos)
    pts = core.pts
    gd = core.gd
    df = pd.DataFrame({
        "team": teams,
        "title_prob": obj["title"],
        "top_k_prob": obj["top_k"],
        "top_k_alt_prob": obj["top_k_alt"],
        "top_half_prob": obj["top_half"],
        "relegation_prob": obj["relegation"],
        "expected_points": pts.mean(axis=0),
        "points_sd": pts.std(axis=0),
        "expected_gd": gd.mean(axis=0),
        "expected_rank": pos.mean(axis=0),
        "base_points": core.base_points,
        "base_gd": core.base_gf - core.base_ga,
        "n_sims": n_sims,
    })
    # deterministic final table ordering by expected rank then title prob
    df = df.sort_values(["expected_rank", "expected_points"], ascending=[True, False]).reset_index(drop=True)
    df["projected_rank"] = np.arange(1, len(df) + 1)
    return SeasonTwinResult(
        teams=teams, n_sims=n_sims, top_k=core.top_k, top_k_alt=core.top_k_alt, n_releg=core.n_releg,
        objectives=df, position_distribution=pos_dist, points_mean=pts.mean(axis=0), points_sd=pts.std(axis=0),
        gd_mean=gd.mean(axis=0),
    )


def at_stake_rows(core: TwinCore, league_code: str, season_label: str, as_of_date: str, n_sims: int,
                  objectives: tuple[str, ...] = ("title", "top_k", "top_k_alt", "relegation")) -> pd.DataFrame:
    """At-stake leverage for every remaining fixture: |P(obj | win) - P(obj | loss)| for both clubs."""
    fx = core.fx
    base = core.objectives(None)
    rows = []
    for m in range(len(fx)):
        h = int(fx.home_idx[m])
        a = int(fx.away_idx[m])
        O_H = core.objectives((m, 0))  # home win 2-1
        O_D = core.objectives((m, 1))  # draw 1-1
        O_A = core.objectives((m, 2))  # away win 1-2
        mid = fx.match_ids[m] if m < len(fx.match_ids) else f"{league_code}_{season_label}_R{m:04d}"
        for side, team_idx, opp_idx, side_win_obj, side_loss_obj in [
            ("home", h, a, O_H, O_A), ("away", a, h, O_A, O_H)
        ]:
            for obj in objectives:
                p_win = float(side_win_obj[obj][team_idx])
                p_draw = float(O_D[obj][team_idx])
                p_loss = float(side_loss_obj[obj][team_idx])
                rows.append({
                    "league_code": league_code, "season_label": season_label, "as_of_date": as_of_date,
                    "match_id": mid, "home_team": fx.teams[h], "away_team": fx.teams[a],
                    "side": side, "team": fx.teams[team_idx], "opponent": fx.teams[opp_idx], "objective": obj,
                    "p_objective_unconditional": float(base[obj][team_idx]),
                    "p_obj_if_win": p_win, "p_obj_if_draw": p_draw, "p_obj_if_loss": p_loss,
                    "leverage": abs(p_win - p_loss),
                    "leverage_draw_abs": abs(p_draw - 0.5 * (p_win + p_loss)),
                    "n_sims": int(n_sims),
                })
    return pd.DataFrame(rows)
