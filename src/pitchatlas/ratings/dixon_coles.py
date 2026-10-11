"""Time-decayed Dixon-Coles (1997) bivariate Poisson model with exact scoreline matrices.

Model
-----
``lambda_home = exp(att[home] + def[away] + gamma)``
``lambda_away = exp(att[away] + def[home])``
with the Dixon-Coles low-score dependence factor ``tau(x, y; rho)`` applied to
(0,0), (1,0), (0,1) and (1,1).  Parameters maximise the exponentially time-weighted
log-likelihood (``w_t = exp(-xi * age_days)``) with analytic gradients via L-BFGS-B.
Identifiability is enforced by a strong zero-sum penalty plus a tiny ridge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize

_EPS = 1e-10


@dataclass
class DixonColesModel:
    teams: list[str]
    att: np.ndarray
    dfc: np.ndarray
    gamma: float
    rho: float
    xi: float
    ref_date: pd.Timestamp | None = None
    n_matches: int = 0
    train_start: str | None = None
    train_end: str | None = None
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        self._idx = {t: i for i, t in enumerate(self.teams)}
        self.att = np.asarray(self.att, dtype=float)
        self.dfc = np.asarray(self.dfc, dtype=float)

    # ------------------------------------------------------------------
    def expected_goals(self, home_team: str, away_team: str) -> tuple[float, float]:
        i = self._idx.get(home_team, -1)
        j = self._idx.get(away_team, -1)
        att_h = self.att[i] if i >= 0 else 0.0
        dfc_h = self.dfc[i] if i >= 0 else 0.0
        att_a = self.att[j] if j >= 0 else 0.0
        dfc_a = self.dfc[j] if j >= 0 else 0.0
        lam_h = math.exp(min(3.2, max(-3.2, att_h + dfc_a + self.gamma)))
        lam_a = math.exp(min(3.2, max(-3.2, att_a + dfc_h)))
        return lam_h, lam_a

    def scoreline_matrix(self, home_team: str, away_team: str, max_goals: int = 10) -> np.ndarray:
        """Exact P(home_goals=i, away_goals=j) matrix for i,j in 0..max_goals (normalised to 1)."""
        lam_h, lam_a = self.expected_goals(home_team, away_team)
        k = np.arange(max_goals + 1)
        ph = np.exp(-lam_h + k * math.log(lam_h) - np.array([math.lgamma(i + 1) for i in k]))
        pa = np.exp(-lam_a + k * math.log(lam_a) - np.array([math.lgamma(i + 1) for i in k]))
        mat = np.outer(ph, pa)
        rho = self.rho
        mat[0, 0] *= 1.0 - lam_h * lam_a * rho
        if max_goals >= 1:
            mat[1, 0] *= 1.0 + lam_a * rho
            mat[0, 1] *= 1.0 + lam_h * rho
            mat[1, 1] *= 1.0 - rho
        mat = np.clip(mat, 0.0, None)
        total = mat.sum()
        return mat / total

    def predict_1x2(self, home_team: str, away_team: str, max_goals: int = 10) -> np.ndarray:
        mat = self.scoreline_matrix(home_team, away_team, max_goals=max_goals)
        home = float(np.tril(mat, k=-1).sum())
        draw = float(np.trace(mat))
        away = float(np.triu(mat, k=1).sum())
        total = home + draw + away
        return np.array([home / total, draw / total, away / total])

    def to_export_frame(self) -> pd.DataFrame:
        mean_gamma = self.gamma
        return pd.DataFrame({
            "team": self.teams,
            "attack": self.att,
            "defence_weakness": self.dfc,
            "gamma": np.full(len(self.teams), mean_gamma),
            "rho": np.full(len(self.teams), self.rho),
            "xi": np.full(len(self.teams), self.xi),
            "n_matches": np.full(len(self.teams), self.n_matches),
            "ref_date": pd.Timestamp(self.ref_date) if self.ref_date is not None else pd.NaT,
            "train_start": self.train_start,
            "train_end": self.train_end,
        })


def scoreline_matrix_from_lambdas(
    lam_home: float,
    lam_away: float,
    rho: float,
    max_goals: int = 10,
    normalize: bool = True,
) -> np.ndarray:
    """Exact Dixon-Coles scoreline matrix for fitted expected goals and low-score rho.

    Cells ``(i, j)`` hold P(home goals = i, away goals = j) for i, j in
    ``0..max_goals``.  The low-score dependence factor ``tau`` is applied to
    (0, 0), (1, 0), (0, 1) and (1, 1) exactly as in the fitted model.
    """
    lam_h = max(float(lam_home), 1e-9)
    lam_a = max(float(lam_away), 1e-9)
    k = np.arange(max_goals + 1)
    ph = np.exp(-lam_h + k * math.log(lam_h) - np.array([math.lgamma(i + 1) for i in k]))
    pa = np.exp(-lam_a + k * math.log(lam_a) - np.array([math.lgamma(i + 1) for i in k]))
    mat = np.outer(ph, pa)
    mat[0, 0] *= 1.0 - lam_h * lam_a * rho
    if max_goals >= 1:
        mat[1, 0] *= 1.0 + lam_a * rho
        mat[0, 1] *= 1.0 + lam_h * rho
        mat[1, 1] *= 1.0 - rho
    mat = np.clip(mat, 0.0, None)
    if normalize:
        total = mat.sum()
        if total > 0:
            mat = mat / total
    return mat


def _tau_terms(x: np.ndarray, y: np.ndarray, lam_h: np.ndarray, lam_a: np.ndarray, rho: float):
    """Return tau, dlogtau/dloglam_h, dlogtau/dloglam_a, dlogtau/drho (per match)."""
    tau = np.ones_like(lam_h)
    dth = np.zeros_like(lam_h)
    dta = np.zeros_like(lam_h)
    drho = np.zeros_like(lam_h)
    m00 = (x == 0) & (y == 0)
    m10 = (x == 1) & (y == 0)
    m01 = (x == 0) & (y == 1)
    m11 = (x == 1) & (y == 1)
    tau[m00] = 1.0 - lam_h[m00] * lam_a[m00] * rho
    tau[m10] = 1.0 + lam_a[m10] * rho
    tau[m01] = 1.0 + lam_h[m01] * rho
    tau[m11] = 1.0 - rho
    tau = np.maximum(tau, 1e-8)
    dth[m00] = -rho * lam_h[m00] * lam_a[m00] / tau[m00]
    dth[m01] = rho * lam_h[m01] / tau[m01]
    dta[m00] = -rho * lam_h[m00] * lam_a[m00] / tau[m00]
    dta[m10] = rho * lam_a[m10] / tau[m10]
    drho[m00] = -lam_h[m00] * lam_a[m00] / tau[m00]
    drho[m10] = lam_a[m10] / tau[m10]
    drho[m01] = lam_h[m01] / tau[m01]
    drho[m11] = -1.0 / tau[m11]
    return tau, dth, dta, drho


def _neg_loglik_and_grad_reduced(theta: np.ndarray, hi: np.ndarray, ai: np.ndarray, x: np.ndarray, y: np.ndarray,
                                 w: np.ndarray, Q: np.ndarray, ridge: float):
    """Zero-sum parameterised (Helmert basis) negative weighted log-likelihood with analytic gradient."""
    m = Q.shape[1]
    att = Q @ theta[:m]
    dfc = Q @ theta[m:2 * m]
    gamma = theta[2 * m]
    rho = theta[2 * m + 1]

    eta_h = np.clip(att[hi] + dfc[ai] + gamma, -6.0, 4.0)
    eta_a = np.clip(att[ai] + dfc[hi], -6.0, 4.0)
    lam_h = np.exp(eta_h)
    lam_a = np.exp(eta_a)
    tau, dth, dta, drho = _tau_terms(x, y, lam_h, lam_a, rho)

    ll = w * (x * eta_h - lam_h + y * eta_a - lam_a + np.log(tau))
    neg_ll = -ll.sum() + ridge * (np.sum(att * att) + np.sum(dfc * dfc))
    neg_ll += 0.05 * (rho * rho) + 0.01 * (gamma - 0.25) ** 2

    # gradient of negative log-likelihood with respect to raw vectors
    dl_h = w * (x - lam_h) + w * dth
    dl_a = w * (y - lam_a) + w * dta
    g_att = np.zeros(Q.shape[0])
    g_dfc = np.zeros(Q.shape[0])
    np.add.at(g_att, hi, dl_h)
    np.add.at(g_dfc, ai, dl_h)
    np.add.at(g_att, ai, dl_a)
    np.add.at(g_dfc, hi, dl_a)
    g_gamma = dl_h.sum()
    g_rho = float((w * drho).sum())

    grad = np.empty_like(theta)
    g_att_full = -g_att + 2 * ridge * att
    g_dfc_full = -g_dfc + 2 * ridge * dfc
    grad[:m] = Q.T @ g_att_full
    grad[m:2 * m] = Q.T @ g_dfc_full
    grad[2 * m] = -g_gamma + 2 * 0.01 * (gamma - 0.25)
    grad[2 * m + 1] = -g_rho + 2 * 0.05 * rho
    return float(neg_ll), grad


def fit_dixon_coles(matches: pd.DataFrame, xi_per_day: float = 0.0045, ref_date=None,
                    ridge: float = 0.002, maxiter: int = 800, prior_strength: float = 0.0) -> DixonColesModel:
    """Fit a time-decayed Dixon-Coles model with zero-sum Helmert parameterisation.

    Attack and defence vectors are constrained to sum to zero via an orthonormal Helmert
    basis, which fixes the additive identifiability of the Poisson log-linear model and
    keeps the L-BFGS-B problem well conditioned.  Gradients are analytic.
    """
    from scipy.linalg import helmert

    d = matches.dropna(subset=["fthg", "ftag"]).copy()
    if len(d) == 0:
        raise ValueError("fit_dixon_coles received no matches with final scores")
    d["date"] = pd.to_datetime(d["date"])
    teams = sorted(set(d["home_team"]).union(set(d["away_team"])))
    idx = {t: i for i, t in enumerate(teams)}
    hi = d["home_team"].map(idx).to_numpy(dtype=np.int64)
    ai = d["away_team"].map(idx).to_numpy(dtype=np.int64)
    x = d["fthg"].to_numpy(dtype=float)
    y = d["ftag"].to_numpy(dtype=float)
    ref = pd.Timestamp(ref_date) if ref_date is not None else d["date"].max() + pd.Timedelta(days=1)
    age_days = (ref - d["date"]).dt.days.clip(lower=0).to_numpy(dtype=float)
    w = np.exp(-xi_per_day * age_days)

    n_teams = len(teams)
    if n_teams < 2:
        raise ValueError("Dixon-Coles needs at least two teams")
    Q = helmert(n_teams, full=False).T  # (n_teams, n_teams - 1) orthonormal, zero-sum columns
    m = Q.shape[1]
    theta0 = np.zeros(2 * m + 2)
    theta0[2 * m] = 0.25
    theta0[2 * m + 1] = 0.0
    bounds = [(-4.0, 4.0)] * (2 * m) + [(-1.5, 2.0), (-0.2, 0.2)]
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        res = minimize(
            _neg_loglik_and_grad_reduced, theta0,
            args=(hi, ai, x, y, w, Q, ridge),
            jac=True, method="L-BFGS-B", bounds=bounds,
            options={"maxiter": maxiter, "ftol": 1e-13, "gtol": 1e-5, "maxls": 40, "maxfun": 60000},
        )
    theta = res.x
    att = Q @ theta[:m]
    dfc = Q @ theta[m:2 * m]
    model = DixonColesModel(
        teams=teams, att=att, dfc=dfc,
        gamma=float(theta[2 * m]), rho=float(theta[2 * m + 1]),
        xi=xi_per_day, ref_date=ref, n_matches=int(len(d)),
        train_start=str(d["date"].min().date()), train_end=str(d["date"].max().date()),
        extra={"success": bool(res.success), "nll": float(res.fun), "n_iter": int(res.nit),
               "grad_inf_norm": float(np.max(np.abs(res.jac)))},
    )
    return model


def predict_probs_batch(model: DixonColesModel, home_teams, away_teams, max_goals: int = 10, chunk_size: int = 20000):
    """Vectorised scoreline-matrix 1X2 prediction.

    Returns dict with ``probs`` (N,3) as [H, D, A], ``lambda_home``, ``lambda_away``, ``rho``.
    The scoreline matrix of every match is constructed exactly (including the tau factor),
    clipped at zero and normalised to sum to 1 before aggregating.
    """
    home_teams = np.asarray(home_teams, dtype=object)
    away_teams = np.asarray(away_teams, dtype=object)
    n = len(home_teams)
    idx = model._idx
    att = model.att
    dfc = model.dfc
    # vectorised lookup (0 for unseen teams, matching expected_goals)
    att_h = np.array([att[idx[t]] if t in idx else 0.0 for t in home_teams])
    dfc_h = np.array([dfc[idx[t]] if t in idx else 0.0 for t in home_teams])
    att_a = np.array([att[idx[t]] if t in idx else 0.0 for t in away_teams])
    dfc_a = np.array([dfc[idx[t]] if t in idx else 0.0 for t in away_teams])
    lam_h = np.exp(np.clip(att_h + dfc_a + model.gamma, -3.2, 3.2))
    lam_a = np.exp(np.clip(att_a + dfc_h, -3.2, 3.2))
    k = np.arange(max_goals + 1)
    log_fact = np.array([math.lgamma(i + 1) for i in k])
    rho = model.rho
    out = np.empty((n, 3), dtype=float)
    for start in range(0, n, chunk_size):
        sl = slice(start, min(n, start + chunk_size))
        h = lam_h[sl]
        a = lam_a[sl]
        ph = np.exp(-h[:, None] + k[None, :] * np.log(h[:, None]) - log_fact[None, :])
        pa = np.exp(-a[:, None] + k[None, :] * np.log(a[:, None]) - log_fact[None, :])
        mat = ph[:, :, None] * pa[:, None, :]
        mat[:, 0, 0] *= (1.0 - h * a * rho)
        mat[:, 1, 0] *= (1.0 + a * rho)
        mat[:, 0, 1] *= (1.0 + h * rho)
        mat[:, 1, 1] *= (1.0 - rho)
        np.clip(mat, 0.0, None, out=mat)
        mat /= mat.sum(axis=(1, 2), keepdims=True)
        out[sl, 0] = np.tril(mat, k=-1).sum(axis=(1, 2))
        out[sl, 1] = np.trace(mat, axis1=1, axis2=2)
        out[sl, 2] = np.triu(mat, k=1).sum(axis=(1, 2))
    out /= out.sum(axis=1, keepdims=True)
    return {"probs": out, "lambda_home": lam_h, "lambda_away": lam_a, "rho": rho}
