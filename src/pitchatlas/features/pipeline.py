"""Feature store build orchestration + leakage firewall gate."""

from __future__ import annotations

import time

import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.features.causal_store import (
    FEATURE_COLUMNS,
    KEY_COLUMNS,
    assert_feature_contract,
    build_causal_features,
)
from pitchatlas.features.leakage_guard import run_leakage_guard
from pitchatlas.ingest.entity_resolution import attach_team_ids
from pitchatlas.ingest.lakehouse import Lakehouse, is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.utils import load_json, save_json, sha256_file, update_json_section, utc_now, write_parquet

log = get_logger("pitchatlas.features.pipeline")


def load_silver_with_ids(cfg: PipelineConfig) -> pd.DataFrame:
    df = pd.read_parquet(cfg.artifact("silver", "matches.parquet"))
    df["date"] = pd.to_datetime(df["date"])
    return attach_team_ids(df)


def run_features(cfg: PipelineConfig | None = None, force: bool = False, run_guard: bool = True) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "features_v1"}, upstream=["silver/matches.parquet"])
    required = ["features/features.parquet", "features/targets.parquet", "features/feature_manifest.json", "features/leakage_guard_report.json"]
    if not force and is_fresh(cfg, "features", sig, required):
        log.info("features.cached", signature=sig[:12])
        return load_json(cfg.artifact("features", "feature_manifest.json"))

    log.info("features.start")
    lh = Lakehouse(cfg)
    silver = load_silver_with_ids(cfg)
    feats = build_causal_features(silver, cfg.ratings)
    assert_feature_contract(feats)

    targets = silver[["match_id", "league_code", "season_label", "season_start_year", "date", "home_team", "away_team",
                      "fthg", "ftag", "ftr", "hthg", "htag", "htr", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af",
                      "hy", "ay", "hr", "ar", "referee", "is_playoff_match", "is_partial_season"]].copy()
    write_parquet(feats, lh.path("features", "features.parquet"))
    write_parquet(targets, lh.path("features", "targets.parquet"))

    manifest = {
        "generated_at": utc_now(),
        "n_rows": int(len(feats)),
        "n_features": len(FEATURE_COLUMNS),
        "features": FEATURE_COLUMNS,
        "key_columns": KEY_COLUMNS,
        "audit_columns": ["home_last_match_date", "away_last_match_date"],
        "causality": "Features for match m are computed from matches strictly earlier than m in (date, kickoff_time, league_code, match_id) order. Targets are consumed to update state only AFTER the feature row is written.",
        "feature_groups": {
            "ratings": FEATURE_COLUMNS[:15], "golo": FEATURE_COLUMNS[15:23],
            "form": FEATURE_COLUMNS[23:45], "season_to_date": FEATURE_COLUMNS[45:53],
            "league_priors": FEATURE_COLUMNS[53:59], "context": FEATURE_COLUMNS[59:],
        },
        "missing_values": {c: int(feats[c].isna().sum()) for c in FEATURE_COLUMNS if feats[c].isna().any()},
        "sha256": {
            "features": sha256_file(lh.path("features", "features.parquet")),
            "targets": sha256_file(lh.path("features", "targets.parquet")),
        },
        "leakage_guard_passed": None,
    }

    if run_guard:
        report = run_leakage_guard(cfg, feats, targets)
        manifest["leakage_guard_passed"] = bool(report["all_passed"])

    save_json(manifest, lh.path("features", "feature_manifest.json"))
    update_json_section(cfg.artifact("run_manifest.json"), "phases.features", {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"rows": int(len(feats)), "n_features": len(FEATURE_COLUMNS), "seconds": round(time.time() - t0, 1)},
    })
    log.info("features.done", rows=len(feats), seconds=round(time.time() - t0, 1))
    return manifest


if __name__ == "__main__":
    t0 = time.time()
    m = run_features(get_config(), force=True)
    print("features done", m["n_rows"], "rows x", m["n_features"], "features in", round(time.time() - t0, 1), "s")
    print("leakage_guard_passed:", m["leakage_guard_passed"])
