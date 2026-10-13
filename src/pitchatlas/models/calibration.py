"""Post-hoc probabilistic calibration: temperature scaling, Dirichlet (vector) scaling and
split-conformal prediction sets for 3-class 1X2 forecasts."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize

_EPS = 1e-12


def _log_softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    return z - np.log(np.exp(z).sum(axis=1, keepdims=True))


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def to_logits(P: np.ndarray) -> np.ndarray:
    """Centered log-probabilities (logits up to an additive constant)."""
    z = np.log(np.clip(np.asarray(P, dtype=float), _EPS, 1.0))
    return z - z.mean(axis=1, keepdims=True)


def nll_from_logits(z: np.ndarray, y: np.ndarray) -> float:
    lp = _log_softmax(z)
    return float(-lp[np.arange(len(y)), y].mean())


@dataclass
class TemperatureScaler:
    T: float = 1.0

    def fit(self, P: np.ndarray, y: np.ndarray) -> "TemperatureScaler":
        z = to_logits(P)
        y = np.asarray(y, dtype=int)

        def obj(log_t: np.ndarray) -> float:
            t = math.exp(float(np.clip(log_t[0], -3.0, 3.0)))
            return nll_from_logits(z / t, y)

        res = minimize(obj, np.array([0.0]), method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-7})
        self.T = float(math.exp(np.clip(res.x[0], -3.0, 3.0)))
        return self

    def transform(self, P: np.ndarray) -> np.ndarray:
        return softmax(to_logits(P) / self.T)


@dataclass
class DirichletCalibrator:
    """Off-diagonal regularised vector scaling in log-probability space.

    z' = W z + b,  p' = softmax(z'),  W initialised to identity, b to zero.
    Penalty ``reg * ||W - I||_F^2 + reg * ||b||^2`` shrinks towards the identity map.
    """

    W: np.ndarray | None = None
    b: np.ndarray | None = None
    reg: float = 0.01

    def fit(self, P: np.ndarray, y: np.ndarray, reg: float | None = None) -> "DirichletCalibrator":
        self.reg = float(self.reg if reg is None else reg)
        Z = to_logits(P)
        y = np.asarray(y, dtype=int)
        K = Z.shape[1]
        eye = np.eye(K)

        def unpack(theta: np.ndarray):
            W = theta[: K * K].reshape(K, K)
            b = theta[K * K:]
            return W, b

        def obj(theta: np.ndarray) -> float:
            W, b = unpack(theta)
            z2 = Z @ W.T + b
            lp = _log_softmax(z2)
            nll = -lp[np.arange(len(y)), y].mean()
            pen = self.reg * (np.sum((W - eye) ** 2) + np.sum(b ** 2))
            return float(nll + pen)

        theta0 = np.concatenate([eye.ravel(), np.zeros(K)])
        res = minimize(obj, theta0, method="L-BFGS-B", options={"maxiter": 300, "ftol": 1e-12})
        self.W, self.b = unpack(res.x)
        return self

    def transform(self, P: np.ndarray) -> np.ndarray:
        if self.W is None:
            raise RuntimeError("DirichletCalibrator is not fitted")
        Z = to_logits(P)
        return softmax(Z @ self.W.T + self.b)


# ---------------------------------------------------------------------------
# Split conformal prediction sets
# ---------------------------------------------------------------------------
def _quantile_conformal(scores: np.ndarray, alpha: float) -> float:
    n = len(scores)
    level = min(1.0, math.ceil((n + 1) * (1.0 - alpha)) / n)
    return float(np.quantile(scores, level, method="higher"))


def conformal_lac_threshold(P_cal: np.ndarray, y_cal: np.ndarray, alpha: float) -> float:
    """Least-ambiguous-classifier (LAC) split-conformal quantile of 1 - p_true."""
    P = np.clip(np.asarray(P_cal, dtype=float), _EPS, 1.0)
    P = P / P.sum(axis=1, keepdims=True)
    scores = 1.0 - P[np.arange(len(y_cal)), np.asarray(y_cal, dtype=int)]
    return _quantile_conformal(scores, alpha)


def lac_sets(P: np.ndarray, q: float) -> np.ndarray:
    """Boolean (n, K) prediction sets: include class k iff 1 - p_k <= q."""
    P = np.clip(np.asarray(P, dtype=float), _EPS, 1.0)
    P = P / P.sum(axis=1, keepdims=True)
    return (1.0 - P) <= q + 1e-12


def conformal_aps_threshold(P_cal: np.ndarray, y_cal: np.ndarray, alpha: float) -> float:
    """Adaptive prediction sets: nonconformity = cumulative mass down to the true class
    (with a deterministic 0.5 tie-split weight on the true class)."""
    P = np.clip(np.asarray(P_cal, dtype=float), _EPS, 1.0)
    P = P / P.sum(axis=1, keepdims=True)
    y = np.asarray(y_cal, dtype=int)
    order = np.argsort(-P, axis=1)
    sorted_p = np.take_along_axis(P, order, axis=1)
    ranks = np.argmax(order == y[:, None], axis=1)
    cum = np.cumsum(sorted_p, axis=1)
    scores = cum[np.arange(len(y)), ranks] - 0.5 * P[np.arange(len(y)), y]
    return _quantile_conformal(scores, alpha)


def aps_sets(P: np.ndarray, q: float) -> np.ndarray:
    """Boolean sets from APS scores <= q (tie weight 0.5)."""
    P = np.clip(np.asarray(P, dtype=float), _EPS, 1.0)
    P = P / P.sum(axis=1, keepdims=True)
    order = np.argsort(-P, axis=1)
    sorted_p = np.take_along_axis(P, order, axis=1)
    cum = np.cumsum(sorted_p, axis=1) - 0.5 * sorted_p
    in_sorted = cum <= q + 1e-12
    sets = np.zeros_like(P, dtype=bool)
    rows = np.repeat(np.arange(len(P)), P.shape[1])
    sets[rows, order.ravel()] = in_sorted.ravel()
    # any empty set gets the top class (conformal guarantee keeps this rare)
    empty = sets.sum(axis=1) == 0
    if empty.any():
        sets[empty, order[empty, 0]] = True
    return sets


def evaluate_sets(sets: np.ndarray, y: np.ndarray) -> dict:
    covered = sets[np.arange(len(y)), np.asarray(y, dtype=int)]
    return {
        "coverage": float(covered.mean()),
        "avg_set_size": float(sets.sum(axis=1).mean()),
        "n": int(len(y)),
        "singleton_share": float((sets.sum(axis=1) == 1).mean()),
    }


@dataclass
class SplitConformalReport:
    alpha: float
    q_lac: float
    q_aps: float
    lac: dict
    aps: dict
