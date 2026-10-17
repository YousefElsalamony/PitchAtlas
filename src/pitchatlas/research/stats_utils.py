"""Shared econometric / meta-analysis helpers for the PitchAtlas research studies."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats as _st


def bh_fdr(pvals: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted q-values."""
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    order = np.argsort(p)
    ranked = p[order]
    q = np.empty(m)
    prev = 1.0
    for i in range(m - 1, -1, -1):
        val = min(prev, ranked[i] * m / (i + 1))
        q[i] = val
        prev = val
    out = np.empty(m)
    out[order] = q
    return out


def der_simonian_laird(effects: np.ndarray, variances: np.ndarray) -> dict[str, Any]:
    """Random-effects DerSimonian-Laird meta-analysis of effect sizes.

    Returns pooled effect, SE, CI, z, p, Q, I^2, tau^2 and per-study weights
    (fixed, random, random percentage).
    """
    y = np.asarray(effects, dtype=float)
    v = np.asarray(variances, dtype=float)
    ok = np.isfinite(y) & np.isfinite(v) & (v > 0)
    y, v = y[ok], v[ok]
    k = len(y)
    if k == 0:
        return {"k": 0, "pooled": float("nan"), "se": float("nan")}
    w = 1.0 / v
    fixed = float(np.sum(w * y) / np.sum(w))
    q = float(np.sum(w * (y - fixed) ** 2))
    df = k - 1
    c = float(np.sum(w) - np.sum(w ** 2) / np.sum(w))
    tau2 = max(0.0, (q - df) / c) if c > 0 and df > 0 else 0.0
    ws = 1.0 / (v + tau2)
    pooled = float(np.sum(ws * y) / np.sum(ws))
    se = float(np.sqrt(1.0 / np.sum(ws)))
    z = pooled / se if se > 0 else float("nan")
    p = float(2.0 * _st.norm.sf(abs(z))) if np.isfinite(z) else float("nan")
    i2 = float(max(0.0, (q - df) / q) * 100.0) if q > 0 and df > 0 else 0.0
    q_p = float(_st.chi2.sf(q, df)) if df > 0 else float("nan")
    return {
        "k": int(k),
        "pooled": pooled,
        "se": se,
        "ci_low": pooled - 1.959963984540054 * se,
        "ci_high": pooled + 1.959963984540054 * se,
        "z": float(z),
        "p_value": p,
        "Q": q,
        "Q_df": int(df),
        "Q_p_value": q_p,
        "I2_percent": i2,
        "tau2": float(tau2),
        "fixed_pooled": fixed,
        "fixed_weights": w,
        "random_weights": ws,
        "random_weight_pct": 100.0 * ws / ws.sum(),
        "n_used": int(k),
        "used_mask": ok,
    }


def welch_mean_diff(a: np.ndarray, b: np.ndarray) -> tuple[float, float, int, int]:
    """Difference in means (a - b) with Welch standard error."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if len(a) == 0 or len(b) == 0:
        return float("nan"), float("nan"), len(a), len(b)
    diff = float(a.mean() - b.mean())
    var = float(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)) if len(a) > 1 and len(b) > 1 else float("nan")
    return diff, float(np.sqrt(var)), len(a), len(b)


def ols_cluster(y: np.ndarray, X: pd.DataFrame, cluster: np.ndarray | None = None) -> pd.DataFrame:
    """OLS with optional cluster-robust (CR1) covariance; returns coefficient table."""
    y = np.asarray(y, dtype=float)
    X = sm.add_constant(X.astype(float), has_constant="add")
    model = sm.OLS(y, X)
    if cluster is not None:
        res = model.fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(cluster)[0]})
    else:
        res = model.fit(cov_type="HC1")
    ci = np.asarray(res.conf_int())
    return pd.DataFrame({
        "term": X.columns,
        "coef": res.params.to_numpy(),
        "std_err": res.bse.to_numpy(),
        "t": res.tvalues.to_numpy(),
        "p_value": res.pvalues.to_numpy(),
        "ci_low": ci[:, 0],
        "ci_high": ci[:, 1],
        "n_obs": int(res.nobs),
    })


def ols_hac(y: np.ndarray, X: pd.DataFrame, maxlags: int = 3) -> pd.DataFrame:
    """OLS with Newey-West HAC covariance; returns coefficient table."""
    y = np.asarray(y, dtype=float)
    X = sm.add_constant(X.astype(float), has_constant="add")
    res = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": maxlags})
    ci = np.asarray(res.conf_int())
    return pd.DataFrame({
        "term": X.columns,
        "coef": res.params.to_numpy(),
        "std_err": res.bse.to_numpy(),
        "t": res.tvalues.to_numpy(),
        "p_value": res.pvalues.to_numpy(),
        "ci_low": ci[:, 0],
        "ci_high": ci[:, 1],
        "n_obs": int(res.nobs),
    })


def fe_did(y: np.ndarray, df: pd.DataFrame, treat_post_col: str, fe_cols: list[str],
           cluster_col: str | None = None, extra_cols: list[str] | None = None) -> pd.DataFrame:
    """Two-way fixed-effects DiD via dummy OLS with cluster-robust SE.

    X = [treat_post, extra_cols] + dummies for each fe_col.
    """
    parts = [df[[treat_post_col] + (extra_cols or [])].astype(float).reset_index(drop=True)]
    for c in fe_cols:
        d = pd.get_dummies(df[c].astype(str), prefix=c, drop_first=True, dtype=float).reset_index(drop=True)
        parts.append(d)
    X = pd.concat(parts, axis=1)
    cl = df[cluster_col].to_numpy() if cluster_col is not None else None
    out = ols_cluster(y, X, cl)
    # keep only terms of interest plus metadata
    keep = out["term"].isin([treat_post_col] + (extra_cols or []))
    return out[keep].reset_index(drop=True)


def demean_by_group(df: pd.DataFrame, cols: list[str], group_cols: list[str]) -> pd.DataFrame:
    out = df.copy()
    g = out.groupby(group_cols)
    for c in cols:
        out[c] = out[c] - g[c].transform("mean")
    return out
