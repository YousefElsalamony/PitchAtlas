"""Proper scoring rules and calibration diagnostics for 1X2 football forecasts."""

from __future__ import annotations

import numpy as np
import pandas as pd

_EPS = 1e-12


def _norm(P: np.ndarray) -> np.ndarray:
    P = np.asarray(P, dtype=float)
    P = np.clip(P, _EPS, None)
    return P / P.sum(axis=1, keepdims=True)


def rank_probability_score(P: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per-match Rank Probability Score for ordered classes [H, D, A]."""
    P = _norm(P)
    onehot = np.eye(3)[np.asarray(y, dtype=int)]
    return 0.5 * ((np.cumsum(P, axis=1) - np.cumsum(onehot, axis=1)) ** 2).sum(axis=1)


def log_loss(P: np.ndarray, y: np.ndarray) -> np.ndarray:
    P = _norm(P)
    return -np.log(P[np.arange(len(y)), np.asarray(y, dtype=int)])


def brier_score(P: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per-match multiclass Brier score (sum of squared probability errors)."""
    P = _norm(P)
    onehot = np.eye(3)[np.asarray(y, dtype=int)]
    return ((P - onehot) ** 2).sum(axis=1)


def accuracy(P: np.ndarray, y: np.ndarray) -> float:
    return float((np.asarray(P).argmax(axis=1) == np.asarray(y)).mean())


def poisson_deviance(y_true: np.ndarray, lam: np.ndarray) -> np.ndarray:
    """Per-observation Poisson deviance: 2 * [y log(y/lam) - (y - lam)]."""
    y = np.asarray(y_true, dtype=float)
    lam = np.clip(np.asarray(lam, dtype=float), 1e-6, None)
    term = np.where(y > 0, y * np.log(np.clip(y, 1e-12, None) / lam), 0.0)
    return 2.0 * (term - (y - lam))


def mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(np.asarray(y_true, dtype=float) - np.asarray(y_pred, dtype=float))))


def _bin_ids(conf: np.ndarray, n_bins: int, adaptive: bool) -> np.ndarray:
    if adaptive:
        qs = np.unique(np.quantile(conf, np.linspace(0, 1, n_bins + 1)))
        qs[0], qs[-1] = -np.inf, np.inf
        return np.clip(np.searchsorted(qs, conf, side="right") - 1, 0, len(qs) - 2)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    edges[0], edges[-1] = -np.inf, np.inf
    return np.clip(np.searchsorted(edges, conf, side="right") - 1, 0, n_bins - 1)


def expected_calibration_error(P: np.ndarray, y: np.ndarray, n_bins: int = 15, adaptive: bool = True) -> float:
    """ECE of the top-class confidence (equal-mass bins by default)."""
    P = _norm(P)
    y = np.asarray(y, dtype=int)
    conf = P.max(axis=1)
    correct = (P.argmax(axis=1) == y).astype(float)
    bins = _bin_ids(conf, n_bins, adaptive)
    ece = 0.0
    for b in np.unique(bins):
        m = bins == b
        if m.sum() == 0:
            continue
        ece += (m.sum() / len(y)) * abs(correct[m].mean() - conf[m].mean())
    return float(ece)


def reliability_curve(P: np.ndarray, y: np.ndarray, n_bins: int = 15, adaptive: bool = True) -> pd.DataFrame:
    P = _norm(P)
    y = np.asarray(y, dtype=int)
    conf = P.max(axis=1)
    correct = (P.argmax(axis=1) == y).astype(float)
    bins = _bin_ids(conf, n_bins, adaptive)
    rows = []
    for b in np.unique(bins):
        m = bins == b
        rows.append(dict(bin=int(b), n=int(m.sum()), mean_confidence=float(conf[m].mean()),
                         accuracy=float(correct[m].mean()), gap=float(conf[m].mean() - correct[m].mean())))
    return pd.DataFrame(rows)


def murphy_decomposition(P: np.ndarray, y: np.ndarray, n_bins: int = 12) -> dict:
    """Brier score decomposition into Reliability - Resolution + Uncertainty.

    One-vs-rest decomposition averaged over the three classes, with equal-mass
    reliability bins per class.  Satisfies Brier ~= Reliability - Resolution + Uncertainty
    up to within-bin probability variance.
    """
    P = _norm(P)
    y = np.asarray(y, dtype=int)
    onehot = np.eye(3)[y]
    base_rate = onehot.mean(axis=0)
    uncertainty = float(np.mean(base_rate * (1.0 - base_rate)))
    rel, res = 0.0, 0.0
    for c in range(3):
        p = P[:, c]
        o = onehot[:, c]
        bins = _bin_ids(p, n_bins, adaptive=True)
        for b in np.unique(bins):
            m = bins == b
            nb = m.sum()
            if nb == 0:
                continue
            obs = o[m].mean()
            pred = p[m].mean()
            rel += (nb / len(y)) * (pred - obs) ** 2
            res += (nb / len(y)) * (obs - base_rate[c]) ** 2
    rel /= 3.0
    res /= 3.0
    return {"reliability": float(rel), "resolution": float(res), "uncertainty": float(uncertainty),
            "brier_decomp_sum": float(rel - res + uncertainty)}


def evaluate_predictions(P: np.ndarray, y: np.ndarray, n_bins: int = 15) -> dict:
    P = _norm(P)
    y = np.asarray(y, dtype=int)
    md = murphy_decomposition(P, y)
    return {
        "n": int(len(y)),
        "rps": float(rank_probability_score(P, y).mean()),
        "logloss": float(log_loss(P, y).mean()),
        "brier": float(brier_score(P, y).mean()),
        "ece": expected_calibration_error(P, y, n_bins=n_bins, adaptive=True),
        "ece_equal_width": expected_calibration_error(P, y, n_bins=n_bins, adaptive=False),
        "accuracy": accuracy(P, y),
        "reliability": md["reliability"],
        "resolution": md["resolution"],
        "uncertainty": md["uncertainty"],
    }


def per_league_metrics(df: pd.DataFrame, prob_cols: list[str], y_col: str = "y") -> pd.DataFrame:
    rows = []
    for code, g in df.groupby("league_code", sort=True):
        m = evaluate_predictions(g[prob_cols].to_numpy(), g[y_col].to_numpy())
        m["league_code"] = code
        rows.append(m)
    return pd.DataFrame(rows)


def per_season_metrics(df: pd.DataFrame, prob_cols: list[str], y_col: str = "y") -> pd.DataFrame:
    rows = []
    for sl, g in df.groupby("season_label", sort=True):
        m = evaluate_predictions(g[prob_cols].to_numpy(), g[y_col].to_numpy())
        m["season_label"] = sl
        rows.append(m)
    return pd.DataFrame(rows)
