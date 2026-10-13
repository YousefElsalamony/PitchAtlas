"""Phase 3 model arena: six forecast families evaluated walk-forward out-of-sample.

Cutoffs (season start year)
    burn-in 2020/21 (calendar 2020) -> calibrated meta-stack training/calibration pool
    OOS 2021/22 ... 2025/26 (calendar 2021 ... 2025) -> leaderboard evaluation

Families
    1. climatology   - league seasonal base rates with Dirichlet smoothing (causal)
    2. dixon_coles   - per-league time-decayed Dixon-Coles Poisson goals model (4-season window)
    3. ratings_logit - multinomial logistic on ClubElo/Golo/Glicko/Pi + form features
    4. gbdt          - LightGBM multiclass on the 59 causal features
    5. neural        - PyTorch MLP with two Poisson goal-expectation heads
    6. meta_stack    - OOF calibrated logistic stack of base log-probabilities

Every base model's probabilities are also post-hoc calibrated walk-forward with temperature
scaling and regularised Dirichlet (vector) scaling; split-conformal 90%/95% sets (LAC and
APS) are evaluated on per-season held-out halves.  Diebold-Mariano HAC tests + circular
block bootstrap with Benjamini-Hochberg FDR compare all model pairs.
"""

from __future__ import annotations

import itertools
import time
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import KFold
from sklearn.preprocessing import StandardScaler

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.features.causal_store import FEATURE_COLUMNS
from pitchatlas.ingest.lakehouse import Lakehouse, is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.models.calibration import (
    DirichletCalibrator,
    TemperatureScaler,
    aps_sets,
    conformal_aps_threshold,
    conformal_lac_threshold,
    evaluate_sets,
    lac_sets,
    to_logits,
)
from pitchatlas.models.metrics import (
    evaluate_predictions,
    mae,
    per_league_metrics,
    per_season_metrics,
    poisson_deviance,
    rank_probability_score,
    reliability_curve,
)
from pitchatlas.ratings.dixon_coles import fit_dixon_coles, predict_probs_batch
from pitchatlas.ratings.global_elo_golo import poisson_1x2
from pitchatlas.utils import load_json, save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.models.arena")

BURNIN_YEAR = 2020
OOS_YEARS = [2021, 2022, 2023, 2024, 2025]
CUTOFF_YEARS = [BURNIN_YEAR] + OOS_YEARS
BASE_MODELS = ["climatology", "dixon_coles", "ratings_logit", "gbdt", "neural"]
ALL_MODELS = BASE_MODELS + ["meta_stack"]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_arena_frame(cfg: PipelineConfig) -> pd.DataFrame:
    feats = pd.read_parquet(cfg.artifact("features", "features.parquet"), engine="pyarrow")
    targets = pd.read_parquet(cfg.artifact("features", "targets.parquet"), engine="pyarrow")
    df = feats.merge(targets[["match_id", "ftr", "fthg", "ftag"]], on="match_id", how="left", validate="one_to_one")
    df["date"] = pd.to_datetime(df["date"])
    df["y"] = df["ftr"].map({"H": 0, "D": 1, "A": 2})
    df = df[df["y"].notna()].reset_index(drop=True)
    df["y"] = df["y"].astype(int)
    return df


def _impute_scale(Xtr: np.ndarray, Xte: np.ndarray):
    med = np.nanmedian(Xtr, axis=0)
    med = np.nan_to_num(med, nan=0.0)
    A = np.where(np.isnan(Xtr), med, Xtr)
    B = np.where(np.isnan(Xte), med, Xte)
    sc = StandardScaler().fit(A)
    return sc.transform(A), sc.transform(B)


# ---------------------------------------------------------------------------
# Base models
# ---------------------------------------------------------------------------
def _climatology_predict(df: pd.DataFrame, train: pd.DataFrame, target: pd.DataFrame) -> np.ndarray:
    counts = np.bincount(train["y"].to_numpy(), minlength=3).astype(float)
    gp = (counts + 1.0) / (counts.sum() + 3.0)
    lg = train.groupby("league_code")["y"].value_counts().unstack(fill_value=0).reindex(columns=[0, 1, 2], fill_value=0)
    prior_n = 8.0
    lp = (lg.to_numpy(dtype=float) + prior_n * gp[None, :]) / (lg.sum(axis=1).to_numpy(dtype=float)[:, None] + prior_n)
    lp_df = pd.DataFrame(lp, index=lg.index, columns=[0, 1, 2])
    codes = target["league_code"]
    P = np.column_stack([codes.map(lp_df[c]).to_numpy(dtype=float) for c in [0, 1, 2]])
    miss = np.isnan(P[:, 0])
    P[miss] = gp
    return P


def _dixon_coles_cutoff(df: pd.DataFrame, target: pd.DataFrame, train: pd.DataFrame, sy: int,
                        cfg: PipelineConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    dc_cfg = cfg.arena.get("dixon_coles", {})
    xi = float(dc_cfg.get("xi_per_day", 0.0045))
    window = int(dc_cfg.get("train_window_seasons", 4))
    max_goals = int(dc_cfg.get("max_goals", 10))
    P = np.full((len(target), 3), np.nan)
    lam_h = np.full(len(target), np.nan)
    lam_a = np.full(len(target), np.nan)
    clim = _climatology_predict(df, train, target)
    codes = target["league_code"].to_numpy()
    win_start = sy - window
    for code in np.unique(codes):
        idx = np.where(codes == code)[0]
        hist = train[(train["league_code"] == code) & (train["season_start_year"] >= win_start)]
        if len(hist) < 30:
            hist = train[train["league_code"] == code].tail(4 * 400)
        if len(hist) < 30:
            P[idx] = clim[idx]
            continue
        tg = target.iloc[idx]
        ref = tg["date"].min()
        try:
            model = fit_dixon_coles(hist, xi_per_day=xi, ref_date=ref, maxiter=600)
            pr = predict_probs_batch(model, tg["home_team"].to_numpy(), tg["away_team"].to_numpy(), max_goals=max_goals)
            P[idx] = pr["probs"]
            lam_h[idx] = pr["lambda_home"]
            lam_a[idx] = pr["lambda_away"]
        except Exception as exc:  # pragma: no cover - defensive fallback
            log.warning("arena.dc_fallback", league=str(code), error=str(exc))
            P[idx] = clim[idx]
    return P, lam_h, lam_a


def _ratings_logit_cutoff(train: pd.DataFrame, target: pd.DataFrame, sy: int, seed: int) -> np.ndarray:
    tr = train[train["season_start_year"] >= sy - 8]
    Xtr = tr[FEATURE_COLUMNS].to_numpy(dtype=float)
    Xte = target[FEATURE_COLUMNS].to_numpy(dtype=float)
    A, B = _impute_scale(Xtr, Xte)
    w = 0.85 ** (sy - 1 - tr["season_start_year"].to_numpy(dtype=float))
    clf = LogisticRegression(C=0.5, max_iter=300, solver="lbfgs", random_state=seed)
    clf.fit(A, tr["y"].to_numpy(), sample_weight=w)
    return clf.predict_proba(B)


def _gbdt_model(cfg: PipelineConfig, seed: int, n_estimators: int | None = None):
    import lightgbm as lgb

    g = cfg.arena.get("gbdt", {})
    params = dict(
        objective="multiclass", num_class=3,
        n_estimators=int(n_estimators or g.get("n_estimators", 350)),
        learning_rate=float(g.get("learning_rate", 0.04)),
        num_leaves=int(g.get("num_leaves", 31)),
        min_child_samples=int(g.get("min_child_samples", 120)),
        subsample=float(g.get("subsample", 0.8)), subsample_freq=1,
        colsample_bytree=float(g.get("colsample_bytree", 0.8)),
        n_jobs=4, random_state=seed, verbose=-1,
    )
    return lgb.LGBMClassifier(**params)


def _gbdt_cutoff(cfg: PipelineConfig, train: pd.DataFrame, target: pd.DataFrame, sy: int, seed: int) -> np.ndarray:
    tr = train[train["season_start_year"] >= sy - 8]
    Xtr = tr[FEATURE_COLUMNS].to_numpy(dtype=np.float32)
    Xte = target[FEATURE_COLUMNS].to_numpy(dtype=np.float32)
    model = _gbdt_model(cfg, seed)
    model.fit(Xtr, tr["y"].to_numpy())
    return model.predict_proba(Xte)


# ---- PyTorch goal net ------------------------------------------------------
def _make_goal_net(input_dim: int, hidden: list[int]):
    import torch
    import torch.nn as nn

    class GoalNet(nn.Module):
        def __init__(self):
            super().__init__()
            layers: list[nn.Module] = []
            prev = input_dim
            for h in hidden:
                layers += [nn.Linear(prev, h), nn.ReLU()]
                prev = h
            self.trunk = nn.Sequential(*layers)
            self.head = nn.Linear(prev, 2)

        def forward(self, x):
            out = self.head(self.trunk(x))
            return torch.nn.functional.softplus(out) + 0.05

    return GoalNet()


def _neural_cutoff(cfg: PipelineConfig, train: pd.DataFrame, target: pd.DataFrame, sy: int, seed: int):
    import torch
    import torch.nn as nn

    ncfg = cfg.arena.get("neural", {})
    hidden = list(ncfg.get("hidden", [128, 64]))
    epochs = int(ncfg.get("epochs", 10))
    batch_size = int(ncfg.get("batch_size", 4096))
    lr = float(ncfg.get("lr", 0.002))
    wd = float(ncfg.get("weight_decay", 0.0001))
    torch.manual_seed(seed)
    np.random.seed(seed)
    torch.set_num_threads(4)

    tr = train[train["season_start_year"] >= sy - 8]
    Xtr = tr[FEATURE_COLUMNS].to_numpy(dtype=float)
    Xte = target[FEATURE_COLUMNS].to_numpy(dtype=float)
    A, B = _impute_scale(Xtr, Xte)

    device = torch.device("cpu")
    model = _make_goal_net(A.shape[1], hidden).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=wd)
    X = torch.tensor(A, dtype=torch.float32)
    Y = torch.tensor(tr[["fthg", "ftag"]].to_numpy(dtype=np.float32))
    n = len(X)
    gen = torch.Generator().manual_seed(seed)
    model.train()
    for _ in range(epochs):
        perm = torch.randperm(n, generator=gen)
        for s in range(0, n, batch_size):
            idx = perm[s:s + batch_size]
            opt.zero_grad()
            lam = model(X[idx])
            loss = nn.functional.poisson_nll_loss(lam, Y[idx], log_input=False, full=False)
            loss.backward()
            opt.step()
    model.eval()
    with torch.no_grad():
        lam_te = model(torch.tensor(B, dtype=torch.float32)).numpy().astype(float)
    P = poisson_1x2(lam_te[:, 0], lam_te[:, 1], max_goals=10)
    return P, lam_te[:, 0], lam_te[:, 1]


# ---------------------------------------------------------------------------
# Diebold-Mariano + block bootstrap + BH FDR
# ---------------------------------------------------------------------------
def dm_hac_test(d: np.ndarray, lag: int = 10) -> tuple[float, float]:
    d = np.asarray(d, dtype=float)
    n = len(d)
    mean = float(d.mean())
    dc = d - mean
    var = float(np.dot(dc, dc) / n)
    for step in range(1, lag + 1):
        gamma = float(np.dot(dc[step:], dc[:-step]) / n)
        var += 2.0 * (1.0 - step / (lag + 1.0)) * gamma
    var = max(var, 1e-18)
    stat = mean / np.sqrt(var / n)
    p = float(2.0 * norm.sf(abs(stat)))
    return float(stat), p


def block_bootstrap_mean(d: np.ndarray, block_len: int = 20, n_boot: int = 400, seed: int = 123) -> tuple[float, float, float, float]:
    d = np.asarray(d, dtype=float)
    n = len(d)
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block_len))
    max_start = max(1, n - block_len + 1)
    means = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, max_start, size=n_blocks)
        idx = (starts[:, None] + np.arange(block_len)[None, :]).ravel()[:n]
        means[b] = d[idx].mean()
    obs = float(d.mean())
    lo, hi = np.quantile(means, [0.025, 0.975])
    p = 2.0 * min((means <= 0).mean(), (means >= 0).mean())
    p = float(min(1.0, max(p, 1.0 / (n_boot + 1))))
    return obs, float(lo), float(hi), p


def bh_fdr(pvals: np.ndarray) -> np.ndarray:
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


# ---------------------------------------------------------------------------
# Main arena
# ---------------------------------------------------------------------------
def run_arena(cfg: PipelineConfig | None = None, force: bool = False) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "arena_v1"}, upstream=["features/features.parquet", "features/targets.parquet"])
    required = [
        "models/arena_predictions.parquet", "models/arena_leaderboard.parquet", "models/arena_league_metrics.parquet",
        "models/arena_season_metrics.parquet", "models/dm_tests.parquet", "models/calibration_report.json",
        "models/conformal_report.json", "models/arena_summary.json",
    ]
    if not force and is_fresh(cfg, "arena", sig, required):
        log.info("arena.cached", signature=sig[:12])
        return load_json(cfg.artifact("models", "arena_summary.json"))

    lh = Lakehouse(cfg)
    seeds = cfg.arena.get("seeds", {}) if isinstance(cfg.arena, dict) else {}
    dm_cfg = cfg.arena.get("dm_test", {}) if isinstance(cfg.arena, dict) else {}
    dir_reg = float(cfg.calibration.get("dirichlet_reg", 0.01)) if isinstance(cfg.calibration, dict) else 0.01
    df = load_arena_frame(cfg)
    n = len(df)
    y_all = df["y"].to_numpy()
    log.info("arena.start", rows=n, eval_years=OOS_YEARS)

    raw: dict[str, np.ndarray] = {m: np.full((n, 3), np.nan) for m in ALL_MODELS}
    temp: dict[str, np.ndarray] = {m: np.full((n, 3), np.nan) for m in ALL_MODELS}
    dirp: dict[str, np.ndarray] = {m: np.full((n, 3), np.nan) for m in ALL_MODELS}
    goal = {m: (np.full(n, np.nan), np.full(n, np.nan)) for m in ["dixon_coles", "neural", "golo"]}
    # golo goal expectations are pre-match causal features
    goal["golo"] = (df["golo_lambda_home"].to_numpy(dtype=float).copy(), df["golo_lambda_away"].to_numpy(dtype=float).copy())

    cal_params: dict[str, Any] = {m: {} for m in ALL_MODELS}
    timings: dict[str, float] = {}

    for sy in CUTOFF_YEARS:
        t_sy = time.time()
        target_mask = (df["season_start_year"] == sy).to_numpy()
        target = df.loc[target_mask].reset_index(drop=True)
        train = df[df["season_start_year"] < sy].reset_index(drop=True)
        if len(target) == 0:
            continue
        log.info("arena.cutoff.start", year=sy, n_target=len(target), n_train=len(train))

        # ---- base models ----
        t1 = time.time()
        preds: dict[str, np.ndarray] = {}
        preds["climatology"] = _climatology_predict(df, train, target)
        timings.setdefault("climatology", 0.0)
        timings["climatology"] += time.time() - t1

        t1 = time.time()
        p_dc, lh_dc, la_dc = _dixon_coles_cutoff(df, target, train, sy, cfg)
        preds["dixon_coles"] = p_dc
        goal["dixon_coles"][0][target_mask] = lh_dc
        goal["dixon_coles"][1][target_mask] = la_dc
        timings.setdefault("dixon_coles", 0.0)
        timings["dixon_coles"] += time.time() - t1
        log.info("arena.cutoff.dc", year=sy, seconds=round(time.time() - t1, 1))

        t1 = time.time()
        preds["ratings_logit"] = _ratings_logit_cutoff(train, target, sy, int(seeds.get("ratings_logit", 3)))
        timings["ratings_logit"] = timings.get("ratings_logit", 0.0) + time.time() - t1
        log.info("arena.cutoff.ratings_logit", year=sy, seconds=round(time.time() - t1, 1))

        t1 = time.time()
        preds["gbdt"] = _gbdt_cutoff(cfg, train, target, sy, int(seeds.get("gbdt", 4)) + sy)
        timings["gbdt"] = timings.get("gbdt", 0.0) + time.time() - t1
        log.info("arena.cutoff.gbdt", year=sy, seconds=round(time.time() - t1, 1))

        t1 = time.time()
        p_nn, lh_nn, la_nn = _neural_cutoff(cfg, train, target, sy, int(seeds.get("neural", 5)) + sy)
        preds["neural"] = p_nn
        goal["neural"][0][target_mask] = lh_nn
        goal["neural"][1][target_mask] = la_nn
        timings["neural"] = timings.get("neural", 0.0) + time.time() - t1
        log.info("arena.cutoff.neural", year=sy, seconds=round(time.time() - t1, 1))

        for m in BASE_MODELS:
            raw[m][target_mask] = preds[m]

        # ---- walk-forward post-hoc calibration for base models ----
        prev_mask = (df["season_start_year"].isin([c for c in CUTOFF_YEARS if c < sy])).to_numpy()
        if prev_mask.sum() > 0:
            y_prev = y_all[prev_mask]
            for m in BASE_MODELS:
                P_prev = raw[m][prev_mask]
                ts = TemperatureScaler().fit(P_prev, y_prev)
                dc = DirichletCalibrator(reg=dir_reg).fit(P_prev, y_prev)
                temp[m][target_mask] = ts.transform(preds[m])
                dirp[m][target_mask] = dc.transform(preds[m])
                cal_params[m][str(sy)] = {"temperature": ts.T, "dirichlet_W": dc.W.tolist(), "dirichlet_b": dc.b.tolist(),
                                          "n_calibration_rows": int(prev_mask.sum())}
        else:
            temp[m][target_mask] = preds[m]
            dirp[m][target_mask] = preds[m]

        # ---- meta-stack (OOF calibrated) ----
        if sy >= OOS_YEARS[0]:
            train_rows = prev_mask & np.all([~np.isnan(raw[m][:, 0]) for m in BASE_MODELS], axis=0)
            Xtr_stack = np.hstack([to_logits(raw[m][train_rows]) for m in BASE_MODELS])
            y_stack = y_all[train_rows]
            Xte_stack = np.hstack([to_logits(preds[m]) for m in BASE_MODELS])
            meta_seed = int(seeds.get("meta_stack", 6)) + sy
            stacker = LogisticRegression(C=1.0, max_iter=400, solver="lbfgs", random_state=meta_seed)
            stacker.fit(Xtr_stack, y_stack)
            p_meta = stacker.predict_proba(Xte_stack)
            raw["meta_stack"][target_mask] = p_meta

            if sy == OOS_YEARS[0]:
                # calibrate meta on 5-fold OOF stack predictions inside the burn-in season
                kf = KFold(n_splits=5, shuffle=True, random_state=int(seeds.get("meta_stack", 6)))
                oof = np.zeros((len(y_stack), 3))
                for tr_idx, va_idx in kf.split(Xtr_stack):
                    st = LogisticRegression(C=1.0, max_iter=400, solver="lbfgs", random_state=meta_seed)
                    st.fit(Xtr_stack[tr_idx], y_stack[tr_idx])
                    oof[va_idx] = st.predict_proba(Xtr_stack[va_idx])
                ts = TemperatureScaler().fit(oof, y_stack)
                dc = DirichletCalibrator(reg=dir_reg).fit(oof, y_stack)
                cal_note = "temperature/dirichlet fitted on 5-fold OOF stack predictions in burn-in season"
                n_cal_meta = len(y_stack)
            else:
                meta_prev = prev_mask & ~np.isnan(raw["meta_stack"][:, 0])
                ts = TemperatureScaler().fit(raw["meta_stack"][meta_prev], y_all[meta_prev])
                dc = DirichletCalibrator(reg=dir_reg).fit(raw["meta_stack"][meta_prev], y_all[meta_prev])
                cal_note = "temperature/dirichlet fitted on prior OOS meta-stack predictions"
                n_cal_meta = int(meta_prev.sum())
            temp["meta_stack"][target_mask] = ts.transform(p_meta)
            dirp["meta_stack"][target_mask] = dc.transform(p_meta)
            cal_params["meta_stack"][str(sy)] = {
                "temperature": ts.T, "dirichlet_W": dc.W.tolist(), "dirichlet_b": dc.b.tolist(),
                "n_calibration_rows": n_cal_meta, "note": cal_note,
                "stacker_coef": stacker.coef_.tolist(), "stacker_intercept": stacker.intercept_.tolist(),
            }
            log.info("arena.cutoff.stack", year=sy, seconds=round(time.time() - t_sy, 1), T=round(ts.T, 4))
        log.info("arena.cutoff.done", year=sy, seconds=round(time.time() - t_sy, 1))

    save_json(cal_params, lh.path("models", "calibration_params.json"))

    # ------------------------------------------------------------------
    # OOS evaluation frame (2021..2025 start years)
    # ------------------------------------------------------------------
    oos_mask = df["season_start_year"].isin(OOS_YEARS).to_numpy()
    oos = df.loc[oos_mask].reset_index(drop=True)
    assert len(oos) > 0
    for m in ALL_MODELS:
        assert not np.isnan(raw[m][oos_mask]).any(), f"missing raw predictions for {m}"
        assert not np.isnan(temp[m][oos_mask]).any(), f"missing calibrated predictions for {m}"
        assert not np.isnan(dirp[m][oos_mask]).any(), f"missing dirichlet predictions for {m}"

    base_cols = ["match_id", "league_code", "season_label", "season_start_year", "date", "home_team", "away_team", "y"]
    pred_frames = []
    for m in ALL_MODELS:
        f = oos[base_cols].copy()
        f["model"] = m
        for variant, store in [("raw", raw), ("cal", temp), ("dir", dirp)]:
            P = store[m][oos_mask]
            f[f"p_home_{variant}"] = P[:, 0]
            f[f"p_draw_{variant}"] = P[:, 1]
            f[f"p_away_{variant}"] = P[:, 2]
        pred_frames.append(f)
    predictions = pd.concat(pred_frames, ignore_index=True)
    write_parquet(predictions, lh.path("models", "arena_predictions.parquet"))

    # ------------------------------------------------------------------
    # Leaderboard + calibration variants + per-league / per-season
    # ------------------------------------------------------------------
    lb_rows, calvar_rows = [], []
    reliability_frames = []
    league_rows, season_rows = [], []
    for m in ALL_MODELS:
        sub = predictions[predictions["model"] == m]
        for variant, name in [("raw", "raw"), ("cal", "temperature"), ("dir", "dirichlet")]:
            cols = [f"p_home_{variant}", f"p_draw_{variant}", f"p_away_{variant}"]
            met = evaluate_predictions(sub[cols].to_numpy(), sub["y"].to_numpy())
            calvar_rows.append({"model": m, "variant": name, **met})
        # main leaderboard row: raw and calibrated (temperature) + dirichlet
        met_raw = evaluate_predictions(sub[[f"p_{k}_raw" for k in ["home", "draw", "away"]]].to_numpy(), sub["y"].to_numpy())
        met_cal = evaluate_predictions(sub[[f"p_{k}_cal" for k in ["home", "draw", "away"]]].to_numpy(), sub["y"].to_numpy())
        met_dir = evaluate_predictions(sub[[f"p_{k}_dir" for k in ["home", "draw", "away"]]].to_numpy(), sub["y"].to_numpy())
        row = {"model": m}
        for k, v in met_raw.items():
            row[f"raw_{k}"] = v
        for k, v in met_cal.items():
            row[k] = v
        for k, v in met_dir.items():
            row[f"dir_{k}"] = v
        lb_rows.append(row)
        rc = reliability_curve(sub[[f"p_{k}_cal" for k in ["home", "draw", "away"]]].to_numpy(), sub["y"].to_numpy(), n_bins=12)
        rc["model"] = m
        reliability_frames.append(rc)
    leaderboard = pd.DataFrame(lb_rows).sort_values("rps").reset_index(drop=True)
    leaderboard["rank"] = np.arange(1, len(leaderboard) + 1)
    leaderboard = leaderboard[["rank", "model"] + [c for c in leaderboard.columns if c not in ("rank", "model")]]
    write_parquet(leaderboard, lh.path("models", "arena_leaderboard.parquet"))
    write_parquet(pd.DataFrame(calvar_rows), lh.path("models", "calibration_variants.parquet"))
    write_parquet(pd.concat(reliability_frames, ignore_index=True), lh.path("models", "arena_reliability.parquet"))

    for m in ALL_MODELS:
        sub = predictions[predictions["model"] == m]
        lm = per_league_metrics(sub, [f"p_{k}_cal" for k in ["home", "draw", "away"]])
        lm["model"] = m
        raw_lm = per_league_metrics(sub, [f"p_{k}_raw" for k in ["home", "draw", "away"]])
        lm = lm.merge(raw_lm[["league_code", "rps", "logloss", "brier", "accuracy"]].rename(
            columns={"rps": "rps_raw", "logloss": "logloss_raw", "brier": "brier_raw", "accuracy": "accuracy_raw"}), on="league_code")
        league_rows.append(lm)
        sm = per_season_metrics(sub, [f"p_{k}_cal" for k in ["home", "draw", "away"]])
        sm["model"] = m
        season_rows.append(sm)
    league_metrics = pd.concat(league_rows, ignore_index=True)
    write_parquet(league_metrics, lh.path("models", "arena_league_metrics.parquet"))
    write_parquet(pd.concat(season_rows, ignore_index=True), lh.path("models", "arena_season_metrics.parquet"))

    # ------------------------------------------------------------------
    # Goal-level metrics (Poisson deviance / MAE) for goal-expectation models
    # ------------------------------------------------------------------
    goal_rows = []
    for m, (lh_arr, la_arr) in goal.items():
        lh_o = lh_arr[oos_mask]
        la_o = la_arr[oos_mask]
        ok = ~np.isnan(lh_o)
        fh = oos["fthg"].to_numpy(dtype=float)[ok]
        fa = oos["ftag"].to_numpy(dtype=float)[ok]
        dev = np.concatenate([poisson_deviance(fh, lh_o[ok]), poisson_deviance(fa, la_o[ok])])
        goal_rows.append({
            "model": m, "n": int(ok.sum()),
            "poisson_deviance": float(dev.mean()),
            "mae_home_goals": mae(fh, lh_o[ok]), "mae_away_goals": mae(fa, la_o[ok]),
            "mae_goals": float(0.5 * (mae(fh, lh_o[ok]) + mae(fa, la_o[ok]))),
            "mean_lambda_home": float(lh_o[ok].mean()), "mean_lambda_away": float(la_o[ok].mean()),
            "mean_actual_home": float(fh.mean()), "mean_actual_away": float(fa.mean()),
        })
    goal_metrics = pd.DataFrame(goal_rows)
    write_parquet(goal_metrics, lh.path("models", "goal_metrics.parquet"))

    # ------------------------------------------------------------------
    # Diebold-Mariano (HAC) + block bootstrap + BH FDR
    # ------------------------------------------------------------------
    hac_lag = int(dm_cfg.get("hac_lag", 10))
    n_boot = int(dm_cfg.get("bootstrap_reps", 400))
    block_len = int(dm_cfg.get("block_length", 20))
    order = np.lexsort((oos["match_id"].to_numpy(), oos["date"].to_numpy()))
    losses: dict[str, dict[str, np.ndarray]] = {}
    for variant in ["raw", "cal"]:
        losses[variant] = {}
        for m in ALL_MODELS:
            P = predictions.loc[predictions["model"] == m, [f"p_{k}_{variant}" for k in ["home", "draw", "away"]]].to_numpy()
            losses[variant][m] = rank_probability_score(P, predictions.loc[predictions["model"] == m, "y"].to_numpy())[order]
    dm_rows = []
    pairs = list(itertools.combinations(ALL_MODELS, 2))
    for variant in ["raw", "cal"]:
        p_dm, p_bs = [], []
        rows_v = []
        for pi, (a, b) in enumerate(pairs):
            la, lb = losses[variant][a], losses[variant][b]
            d = la - lb
            stat, pval = dm_hac_test(d, lag=hac_lag)
            seed_b = 1000 + 37 * pi + (0 if variant == "raw" else 7919)
            diff, lo, hi, pboot = block_bootstrap_mean(d, block_len=block_len, n_boot=n_boot, seed=seed_b)
            rows_v.append({
                "variant": "raw" if variant == "raw" else "calibrated",
                "model_a": a, "model_b": b,
                "mean_rps_a": float(la.mean()), "mean_rps_b": float(lb.mean()),
                "mean_diff_a_minus_b": float(d.mean()),
                "dm_stat": stat, "p_value_dm": pval,
                "boot_ci_low": lo, "boot_ci_high": hi, "p_value_boot": pboot,
                "n_matches": int(len(d)),
                "a_better_on_mean": bool(d.mean() < 0),
            })
            p_dm.append(pval)
            p_bs.append(pboot)
        q_dm = bh_fdr(np.asarray(p_dm))
        q_bs = bh_fdr(np.asarray(p_bs))
        for r, qd, qb in zip(rows_v, q_dm, q_bs):
            r["q_value_dm_fdr"] = float(qd)
            r["q_value_boot_fdr"] = float(qb)
            r["significant_dm_fdr_05"] = bool(qd < 0.05)
            r["significant_boot_fdr_05"] = bool(qb < 0.05)
            dm_rows.append(r)
    dm_tests = pd.DataFrame(dm_rows)
    write_parquet(dm_tests, lh.path("models", "dm_tests.parquet"))

    # ------------------------------------------------------------------
    # Split conformal (90% / 95%) on per-season random halves, LAC + APS
    # ------------------------------------------------------------------
    target_cov = [float(c) for c in cfg.calibration.get("target_coverages", [0.9, 0.95])] if isinstance(cfg.calibration, dict) else [0.9, 0.95]
    conformal_rows = []
    season_arr = oos["season_label"].to_numpy()
    rng = np.random.default_rng(20261225)
    halves_cal = np.zeros(len(oos), dtype=bool)
    for sl in np.unique(season_arr):
        idx = np.where(season_arr == sl)[0]
        perm = rng.permutation(idx)
        halves_cal[perm[: len(perm) // 2]] = True
    halves_test = ~halves_cal
    for m in ALL_MODELS:
        sub = predictions[predictions["model"] == m]
        P = sub[[f"p_{k}_cal" for k in ["home", "draw", "away"]]].to_numpy()
        yy = sub["y"].to_numpy()
        P_cal, y_cal = P[halves_cal], yy[halves_cal]
        P_te, y_te = P[halves_test], yy[halves_test]
        for alpha in [1.0 - c for c in target_cov]:
            q_lac = conformal_lac_threshold(P_cal, y_cal, alpha)
            sets_lac = lac_sets(P_te, q_lac)
            ev_lac = evaluate_sets(sets_lac, y_te)
            q_aps = conformal_aps_threshold(P_cal, y_cal, alpha)
            sets_aps = aps_sets(P_te, q_aps)
            ev_aps = evaluate_sets(sets_aps, y_te)
            for method, q, ev in [("LAC", q_lac, ev_lac), ("APS", q_aps, ev_aps)]:
                conformal_rows.append({
                    "model": m, "method": method, "target_coverage": 1.0 - alpha, "alpha": alpha,
                    "q": float(q), "empirical_coverage": ev["coverage"], "avg_set_size": ev["avg_set_size"],
                    "singleton_share": ev["singleton_share"], "n_cal": int(len(y_cal)), "n_test": ev["n"],
                })
    conformal = pd.DataFrame(conformal_rows)
    write_parquet(conformal, lh.path("models", "conformal_sets.parquet"))

    # ------------------------------------------------------------------
    # Reports + summary
    # ------------------------------------------------------------------
    cal_report = {
        "generated_at": utc_now(),
        "dirichlet_reg": dir_reg,
        "method": "Walk-forward post-hoc calibration: for cutoff season s, temperature and Dirichlet vector scalers are fitted on all prior out-of-sample cutoffs (burn-in 2020/21 for the first OOS season). Meta-stack for the first OOS season uses 5-fold OOF stack predictions within the burn-in season.",
        "params": cal_params,
        "comparison": pd.DataFrame(calvar_rows).to_dict(orient="records"),
    }
    save_json(cal_report, lh.path("models", "calibration_report.json"))

    conformal_report = {
        "generated_at": utc_now(),
        "split": "Per OOS season, a seeded random 50/50 split of matches into calibration and test halves; calibration halves are pooled across the five OOS seasons, conformal quantiles fitted on the calibration halves and coverage measured on the held-out halves.",
        "target_coverages": target_cov,
        "n_cal": int(halves_cal.sum()), "n_test": int(halves_test.sum()),
        "results": conformal_rows,
    }
    save_json(conformal_report, lh.path("models", "conformal_report.json"))

    top = leaderboard.head(1).iloc[0].to_dict()
    summary = {
        "generated_at": utc_now(),
        "n_matches_total": int(n),
        "n_oos_matches": int(len(oos)),
        "oos_years": OOS_YEARS,
        "burnin_year": BURNIN_YEAR,
        "oos_years_note": "European seasons 2021/22-2025/26 and calendar-year leagues seasons 2021-2025 (all selected by season_start_year).",
        "models": ALL_MODELS,
        "n_features": len(FEATURE_COLUMNS),
        "leaderboard": leaderboard[["rank", "model", "rps", "logloss", "brier", "ece", "accuracy", "raw_rps", "raw_logloss", "dir_rps", "dir_logloss"]].to_dict(orient="records"),
        "winner_by_rps": str(top["model"]),
        "winner_rps": float(top["rps"]),
        "goal_metrics": goal_metrics.to_dict(orient="records"),
        "dm_significant_pairs_calibrated_fdr_05": int(dm_tests[(dm_tests.variant == "calibrated") & dm_tests.significant_dm_fdr_05].shape[0]),
        "dm_n_pairs": len(pairs),
        "conformal_summary": conformal.groupby(["method", "target_coverage"])[["empirical_coverage", "avg_set_size"]].mean().reset_index().to_dict(orient="records"),
        "timings_seconds": {k: round(v, 1) for k, v in timings.items()},
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {},
    }
    for rel in ["arena_predictions.parquet", "arena_leaderboard.parquet", "arena_league_metrics.parquet",
                "arena_season_metrics.parquet", "dm_tests.parquet", "conformal_sets.parquet", "goal_metrics.parquet"]:
        summary["sha256"][rel] = sha256_file(lh.path("models", rel))
    save_json(summary, lh.path("models", "arena_summary.json"))

    manifest = load_json(cfg.artifact("run_manifest.json"))
    manifest.setdefault("artifacts", {})
    for rel, meta in [
        ("models/arena_predictions.parquet", len(predictions)),
        ("models/arena_leaderboard.parquet", len(leaderboard)),
        ("models/arena_league_metrics.parquet", len(league_metrics)),
        ("models/dm_tests.parquet", len(dm_tests)),
        ("models/conformal_sets.parquet", len(conformal)),
    ]:
        manifest["artifacts"][rel] = {"rows": int(meta), "sha256": sha256_file(cfg.artifact(*rel.split("/")))}
    manifest.setdefault("phases", {})["arena"] = {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"n_oos_matches": int(len(oos)), "winner": summary["winner_by_rps"],
                    "winner_rps": summary["winner_rps"], "seconds": round(time.time() - t0, 1)},
    }
    save_json(manifest, cfg.artifact("run_manifest.json"))
    lh.refresh_views()
    log.info("arena.done", winner=summary["winner_by_rps"], rps=round(summary["winner_rps"], 5), seconds=summary["runtime_seconds"])
    return summary


def print_arena_summary(summary: dict) -> None:
    lb = pd.DataFrame(summary["leaderboard"])
    print("\nPHASE 3 - MODEL ARENA LEADERBOARD (OOS 2021/22-2025/26; n =", summary["n_oos_matches"], "matches)")
    cols = ["rank", "model", "rps", "logloss", "brier", "ece", "accuracy", "raw_rps", "raw_logloss", "dir_rps", "dir_logloss"]
    print(lb[cols].to_string(index=False, float_format=lambda v: f"{v:.5f}"))
    print("\nGoal-expectation metrics:")
    gm = pd.DataFrame(summary["goal_metrics"])
    print(gm[["model", "poisson_deviance", "mae_goals", "mean_lambda_home", "mean_lambda_away", "mean_actual_home", "mean_actual_away"]].to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print("\nDM FDR-significant pairs (calibrated RPS):", summary["dm_significant_pairs_calibrated_fdr_05"], "of", summary["dm_n_pairs"])
    print("Conformal (mean over models):")
    print(pd.DataFrame(summary["conformal_summary"]).to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print("Timings:", summary["timings_seconds"], "| total:", summary["runtime_seconds"], "s")
