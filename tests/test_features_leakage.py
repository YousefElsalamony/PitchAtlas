"""Causal feature store, leakage firewall and chronological split monotonicity."""

from __future__ import annotations

import pandas as pd
import pyarrow.parquet as pq

from pitchatlas.features.causal_store import AUDIT_COLUMNS, FEATURE_COLUMNS, KEY_COLUMNS
from pitchatlas.features.leakage_guard import BANNED_TARGETS, check_forbidden_columns, check_temporal_guard
from pitchatlas.ingest.contracts import forbidden_pattern


def test_feature_manifest_matches_columns(json_loader):
    manifest = json_loader("features/feature_manifest.json")
    assert manifest["n_rows"] == 296196
    assert manifest["n_features"] == 59
    assert manifest["features"] == FEATURE_COLUMNS
    assert manifest["key_columns"] == KEY_COLUMNS
    assert manifest["audit_columns"] == AUDIT_COLUMNS
    assert manifest["missing_values"] == {}
    assert manifest["leakage_guard_passed"] is True


def test_feature_target_keys_and_dates_align(features_slim, targets, cfg, root):
    assert len(features_slim) == len(targets) == 296196
    assert set(features_slim["match_id"]) == set(targets["match_id"])
    f = features_slim.set_index("match_id").sort_index()
    t = targets.set_index("match_id").sort_index()
    assert (f["date"] == t["date"]).all()
    assert (f["league_code"] == t["league_code"]).all()
    assert targets["fthg"].notna().all() and targets["ftag"].notna().all()
    assert set(targets["ftr"].unique()) == {"H", "D", "A"}
    # feature store holds no scoreline or result column outside the target table
    feature_cols = pq.ParquetFile(root / cfg.artifact("features", "features.parquet")).schema_arrow.names
    assert not (set(feature_cols) & BANNED_TARGETS)
    assert all(forbidden_pattern().search(c) is None for c in feature_cols)
    target_cols = pq.ParquetFile(root / cfg.artifact("features", "targets.parquet")).schema_arrow.names
    assert len(target_cols) == 28
    assert {"match_id", "fthg", "ftag", "ftr"}.issubset(target_cols)


def test_temporal_guard_holds_on_full_feature_store(features_slim):
    direct = check_temporal_guard(features_slim)
    assert direct["passed"] is True
    assert direct["n_rows"] == 296196
    assert direct["home_last_after_or_equal_match"] == 0
    assert direct["away_last_after_or_equal_match"] == 0
    dates = pd.to_datetime(features_slim["date"])
    for side in ("home", "away"):
        last = pd.to_datetime(features_slim[f"{side}_last_match_date"])
        assert int((last.notna() & (last >= dates)).sum()) == 0
        assert last.dropna().max() < dates.max()


def test_leakage_guard_report_all_checks_pass(json_loader):
    report = json_loader("features/leakage_guard_report.json")
    assert report["all_passed"] is True
    assert report["n_features"] == 59
    assert report["n_feature_rows"] == 296196
    assert report["features"] == FEATURE_COLUMNS

    temporal = report["temporal_guard"]
    assert temporal["passed"] is True
    assert temporal["n_rows"] == 296196
    assert temporal["home_last_after_or_equal_match"] == 0
    assert temporal["away_last_after_or_equal_match"] == 0
    assert "strictly earlier" in temporal["rule"]

    self_row = report["self_row_invariance"]
    assert self_row["passed"] is True
    assert self_row["self_row_max_abs_diff"] == 0.0
    assert self_row["subsequent_rows_max_abs_diff"] > 0.0
    assert self_row["n_features"] == 59
    assert self_row["match_id"].startswith("E0_")

    future = report["future_perturbation"]
    assert future["passed"] is True
    assert future["cutoff_date"] == "2023-01-01"
    assert future["past_rows_max_abs_diff"] == 0.0
    assert future["future_rows_max_abs_diff"] > 0.0
    assert future["leagues"] == ["E0", "D1", "SP1"]
    assert future["n_past_rows"] + future["n_future_rows_perturbed"] == future["n_rows_subset"]

    scan = report["forbidden_feature_scan"]
    assert scan == {"passed": True, "n_checked": 59, "hits": []}
    assert check_forbidden_columns(FEATURE_COLUMNS)["passed"] is True

    canary = report["target_shuffle_canary"]
    assert canary["passed"] is True
    assert canary["aligned_rps"] < canary["shuffled_rps"] - 0.003
    assert canary["aligned_logloss"] < canary["shuffled_logloss"] - 0.02
    assert canary["shuffled_logloss"] > 1.05
    assert canary["aligned_rps"] == 0.20983
    assert canary["shuffled_rps"] == 0.22912
    assert canary["aligned_logloss"] == 1.02271
    assert canary["shuffled_logloss"] == 1.07892
    assert canary["n_train"] == 59295 and canary["n_test"] == 40782


def test_target_shuffle_guard_flags_banned_names():
    term = next(iter(sorted(BANNED_TARGETS)))
    result = check_forbidden_columns(list(FEATURE_COLUMNS) + [term])
    assert result["passed"] is False
    assert term in result["hits"]


def test_chronological_split_monotonicity(arena_predictions, targets, json_loader):
    arena = json_loader("models/arena_summary.json")
    assert arena["n_matches_total"] == 296196
    assert arena["n_oos_matches"] == 62130
    assert arena["burnin_year"] == 2020
    assert arena["oos_years"] == [2021, 2022, 2023, 2024, 2025]
    assert sorted(arena_predictions["season_start_year"].unique().tolist()) == arena["oos_years"]
    assert int((arena_predictions["season_start_year"] <= arena["burnin_year"]).sum()) == 0
    per_model_year = arena_predictions.groupby(["model", "season_start_year"]).size().unstack(fill_value=0)
    assert len(per_model_year) == 6
    assert per_model_year.nunique(axis=0).eq(1).all()
    assert int(per_model_year.iloc[0].sum()) == arena["n_oos_matches"]
    assert arena_predictions["match_id"].nunique() == arena["n_oos_matches"]
    oos_ids = set(arena_predictions["match_id"].astype(str))
    eligible = set(targets[targets["season_start_year"].isin(arena["oos_years"])]["match_id"].astype(str))
    assert oos_ids == eligible
    assert arena_predictions["y"].between(0, 2).all()


def test_training_period_precedes_evaluation_years(targets):
    years = sorted(targets["season_start_year"].unique().tolist())
    assert years[0] == 1995 and years[-1] == 2026
    train = targets["season_start_year"] < 2021
    oos = targets["season_start_year"] >= 2021
    assert train.sum() + oos.sum() == len(targets)
    assert pd.to_datetime(targets.loc[train, "date"]).max() < pd.to_datetime(targets.loc[oos, "date"]).min() + pd.Timedelta(days=370)
