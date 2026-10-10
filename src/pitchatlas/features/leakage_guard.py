"""Leakage firewall: causal invariance proofs, forbidden-column scan and target-shuffle canary.

Tests implemented
-----------------
1. **Temporal guard** - every match's ``home_last_match_date`` / ``away_last_match_date``
   audit columns must be strictly earlier than the match date.
2. **Self-row invariance** - flipping the target match's own score must not change a single
   one of its own pre-match features (features are causal ``shift(1)`` in event time).
3. **Future perturbation** - flipping every result AFTER a cutoff date must not change any
   feature row on or before the cutoff date.
4. **Forbidden-column scan** - no target/final-score column or banned term may appear in the
   model feature list.
5. **Target-shuffle canary** - a GBDT trained on shuffled labels must lose to the same model
   trained on true labels under proper scoring rules; if a shuffled target still scored
   well, a leak would be indicated.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.features.causal_store import (
    FEATURE_COLUMNS,
    KEY_COLUMNS,
    assert_feature_contract,
    build_causal_features,
)
from pitchatlas.ingest.contracts import forbidden_pattern
from pitchatlas.ingest.entity_resolution import attach_team_ids
from pitchatlas.logging import get_logger
from pitchatlas.utils import save_json, utc_now

log = get_logger("pitchatlas.features.leakage_guard")

BANNED_TARGETS = {"fthg", "ftag", "ftr", "hthg", "htag", "htr", "hs", "as_", "hst", "ast", "hc", "ac",
                  "hf", "af", "hy", "ay", "hr", "ar", "hg", "ag", "res", "result", "score"}


def _rps(P: np.ndarray, y: np.ndarray) -> float:
    P = np.clip(P / P.sum(axis=1, keepdims=True), 1e-9, 1.0)
    onehot = np.eye(3)[y]
    return float(0.5 * ((np.cumsum(P, axis=1) - np.cumsum(onehot, axis=1)) ** 2).sum(axis=1).mean())


def _logloss(P: np.ndarray, y: np.ndarray) -> float:
    P = np.clip(P / P.sum(axis=1, keepdims=True), 1e-12, 1.0)
    return float(-np.log(P[np.arange(len(y)), y]).mean())


def _flip_target(df: pd.DataFrame) -> pd.DataFrame:
    """Replace the match outcome with a deterministic different result (leak canary)."""
    out = df.copy()
    out["fthg"] = (df["ftag"].astype(float) + 2.0).astype(float)
    out["ftag"] = df["fthg"].astype(float) * 0.0 + 1.0
    out["ftr"] = np.where(out["fthg"] > out["ftag"], "H", np.where(out["fthg"] < out["ftag"], "A", "D"))
    if "hthg" in out.columns and out["hthg"].notna().any():
        out["hthg"] = np.where(out["hthg"].notna(), 2.0, np.nan)
        out["htag"] = np.where(out["htag"].notna(), 0.0, np.nan)
        out["htr"] = np.where(out["htag"].notna(), "H", None)
    return out


def _compare_feature_rows(a: pd.DataFrame, b: pd.DataFrame, cols: list[str]) -> float:
    if len(a) != len(b):
        return float("inf")
    x = a[cols].to_numpy(dtype=float)
    y = b[cols].to_numpy(dtype=float)
    diff = np.nanmax(np.abs(x - y)) if np.isfinite(x - y).any() else 0.0
    both_nan = np.isnan(x) & np.isnan(y)
    if not np.array_equal(np.isnan(x), np.isnan(y)):
        diff = max(diff, float("inf"))
    if not both_nan.all():
        pass
    return float(diff)


def check_temporal_guard(features: pd.DataFrame) -> dict:
    d = pd.to_datetime(features["date"])
    vl = []
    for side in ["home", "away"]:
        last = pd.to_datetime(features[f"{side}_last_match_date"])
        after = last.notna() & (last >= d)
        vl.append(int(after.sum()))
    return {
        "passed": bool(sum(vl) == 0),
        "home_last_after_or_equal_match": vl[0],
        "away_last_after_or_equal_match": vl[1],
        "n_rows": int(len(features)),
        "rule": "home_last_match_date < date AND away_last_match_date < date (strictly earlier)",
    }


def check_forbidden_columns(feature_cols: list[str] | None = None) -> dict:
    cols = list(feature_cols or FEATURE_COLUMNS)
    hits = sorted({c for c in cols if c.lower() in BANNED_TARGETS or forbidden_pattern().search(c)})
    return {"passed": len(hits) == 0, "n_checked": len(cols), "hits": hits}


def test_self_row_invariance(matches: pd.DataFrame, ratings_cfg: dict, seed: int = 7) -> dict:
    """Flip the target match's own score; its feature row must be byte-identical."""
    sub = matches[(matches["league_code"] == "E0") & (matches["season_start_year"] >= 2018)].reset_index(drop=True)
    base = build_causal_features(sub, ratings_cfg)
    cand = base.index[base["season_start_year"] >= 2022]
    rng = np.random.default_rng(seed)
    idx = int(rng.choice(cand))
    target_id = str(base.loc[idx, "match_id"])
    row_pos = sub.index[sub["match_id"].astype(str) == target_id][0]
    pert = sub.copy()
    pert.loc[row_pos, "fthg"] = float(sub.loc[row_pos, "fthg"]) + 3.0
    pert.loc[row_pos, "ftag"] = 0.0
    pert.loc[row_pos, "ftr"] = "H"
    rebuilt = build_causal_features(pert, ratings_cfg)
    a = base[base["match_id"].astype(str) == target_id]
    b = rebuilt[rebuilt["match_id"].astype(str) == target_id]
    max_diff = _compare_feature_rows(a, b, FEATURE_COLUMNS)
    # also verify FUTURE rows changed (i.e. the match actually feeds later features)
    pos = int(base.index[base["match_id"].astype(str) == target_id][0])
    fut_a = base.iloc[pos + 1: pos + 40][FEATURE_COLUMNS].to_numpy(dtype=float)
    fut_b = rebuilt.iloc[pos + 1: pos + 40][FEATURE_COLUMNS].to_numpy(dtype=float)
    future_diff = float(np.nanmax(np.abs(fut_a - fut_b))) if len(fut_a) else 0.0
    return {
        "passed": bool(max_diff == 0.0 and future_diff > 0.0),
        "match_id": target_id,
        "self_row_max_abs_diff": max_diff,
        "subsequent_rows_max_abs_diff": future_diff,
        "n_features": len(FEATURE_COLUMNS),
        "n_rows_subset": int(len(sub)),
    }


def test_future_perturbation(matches: pd.DataFrame, ratings_cfg: dict, cutoff_date: str = "2023-01-01") -> dict:
    """Flip every match after ``cutoff_date``; all feature rows <= cutoff must be identical."""
    sub = matches[(matches["league_code"].isin(["E0", "D1", "SP1"])) & (matches["season_start_year"] >= 2017)].reset_index(drop=True)
    cutoff = pd.Timestamp(cutoff_date)
    base = build_causal_features(sub, ratings_cfg)
    pert = sub.copy()
    future_mask = pd.to_datetime(pert["date"]) > cutoff
    pert.loc[future_mask, "fthg"], pert.loc[future_mask, "ftag"] = sub.loc[future_mask, "ftag"].to_numpy(), sub.loc[future_mask, "fthg"].to_numpy()
    # force every future match to have a different scoreline (avoid identical flip)
    fh = pert.loc[future_mask, "fthg"].to_numpy(dtype=float)
    fa = pert.loc[future_mask, "ftag"].to_numpy(dtype=float)
    pert.loc[future_mask, "fthg"] = fa + 1.0
    pert.loc[future_mask, "ftag"] = fh
    pert.loc[future_mask, "ftr"] = np.where(fa + 1.0 > fh, "H", np.where(fa + 1.0 < fh, "A", "D"))
    rebuilt = build_causal_features(pert, ratings_cfg)
    past_mask = pd.to_datetime(base["date"]) <= cutoff
    max_diff = _compare_feature_rows(base[past_mask], rebuilt[past_mask], FEATURE_COLUMNS)
    future_diff = _compare_feature_rows(base[~past_mask], rebuilt[~past_mask], FEATURE_COLUMNS)
    return {
        "passed": bool(max_diff == 0.0 and future_diff > 0.0),
        "cutoff_date": cutoff_date,
        "n_past_rows": int(past_mask.sum()),
        "n_future_rows_perturbed": int(future_mask.sum()),
        "past_rows_max_abs_diff": max_diff,
        "future_rows_max_abs_diff": future_diff,
        "leagues": ["E0", "D1", "SP1"],
        "n_rows_subset": int(len(sub)),
    }


def target_shuffle_canary(features: pd.DataFrame, targets: pd.DataFrame, seed: int = 123) -> dict:
    """Train a GBDT on true vs shuffled labels; shuffled must collapse to random-like scores."""
    import lightgbm as lgb

    d = features[KEY_COLUMNS + FEATURE_COLUMNS].merge(
        targets[["match_id", "ftr"]], on="match_id", how="inner"
    )
    d = d[d["season_start_year"] >= 2018].reset_index(drop=True)
    y = d["ftr"].map({"H": 0, "D": 1, "A": 2}).to_numpy()
    X = d[FEATURE_COLUMNS].to_numpy(dtype=np.float32)
    years = d["season_start_year"].to_numpy()
    tr = years < 2023
    te = ~tr
    rng = np.random.default_rng(seed)
    y_shuf = y[rng.permutation(len(y))]

    params = dict(objective="multiclass", num_class=3, learning_rate=0.06, n_estimators=140, num_leaves=31,
                  min_child_samples=120, subsample=0.8, subsample_freq=1, colsample_bytree=0.8, n_jobs=4,
                  random_state=seed, verbosity=-1)

    out: dict[str, Any] = {"n_train": int(tr.sum()), "n_test": int(te.sum()), "seed": seed}
    res = {}
    for name, target in [("aligned", y), ("shuffled", y_shuf)]:
        model = lgb.LGBMClassifier(**params)
        model.fit(X[tr], target[tr])
        P = model.predict_proba(X[te])
        res[name] = {
            "rps": _rps(P, y[te]),
            "logloss": _logloss(P, y[te]),
            "accuracy": float((P.argmax(axis=1) == y[te]).mean()),
            "n_classes_predicted": int(len(np.unique(P.argmax(axis=1)))),
        }
    out.update({
        "aligned_rps": round(res["aligned"]["rps"], 5),
        "shuffled_rps": round(res["shuffled"]["rps"], 5),
        "aligned_logloss": round(res["aligned"]["logloss"], 5),
        "shuffled_logloss": round(res["shuffled"]["logloss"], 5),
        "aligned_accuracy": round(res["aligned"]["accuracy"], 5),
        "shuffled_accuracy": round(res["shuffled"]["accuracy"], 5),
        "uniform_rps": round(2.0 / 9.0, 5),
    })
    out["passed"] = bool(
        res["aligned"]["rps"] < res["shuffled"]["rps"] - 0.003
        and res["aligned"]["logloss"] < res["shuffled"]["logloss"] - 0.02
        and res["shuffled"]["logloss"] > 1.05  # shuffled ~ log(3)=1.0986
    )
    return out


def run_leakage_guard(cfg: PipelineConfig | None = None, features: pd.DataFrame | None = None,
                      targets: pd.DataFrame | None = None) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    if features is None:
        features = pd.read_parquet(cfg.artifact("features", "features.parquet"))
    if targets is None:
        targets = pd.read_parquet(cfg.artifact("features", "targets.parquet"))
    matches = pd.read_parquet(cfg.artifact("silver", "matches.parquet"))
    matches["date"] = pd.to_datetime(matches["date"])
    matches = attach_team_ids(matches)
    assert_feature_contract(features)

    log.info("leakage_guard.start")
    temporal = check_temporal_guard(features)
    forbidden = check_forbidden_columns(FEATURE_COLUMNS)
    self_inv = test_self_row_invariance(matches, cfg.ratings)
    fut_pert = test_future_perturbation(matches, cfg.ratings)
    canary = target_shuffle_canary(features, targets)
    all_passed = bool(temporal["passed"] and forbidden["passed"] and self_inv["passed"] and fut_pert["passed"] and canary["passed"])
    report = {
        "generated_at": utc_now(),
        "all_passed": all_passed,
        "n_features": len(FEATURE_COLUMNS),
        "n_feature_rows": int(len(features)),
        "features": FEATURE_COLUMNS,
        "temporal_guard": temporal,
        "self_row_invariance": self_inv,
        "future_perturbation": fut_pert,
        "forbidden_feature_scan": forbidden,
        "target_shuffle_canary": canary,
        "runtime_seconds": round(time.time() - t0, 1),
    }
    save_json(report, cfg.artifact("features", "leakage_guard_report.json"))
    log.info("leakage_guard.done", passed=all_passed, seconds=report["runtime_seconds"])
    if not all_passed:
        raise AssertionError(f"leakage guard FAILED: {report}")
    return report
