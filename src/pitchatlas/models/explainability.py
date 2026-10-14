"""SHAP explainability and feature importance for the GBDT family (final refit)."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.features.causal_store import FEATURE_COLUMNS
from pitchatlas.ingest.lakehouse import Lakehouse, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.models.arena import _gbdt_model, load_arena_frame
from pitchatlas.utils import load_json, save_json, sha256_file, update_json_section, utc_now, write_parquet

log = get_logger("pitchatlas.models.explainability")


def _normalise_shap(sv: Any, n: int, f: int) -> np.ndarray:
    """Return SHAP values as array (n, f, 3)."""
    if isinstance(sv, list):
        return np.stack([np.asarray(a, dtype=float) for a in sv], axis=-1)
    arr = np.asarray(sv, dtype=float)
    if arr.ndim == 3:
        if arr.shape == (n, f, 3):
            return arr
        if arr.shape == (3, n, f):
            return np.transpose(arr, (1, 2, 0))
        if arr.shape == (n, 3, f):
            return np.transpose(arr, (0, 2, 1))
        return arr
    if arr.ndim == 2:
        return arr[:, :, None]
    raise ValueError(f"unexpected SHAP shape {arr.shape}")


def run_explainability(cfg: PipelineConfig | None = None, n_explain: int = 1500, force: bool = False) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    out_json = lh.path("models", "shap_report.json")
    if out_json.exists() and not force:
        rep = load_json(out_json)
        if rep.get("status") == "ok":
            return rep

    df = load_arena_frame(cfg)
    train = df[df["season_start_year"] <= 2023].reset_index(drop=True)
    explain_pool = df[df["season_start_year"] == 2024].reset_index(drop=True)
    rng = np.random.default_rng(20261225)
    pick = rng.choice(len(explain_pool), size=min(n_explain, len(explain_pool)), replace=False)
    pick.sort()
    Xs = explain_pool.iloc[pick][FEATURE_COLUMNS].reset_index(drop=True)

    log.info("explain.train_final_gbdt", n_train=len(train))
    seed = int(cfg.arena.get("seeds", {}).get("gbdt", 4))
    model = _gbdt_model(cfg, seed)
    model.fit(train[FEATURE_COLUMNS], train["y"].to_numpy())
    booster = model.booster_
    booster_text = booster.model_to_string()
    lh.path("models", "gbdt_final.txt").write_text(booster_text, encoding="utf-8")
    save_json({"features": FEATURE_COLUMNS, "train_rows": int(len(train)),
               "train_seasons": "all seasons with season_start_year <= 2023",
               "explain_season": "season_start_year == 2024"}, lh.path("models", "gbdt_final_meta.json"))

    # ---- feature importance (gain) ----
    gain = booster.feature_importance(importance_type="gain")
    split = booster.feature_importance(importance_type="split")
    fi = pd.DataFrame({"feature": FEATURE_COLUMNS, "gain": gain.astype(float), "split": split.astype(int)})
    fi["gain_share"] = fi["gain"] / fi["gain"].sum()
    fi = fi.sort_values("gain", ascending=False).reset_index(drop=True)
    write_parquet(fi, lh.path("models", "feature_importance.parquet"))

    # ---- SHAP ----
    status, error = "ok", None
    try:
        import shap

        explainer = shap.TreeExplainer(model)
        sv_raw = explainer.shap_values(Xs, check_additivity=False)
        sv = _normalise_shap(sv_raw, len(Xs), len(FEATURE_COLUMNS))
        rows = []
        for j, f in enumerate(FEATURE_COLUMNS):
            entry: dict[str, Any] = {"feature": f}
            for k, cname in enumerate(["home", "draw", "away"]):
                entry[f"mean_abs_shap_{cname}"] = float(np.abs(sv[:, j, k]).mean())
                entry[f"mean_shap_{cname}"] = float(sv[:, j, k].mean())
            entry["mean_abs_shap"] = float(np.abs(sv[:, j, :]).mean())
            rows.append(entry)
        shap_df = pd.DataFrame(rows).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
        write_parquet(shap_df, lh.path("models", "shap_global.parquet"))
        # small per-sample table (first 400 explained matches) for dependence-style figures
        n_save = min(400, len(Xs))
        sample_rows = []
        for s_i in range(n_save):
            for j, f in enumerate(FEATURE_COLUMNS):
                sample_rows.append((int(pick[s_i]), f, float(Xs.iloc[s_i][f]), float(sv[s_i, j, 0]), float(sv[s_i, j, 1]), float(sv[s_i, j, 2])))
        shap_sample = pd.DataFrame(sample_rows, columns=["sample_pos", "feature", "value", "shap_home", "shap_draw", "shap_away"])
        write_parquet(shap_sample, lh.path("models", "shap_sample.parquet"))
        top = shap_df.head(15)[["feature", "mean_abs_shap", "mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away"]].to_dict(orient="records")
        mean_abs_total = float(shap_df["mean_abs_shap"].mean())
    except Exception as exc:  # pragma: no cover - defensive
        status, error = "failed", repr(exc)
        top, mean_abs_total = [], None
        log.warning("explain.shap_failed", error=error)

    # permutation-importance cross-check on the explained sample (subsample 600, 3 repeats)
    try:
        from sklearn.metrics import log_loss as sk_logloss

        perm_pool = explain_pool.iloc[pick[: min(600, len(pick))]]
        Xp = perm_pool[FEATURE_COLUMNS].reset_index(drop=True)
        yp = perm_pool["y"].to_numpy()
        base_ll = sk_logloss(yp, model.predict_proba(Xp), labels=[0, 1, 2])
        rng2 = np.random.default_rng(7)
        perm_rows = []
        for f in FEATURE_COLUMNS:
            deltas = []
            for _ in range(3):
                Xp2 = Xp.copy()
                Xp2[f] = rng2.permutation(Xp2[f].to_numpy())
                deltas.append(sk_logloss(yp, model.predict_proba(Xp2), labels=[0, 1, 2]) - base_ll)
            perm_rows.append({"feature": f, "perm_logloss_increase": float(np.mean(deltas))})
        perm_df = pd.DataFrame(perm_rows).sort_values("perm_logloss_increase", ascending=False).reset_index(drop=True)
        write_parquet(perm_df, lh.path("models", "permutation_importance.parquet"))
    except Exception as exc:  # pragma: no cover
        log.warning("explain.perm_failed", error=str(exc))

    report = {
        "generated_at": utc_now(),
        "status": status,
        "error": error,
        "n_train_rows": int(len(train)),
        "n_explain_rows": int(len(Xs)),
        "explain_season": "season_start_year == 2024 (out-of-training)",
        "shap_global_parquet": "artifacts/models/shap_global.parquet",
        "top15_features": top,
        "mean_abs_shap_all_features": mean_abs_total,
        "feature_importance_top10": fi.head(10)[["feature", "gain_share", "split"]].to_dict(orient="records"),
        "gbdt_final_booster_sha256": sha256_file(lh.path("models", "gbdt_final.txt")),
        "runtime_seconds": round(time.time() - t0, 1),
    }
    save_json(report, out_json)
    sig = phase_signature(cfg, extra={"phase": "explainability_v1"}, upstream=["models/gbdt_final.txt"])
    update_json_section(cfg.artifact("run_manifest.json"), "phases.explainability", {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"status": status, "n_explain": int(len(Xs)), "seconds": report["runtime_seconds"]},
    })
    log.info("explain.done", status=status, seconds=report["runtime_seconds"])
    return report
