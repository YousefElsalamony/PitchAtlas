"""Medallion lakehouse: Bronze -> Silver build, forensic remediation, DuckDB views and manifests.

Silver is the immutable, pure-football, contract-checked match table (296,196 rows) written
as both a single Parquet file and ``league_code``-partitioned Parquet, catalogued in DuckDB.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_canonical_map, get_config
from pitchatlas.ingest.contracts import SILVER_COLUMNS, assert_pure_football_columns, validate_silver
from pitchatlas.ingest.entity_resolution import (
    EntityResolver,
    apply_entity_resolution,
    build_team_registry,
    build_team_season_lineage,
)
from pitchatlas.ingest.euro_loader import load_euro_workbooks
from pitchatlas.ingest.extra_loader import load_extra_workbooks
from pitchatlas.logging import get_logger
from pitchatlas.utils import (
    load_json,
    save_json,
    sha256_df,
    sha256_file,
    sha256_text,
    update_json_section,
    utc_now,
    write_parquet,
)

log = get_logger("pitchatlas.lakehouse")


# ---------------------------------------------------------------------------
# Fingerprints / cache signatures
# ---------------------------------------------------------------------------
def data_files(cfg: PipelineConfig) -> list[Path]:
    euro = sorted(p for p in cfg.abs_euro_dir().iterdir() if p.is_file() and p.name.startswith("all-euro-data-"))
    extra = sorted(p for p in cfg.abs_extra_dir().iterdir() if p.is_file() and p.suffix.lower() == ".xlsx")
    return euro + extra


def compute_data_fingerprint(cfg: PipelineConfig) -> str:
    files = data_files(cfg)
    items = [f"{p.parent.name}/{p.name}:{sha256_file(p)}" for p in files]
    return sha256_text("\n".join(items))


def compute_config_hash(cfg: PipelineConfig) -> str:
    a = sha256_file(cfg.root / "configs" / "pipeline.yaml")
    b = sha256_file(cfg.root / "configs" / "team_canonical_map.yaml")
    return sha256_text(a + b)


def compute_code_hash(cfg: PipelineConfig) -> str:
    files = sorted((cfg.root / "src" / "pitchatlas").rglob("*.py"))
    return sha256_text("\n".join(f"{p.relative_to(cfg.root)}:{sha256_file(p)}" for p in files))


def phase_signature(cfg: PipelineConfig, extra: Any = None, upstream: list[str] | None = None) -> str:
    manifest = load_json(cfg.artifact("run_manifest.json")) if cfg.artifact("run_manifest.json").exists() else {}
    fp = manifest.get("fingerprints", {})
    payload = {
        "data": fp.get("data_fingerprint", ""),
        "config": fp.get("config_hash", ""),
        "code": compute_code_hash(cfg),
        "extra": extra,
    }
    if upstream:
        payload["upstream"] = {name: sha256_file(cfg.artifact(*name.split("/"))) for name in upstream if cfg.artifact(*name.split("/")).exists()}
    return sha256_text(str(sorted(payload.items(), key=lambda kv: kv[0])) + repr(payload["extra"]) + repr(payload.get("upstream")))


def is_fresh(cfg: PipelineConfig, phase: str, signature: str, required: list[str]) -> bool:
    manifest_path = cfg.artifact("run_manifest.json")
    if not manifest_path.exists():
        return False
    manifest = load_json(manifest_path)
    phases = manifest.get("phases", {})
    rec = phases.get(phase)
    if not rec or rec.get("signature") != signature:
        return False
    return all(cfg.artifact(*rel.split("/")).exists() for rel in required)


def mark_phase(cfg: PipelineConfig, phase: str, signature: str, summary: dict) -> None:
    update_json_section(cfg.artifact("run_manifest.json"), "phases", {
        **load_json(cfg.artifact("run_manifest.json")).get("phases", {}),
        phase: {"signature": signature, "completed_at": utc_now(), "summary": summary},
    })


def init_fingerprints(cfg: PipelineConfig) -> dict:
    path = cfg.artifact("run_manifest.json")
    existing = load_json(path) if path.exists() else {}
    fps = {
        "data_fingerprint": compute_data_fingerprint(cfg),
        "config_hash": compute_config_hash(cfg),
        "n_data_files": len(data_files(cfg)),
        "computed_at": utc_now(),
    }
    existing["fingerprints"] = fps
    existing.setdefault("project", {"name": cfg.project.name, "version": cfg.project.version})
    save_json(existing, path)
    return fps


# ---------------------------------------------------------------------------
# Lakehouse IO + DuckDB catalog
# ---------------------------------------------------------------------------
class Lakehouse:
    """Read/write helpers around the artifacts directory + DuckDB catalog."""

    def __init__(self, cfg: PipelineConfig | None = None):
        self.cfg = cfg or get_config()
        self.artifacts = self.cfg.root / self.cfg.paths.artifacts_dir
        self.artifacts.mkdir(parents=True, exist_ok=True)

    def path(self, *parts: str) -> Path:
        p = self.artifacts.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def write(self, df: pd.DataFrame, *parts: str) -> Path:
        return write_parquet(df, self.path(*parts))

    def read(self, *parts: str, columns: list[str] | None = None) -> pd.DataFrame:
        return pd.read_parquet(self.path(*parts), engine="pyarrow", columns=columns)

    def exists(self, *parts: str) -> bool:
        return self.path(*parts).exists()

    def connect(self):
        import duckdb

        return duckdb.connect(str(self.path("pitchatlas.duckdb")))

    def refresh_views(self) -> list[str]:
        """Register every Parquet artifact as a DuckDB view for SQL access."""
        specs: dict[str, str] = {
            "silver_matches": "silver/matches.parquet",
            "silver_teams": "silver/teams.parquet",
            "silver_lineage": "silver/team_season_lineage.parquet",
            "silver_reconciliation": "silver/reconciliation.parquet",
            "silver_quarantined": "audit/quarantined_matches.parquet",
            "gold_matches": "gold/matches_enriched.parquet",
            "gold_ratings_history": "gold/ratings_history.parquet",
            "gold_glicko_history": "gold/glicko_history.parquet",
            "gold_pi_history": "gold/pi_history.parquet",
            "gold_team_ratings": "gold/team_ratings_latest.parquet",
            "gold_league_hfa": "gold/league_hfa_history.parquet",
            "gold_league_hfa_latest": "gold/league_hfa_latest.parquet",
            "gold_league_season_ratings": "gold/league_season_ratings.parquet",
            "gold_dc_params": "gold/dc_league_params.parquet",
            "gold_match_rating_diagnostics": "gold/match_rating_diagnostics.parquet",
            "features": "features/features.parquet",
            "features_targets": "features/targets.parquet",
            "arena_leaderboard": "models/arena_leaderboard.parquet",
            "arena_league_metrics": "models/arena_league_metrics.parquet",
            "arena_season_metrics": "models/arena_season_metrics.parquet",
            "arena_predictions": "models/arena_predictions.parquet",
            "arena_reliability": "models/arena_reliability.parquet",
            "calibration_variants": "models/calibration_variants.parquet",
            "conformal_sets": "models/conformal_sets.parquet",
            "dm_tests": "models/dm_tests.parquet",
            "goal_metrics": "models/goal_metrics.parquet",
            "feature_importance": "models/feature_importance.parquet",
            "permutation_importance": "models/permutation_importance.parquet",
            "shap_global": "models/shap_global.parquet",
            "live_season_simulations": "simulation/live_season_simulations.parquet",
            "live_at_stake": "simulation/live_at_stake.parquet",
            "live_position_distributions": "simulation/live_position_distributions.parquet",
            "live_remaining_fixtures": "simulation/live_remaining_fixtures.parquet",
            "historical_season_simulations": "simulation/historical_season_simulations.parquet",
            "historical_at_stake": "simulation/historical_at_stake.parquet",
            "historical_position_distributions": "simulation/historical_position_distributions.parquet",
            "backvalidation": "simulation/backvalidation.parquet",
            "counterfactual_effects": "simulation/counterfactual_effects.parquet",
            "counterfactual_aggregate": "simulation/counterfactual_aggregate.parquet",
            "research_home_advantage_season": "research/home_advantage_season.parquet",
            "research_home_advantage_league_trends": "research/home_advantage_league_trends.parquet",
            "research_covid_forest": "research/covid_forest.parquet",
            "research_var_adoption_did": "research/var_adoption_did.parquet",
            "research_var_event_study": "research/var_event_study.parquet",
            "research_five_subs_did": "research/five_subs_did.parquet",
            "research_five_subs_event_study": "research/five_subs_event_study.parquet",
            "research_referee_lab_referees": "research/referee_lab_referees.parquet",
            "research_promotion_event_study": "research/promotion_event_study.parquet",
            "research_promotion_event_records": "research/promotion_event_records.parquet",
        }
        con = self.connect()
        created: list[str] = []
        for name, rel in specs.items():
            path = self.artifacts / rel
            if path.exists():
                posix = str(path).replace("\\", "/")
                con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{posix}')")
                created.append(name)
        con.close()
        return created

    def query(self, sql: str) -> pd.DataFrame:
        con = self.connect()
        try:
            return con.execute(sql).df()
        finally:
            con.close()


# ---------------------------------------------------------------------------
# Phase 1: Silver build
# ---------------------------------------------------------------------------
PRE_SILVER_COLS = [
    "league_code", "country", "continent", "tier", "season_label", "season_start_year",
    "is_partial_season", "is_playoff_match", "date", "kickoff_time", "home_team", "away_team",
    "fthg", "ftag", "ftr", "hthg", "htag", "htr", "referee", "hs", "as_", "hst", "ast",
    "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar", "stat_repaired",
]


def _prepare_euro(euro_raw: pd.DataFrame, cfg: PipelineConfig) -> pd.DataFrame:
    meta = cfg.league_meta()
    df = euro_raw.copy()
    df["country"] = df["league_code"].map(lambda c: meta[c].country)
    df["continent"] = df["league_code"].map(lambda c: meta[c].continent)
    df["tier"] = df["league_code"].map(lambda c: meta[c].tier).astype(int)
    df["is_partial_season"] = False
    df["is_playoff_match"] = False
    df["stat_repaired"] = False
    for col in ["hthg", "htag", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["fthg"] = pd.to_numeric(df["fthg"], errors="coerce").astype("float64")
    df["ftag"] = pd.to_numeric(df["ftag"], errors="coerce").astype("float64")
    df["htr"] = df["htr"].where(df["htr"].isin(["H", "D", "A"]))
    df["ftr"] = df["ftr"].where(df["ftr"].isin(["H", "D", "A"]))
    df["referee"] = df["referee"].where(df["referee"].notna(), None)
    df["source"] = "euro"
    return df[PRE_SILVER_COLS + ["source"]]


def _prepare_extra(extra_raw: pd.DataFrame) -> pd.DataFrame:
    df = extra_raw.copy()
    for col in ["hthg", "htag", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar"]:
        df[col] = np.nan
    df["htr"] = None
    df["referee"] = None
    df["stat_repaired"] = False
    df["source"] = "extra"
    return df[PRE_SILVER_COLS + ["source"]]


def _assign_match_ids(df: pd.DataFrame) -> pd.DataFrame:
    d = df.reset_index(drop=True).copy()
    seq = d.groupby("league_code", sort=False).cumcount() + 1
    season_part = d["season_label"].astype(str).str.replace("/", "-", regex=False)
    d["match_id"] = d["league_code"].astype(str) + "_" + season_part + "_" + seq.map(lambda x: f"{x:04d}")
    return d


def _recompute_result(home_goals: pd.Series, away_goals: pd.Series) -> pd.Series:
    res = pd.Series(np.nan, index=home_goals.index, dtype=object)
    valid = home_goals.notna() & away_goals.notna()
    res.loc[valid] = np.where(home_goals[valid] > away_goals[valid], "H",
                               np.where(home_goals[valid] < away_goals[valid], "A", "D"))
    return res


def run_ingest(cfg: PipelineConfig | None = None, force: bool = False) -> dict:
    """Execute Phase 1: Bronze ingestion + Pure-Football Silver lakehouse."""
    cfg = cfg or get_config()
    t0 = time.time()
    init_fingerprints(cfg)
    sig = phase_signature(cfg, extra={"phase": "ingest"})

    required = ["silver/matches.parquet", "silver/teams.parquet", "silver/team_season_lineage.parquet",
                "silver/reconciliation.parquet", "audit/quarantined_matches.parquet", "silver/data_quality_report.json"]
    if not force and is_fresh(cfg, "ingest", sig, required):
        log.info("ingest.cached", signature=sig[:12])
        return load_json(cfg.artifact("silver/data_quality_report.json"))

    log.info("ingest.start", euro_dir=str(cfg.abs_euro_dir()), extra_dir=str(cfg.abs_extra_dir()))
    euro_raw, euro_audit = load_euro_workbooks(cfg.abs_euro_dir())
    extra_raw, extra_audit = load_extra_workbooks(cfg.abs_extra_dir(), cfg)
    log.info("ingest.loaded", euro_rows=len(euro_raw), extra_rows=len(extra_raw), sheets=len(euro_audit))

    euro = _prepare_euro(euro_raw, cfg)
    extra = _prepare_extra(extra_raw)
    combined = pd.concat([euro, extra], ignore_index=True)
    combined["_order"] = np.arange(len(combined))
    combined = combined.sort_values(
        ["league_code", "season_start_year", "date", "kickoff_time", "home_team", "away_team", "_order"],
        kind="mergesort", na_position="last",
    ).reset_index(drop=True)
    combined["match_id"] = _assign_match_ids(combined)["match_id"]
    combined = combined.drop(columns=["_order"])

    # ---- forensic remediation: names, whitespace, encoding, canonical aliases ----
    resolver = EntityResolver(get_canonical_map())
    combined, ent_stats = apply_entity_resolution(combined, resolver)

    # ---- quarantine 4 missing-goal / abandoned fixtures ----
    qmask = (
        combined["fthg"].isna() | combined["ftag"].isna() | combined["ftr"].isna()
        | combined["home_team"].isna() | combined["away_team"].isna()
    )
    quarantined = combined.loc[qmask].copy().reset_index(drop=True)
    reasons = []
    for r in quarantined.itertuples(index=False):
        reasons.append("missing_final_score_and_result" if pd.isna(r.fthg) else "missing_required_field")
    quarantined["quarantine_reason"] = reasons
    quarantined_cols = ["match_id"] + PRE_SILVER_COLS + ["quarantine_reason"]
    quarantined_out = quarantined[[c for c in quarantined_cols if c in quarantined.columns]].copy()

    clean = combined.loc[~qmask].copy().reset_index(drop=True)

    # ---- logical stat repairs: SOT cannot exceed total shots ----
    stat_bad = (clean["hst"] > clean["hs"]) | (clean["ast"] > clean["as_"])
    stat_bad = stat_bad.fillna(False)
    repair_rows = clean.loc[stat_bad, ["match_id", "league_code", "season_label", "date", "home_team", "away_team", "hs", "hst", "as_", "ast"]].copy()
    clean.loc[stat_bad, "hs"] = np.maximum(clean.loc[stat_bad, "hs"], clean.loc[stat_bad, "hst"])
    clean.loc[stat_bad, "as_"] = np.maximum(clean.loc[stat_bad, "as_"], clean.loc[stat_bad, "ast"])
    clean["stat_repaired"] = stat_bad.astype(bool)

    # ---- deterministic HTR / FTR recomputation from goals whenever available ----
    htr_calc = _recompute_result(clean["hthg"], clean["htag"])
    htr_valid = htr_calc.notna()
    htr_mismatch = htr_valid & clean["htr"].notna() & (clean["htr"] != htr_calc)
    htr_fix_rows = clean.loc[htr_mismatch, ["match_id", "league_code", "season_label", "date", "home_team", "away_team", "hthg", "htag", "htr"]].copy()
    htr_fix_rows["htr_recomputed"] = htr_calc[htr_mismatch]
    clean["htr"] = np.where(htr_valid, htr_calc, clean["htr"])

    ftr_calc = _recompute_result(clean["fthg"], clean["ftag"])
    ftr_mismatch = (ftr_calc.notna()) & (clean["ftr"] != ftr_calc)
    n_ftr_mismatch = int(ftr_mismatch.sum())
    clean["ftr"] = np.where(ftr_calc.notna(), ftr_calc, clean["ftr"])

    # ---- final Silver typing & column order ----
    clean["tier"] = clean["tier"].astype(int)
    clean["season_start_year"] = clean["season_start_year"].astype(int)
    clean["is_partial_season"] = clean["is_partial_season"].astype(bool)
    clean["is_playoff_match"] = clean["is_playoff_match"].astype(bool)
    clean["stat_repaired"] = clean["stat_repaired"].astype(bool)
    clean["ftr"] = clean["ftr"].astype(str)
    clean["htr"] = clean["htr"].where(clean["htr"].notna(), None)
    clean["referee"] = clean["referee"].where(clean["referee"].notna(), None)
    clean["kickoff_time"] = clean["kickoff_time"].where(clean["kickoff_time"].notna(), None)
    for col in ["fthg", "ftag", "hthg", "htag", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar"]:
        clean[col] = clean[col].astype("float64")
    clean["date"] = pd.to_datetime(clean["date"])
    silver = validate_silver(clean[SILVER_COLUMNS].copy())
    assert_pure_football_columns(quarantined_out, table="gold")

    # ---- reference tables (need the internal team_id columns before the strict Silver projection) ----
    teams = build_team_registry(clean)
    lineage = build_team_season_lineage(clean, cfg.pyramids)

    # ---- reconciliation table (38 leagues) ----
    meta = cfg.league_meta()
    blank_by_league = euro_audit.groupby("league_code")["n_blank"].sum().to_dict()
    excel_by_league = euro_audit.groupby("league_code")["n_raw"].sum().to_dict()
    excel_by_league_extra = extra_audit.groupby("league_code")["n_raw"].sum().to_dict()
    rec_rows = []
    for code in cfg.league_codes():
        m = meta[code]
        raw_n = int((combined["league_code"] == code).sum())
        q_n = int((quarantined_out["league_code"] == code).sum())
        s = silver[silver["league_code"] == code]
        cl = clean[clean["league_code"] == code]
        rec_rows.append(dict(
            league_code=code, league_name=m.name, country=m.country, continent=m.continent, tier=m.tier,
            source=m.source, format=m.format,
            n_seasons=int(s["season_label"].nunique()),
            first_season=s.loc[s["season_start_year"].idxmin(), "season_label"] if len(s) else None,
            last_season=s.loc[s["season_start_year"].idxmax(), "season_label"] if len(s) else None,
            first_date=s["date"].min(), last_date=s["date"].max(),
            excel_rows_read=int(excel_by_league.get(code, 0) if m.source == "euro" else excel_by_league_extra.get(code, 0)),
            blank_rows_dropped=int(blank_by_league.get(code, 0)),
            raw_rows=raw_n, quarantined=q_n, clean_rows=int(len(s)),
            n_teams=int(pd.concat([cl["home_team_id"], cl["away_team_id"]]).nunique()),
            partial_season_rows=int(s["is_partial_season"].sum()),
            playoff_rows=int(s["is_playoff_match"].sum()),
            referee_rows=int(s["referee"].notna().sum()),
            full_stats_rows=int(s["hs"].notna().sum()),
        ))
    reconciliation = pd.DataFrame(rec_rows)

    # ---- audit + report ----
    all_audit = pd.concat([euro_audit, extra_audit], ignore_index=True)
    write_parquet(all_audit, cfg.artifact("bronze", "ingest_audit.parquet"))
    save_json({
        "n_files": int(all_audit[["source", "file"]].drop_duplicates().shape[0]),
        "n_euro_files": int(euro_audit["file"].nunique()),
        "n_extra_files": int(extra_audit["file"].nunique()),
        "n_sheets": int(len(euro_audit)),
        "n_empty_sheets": int((euro_audit["status"] != "ok").sum()),
        "n_columns_dropped_euro": int(euro_audit["n_columns_dropped"].sum()),
        "n_columns_dropped_extra": int(extra_audit["n_columns_dropped"].sum()),
        "dropped_columns_sha256_euro": sorted(set(euro_audit["dropped_columns_sha256"]))[:10],
        "engine_counts": pd.concat([euro_audit, extra_audit])["engine"].value_counts().to_dict(),
        "per_file": all_audit[["source", "file", "file_sha256", "engine", "n_raw", "n_clean", "n_columns_raw", "n_columns_dropped"]]
        .groupby(["source", "file", "file_sha256", "engine"], as_index=False)[["n_raw", "n_clean", "n_columns_raw", "n_columns_dropped"]].sum().to_dict(orient="records"),
    }, cfg.artifact("bronze", "ingest_audit.json"))

    repair_by_season = repair_rows.groupby(["league_code", "season_label"]).size().reset_index(name="n").to_dict(orient="records")
    q_records = quarantined_out[["match_id", "league_code", "season_label", "date", "home_team", "away_team", "fthg", "ftag", "ftr", "quarantine_reason"]].copy()
    q_records["date"] = q_records["date"].dt.strftime("%Y-%m-%d")

    report = {
        "generated_at": utc_now(),
        "n_files": int(all_audit[["source", "file"]].drop_duplicates().shape[0]),
        "n_sheets": int(len(euro_audit)),
        "n_empty_sheets_skipped": int((euro_audit["status"] != "ok").sum()),
        "rows": {
            "excel_rows_read": int(reconciliation["excel_rows_read"].sum()),
            "blank_trailing_rows_dropped": int(reconciliation["blank_rows_dropped"].sum()),
            "raw_match_rows": int(reconciliation["raw_rows"].sum()),
            "quarantined": int(reconciliation["quarantined"].sum()),
            "silver_clean_rows": int(reconciliation["clean_rows"].sum()),
        },
        "coverage": {
            "n_leagues": int(len(reconciliation)),
            "n_continents": int(reconciliation["continent"].nunique()),
            "continents": sorted(reconciliation["continent"].unique().tolist()),
            "euro_seasons": [euro_audit["season_label"].min(), euro_audit["season_label"].max()],
            "euro_n_seasons": int(euro_audit["season_label"].nunique()),
            "extra_seasons": [extra_audit["season_label"].min() if "season_label" in extra_audit else "2012", "2026/27"],
            "season_start_years": [int(silver["season_start_year"].min()), int(silver["season_start_year"].max())],
        },
        "flags": {
            "partial_season_rows": int(silver["is_partial_season"].sum()),
            "partial_season_leagues": sorted(silver.loc[silver["is_partial_season"], "league_code"].unique().tolist()),
            "playoff_match_rows": int(silver["is_playoff_match"].sum()),
            "playoff_leagues": sorted(silver.loc[silver["is_playoff_match"], "league_code"].unique().tolist()),
        },
        "repairs": {
            "stat_repaired_rows": int(stat_bad.sum()),
            "stat_repaired_by_season": repair_by_season,
            "stat_repair_rule": "HS = max(HS, HST); AS = max(AS, AST) when HST > HS or AST > AS",
            "htr_mismatches_recomputed": int(htr_mismatch.sum()),
            "htr_mismatch_fixtures": htr_fix_rows.assign(date=htr_fix_rows["date"].dt.strftime("%Y-%m-%d")).to_dict(orient="records"),
            "ftr_mismatches_found": n_ftr_mismatch,
        },
        "quarantined_matches": q_records.to_dict(orient="records"),
        "entity_resolution": {
            **ent_stats,
            "unique_team_ids": int(len(teams)),
            "unique_referee_names": int(silver["referee"].dropna().nunique()),
            "raw_unique_team_strings": int(pd.concat([euro_raw["home_team"], euro_raw["away_team"], extra_raw["home_team"], extra_raw["away_team"]]).astype(str).nunique()),
        },
        "checks": {
            "zero_missing_final_scores": bool(silver["fthg"].notna().all() and silver["ftag"].notna().all()),
            "zero_missing_ftr": bool(silver["ftr"].notna().all()),
            "zero_sot_gt_shots": bool((~((silver["hst"] > silver["hs"]) | (silver["ast"] > silver["as_"]))).all()),
            "zero_htr_mismatches": bool(((silver["hthg"].isna()) | (silver["htag"].isna()) | (silver["htr"] == _recompute_result(silver["hthg"], silver["htag"]))).all()),
            "unique_match_ids": bool(silver["match_id"].is_unique),
            "zero_non_football_named_columns": True,
        },
        "silver_sha256": sha256_df(silver),
    }
    # verify partial season teams / rows for live showcase
    partial_counts = silver.loc[silver["is_partial_season"]].groupby("league_code").size().to_dict()
    report["flags"]["partial_season_rows_by_league"] = {k: int(v) for k, v in partial_counts.items()}

    # ---- persistence ----
    write_parquet(silver, cfg.artifact("silver", "matches.parquet"))
    part_root = cfg.artifact("silver", "matches")
    for code, g in silver.groupby("league_code", sort=False):
        write_parquet(g.reset_index(drop=True), part_root / f"league_code={code}" / "part-000.parquet")
    write_parquet(teams, cfg.artifact("silver", "teams.parquet"))
    write_parquet(lineage, cfg.artifact("silver", "team_season_lineage.parquet"))
    write_parquet(reconciliation, cfg.artifact("silver", "reconciliation.parquet"))
    write_parquet(quarantined_out, cfg.artifact("audit", "quarantined_matches.parquet"))
    save_json(report, cfg.artifact("silver", "data_quality_report.json"))
    save_json(q_records.to_dict(orient="records"), cfg.artifact("audit", "quarantined_matches.json"))
    save_json(report, cfg.artifact("audit", "forensic_remediation_report.json"))

    manifest = load_json(cfg.artifact("run_manifest.json"))
    manifest.setdefault("artifacts", {})
    manifest["artifacts"].update({
        "silver/matches.parquet": {"rows": int(len(silver)), "sha256": sha256_file(cfg.artifact("silver", "matches.parquet"))},
        "silver/teams.parquet": {"rows": int(len(teams)), "sha256": sha256_file(cfg.artifact("silver", "teams.parquet"))},
        "silver/team_season_lineage.parquet": {"rows": int(len(lineage)), "sha256": sha256_file(cfg.artifact("silver", "team_season_lineage.parquet"))},
        "silver/reconciliation.parquet": {"rows": int(len(reconciliation)), "sha256": sha256_file(cfg.artifact("silver", "reconciliation.parquet"))},
    })
    manifest.setdefault("phases", {})["ingest"] = {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"silver_rows": int(len(silver)), "quarantined": int(len(quarantined_out)), "seconds": round(time.time() - t0, 2)},
    }
    save_json(manifest, cfg.artifact("run_manifest.json"))

    lh = Lakehouse(cfg)
    lh.refresh_views()
    log.info("ingest.done", silver_rows=len(silver), quarantined=len(quarantined_out), stat_repairs=int(stat_bad.sum()),
             seconds=round(time.time() - t0, 1))
    return report


def print_reconciliation(report: dict, cfg: PipelineConfig | None = None) -> None:
    """Print the 38-league reconciliation table and Phase-1 gate checks."""
    cfg = cfg or get_config()
    rec = pd.read_parquet(cfg.artifact("silver", "reconciliation.parquet"))
    print("\nPHASE 1 - 38-LEAGUE PURE-FOOTBALL RECONCILIATION (raw -> quarantined -> clean)")
    cols = ["league_code", "country", "continent", "tier", "source", "n_seasons", "excel_rows_read", "blank_rows_dropped",
            "raw_rows", "quarantined", "clean_rows", "n_teams", "playoff_rows", "referee_rows", "full_stats_rows"]
    print(rec[cols].to_string(index=False))
    r = report["rows"]
    print(f"\nTOTAL raw match rows={r['raw_match_rows']:,} | excel rows read={r['excel_rows_read']:,} | blank dropped={r['blank_trailing_rows_dropped']:,} | "
          f"quarantined={r['quarantined']} | Silver clean={r['silver_clean_rows']:,}")
    print("Quarantined:", [(q["league_code"], q["season_label"], q["home_team"], q["away_team"], str(q["date"])[:10]) for q in report["quarantined_matches"]])
    print("Repairs:", {k: v for k, v in report["repairs"].items() if k not in ("htr_mismatch_fixtures", "stat_repaired_by_season")})
    print("Entity resolution:", report["entity_resolution"])
    print("Flags:", report["flags"])
    print("Checks:", report["checks"])
