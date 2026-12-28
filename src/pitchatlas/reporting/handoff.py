"""Manifest hygiene and the final handoff manifest.

The handoff builder is deliberately artifact-driven: it walks the artifact lakehouse,
hashes every file, validates required deliverables, fingerprints the repository
terminology scan, and writes ``artifacts/handoff_manifest.json``.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.contracts import scan_repository_terminology
from pitchatlas.ingest.lakehouse import compute_code_hash, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.utils import load_json, save_json, sha256_file, utc_now

log = get_logger("pitchatlas.reporting.handoff")

EXCLUDED_ARTIFACTS = {"run_manifest.json", "handoff_manifest.json"}

REQUIRED_ARTIFACTS: list[str] = [
    "silver/matches.parquet",
    "silver/teams.parquet",
    "silver/team_season_lineage.parquet",
    "silver/reconciliation.parquet",
    "silver/data_quality_report.json",
    "bronze/ingest_audit.json",
    "audit/forensic_remediation_report.json",
    "audit/quarantined_matches.parquet",
    "gold/matches_enriched.parquet",
    "gold/team_ratings_latest.parquet",
    "gold/ratings_history.parquet",
    "gold/glicko_history.parquet",
    "gold/pi_history.parquet",
    "gold/league_hfa_history.parquet",
    "gold/league_hfa_latest.parquet",
    "gold/dc_league_params.parquet",
    "gold/league_season_ratings.parquet",
    "gold/ratings_summary.json",
    "features/features.parquet",
    "features/targets.parquet",
    "features/feature_manifest.json",
    "features/leakage_guard_report.json",
    "models/arena_predictions.parquet",
    "models/arena_leaderboard.parquet",
    "models/arena_season_metrics.parquet",
    "models/arena_league_metrics.parquet",
    "models/arena_reliability.parquet",
    "models/calibration_variants.parquet",
    "models/calibration_params.json",
    "models/conformal_sets.parquet",
    "models/dm_tests.parquet",
    "models/goal_metrics.parquet",
    "models/shap_global.parquet",
    "models/feature_importance.parquet",
    "models/permutation_importance.parquet",
    "models/gbdt_final.txt",
    "models/shap_report.json",
    "simulation/live_season_simulations.parquet",
    "simulation/live_at_stake.parquet",
    "simulation/live_remaining_fixtures.parquet",
    "simulation/live_dc_params.parquet",
    "simulation/live_summary.json",
    "simulation/historical_season_simulations.parquet",
    "simulation/historical_at_stake.parquet",
    "simulation/backvalidation.parquet",
    "simulation/backvalidation_by_objective.parquet",
    "simulation/historical_summary.json",
    "simulation/counterfactual_effects.parquet",
    "simulation/counterfactual_aggregate.parquet",
    "simulation/counterfactual_summary.json",
    "simulation/simulation_summary.json",
    "research/home_advantage_season.parquet",
    "research/home_advantage_league_trends.parquet",
    "research/home_advantage_summary.json",
    "research/covid_forest.parquet",
    "research/covid_summary.json",
    "research/var_adoption_did.parquet",
    "research/var_event_study.parquet",
    "research/five_subs_did.parquet",
    "research/five_subs_event_study.parquet",
    "research/rules_summary.json",
    "research/referee_lab_referees.parquet",
    "research/referee_lab_summary.json",
    "research/promotion_event_study.parquet",
    "research/promotion_event_records.parquet",
    "research/promotion_by_target_league.parquet",
    "research/promotion_summary.json",
    "research/research_summary.json",
]

API_ENDPOINTS: list[str] = [
    "GET /health",
    "GET /manifest",
    "GET /leagues",
    "GET /ratings/summary",
    "GET /ratings/top",
    "GET /ratings/hfa",
    "GET /features/leakage",
    "GET /arena/leaderboard",
    "GET /arena/summary",
    "GET /arena/dm",
    "GET /arena/conformal",
    "GET /arena/goal-metrics",
    "GET /explain/shap",
    "GET /simulation/live",
    "GET /simulation/live/table/{league_code}",
    "GET /simulation/live/at-stake",
    "GET /simulation/historical",
    "GET /simulation/backvalidation",
    "GET /simulation/counterfactuals",
    "GET /simulation/counterfactuals/effects",
    "GET /research/home-advantage",
    "GET /research/covid",
    "GET /research/rules",
    "GET /research/referee",
    "GET /research/promotion",
    "GET /research/summary",
    "GET /report",
    "GET /report/figures",
    "GET /report/figures/{filename}",
]


def _artifact_entry(path: Path, artifacts_root: Path) -> dict[str, Any]:
    rel = str(path.relative_to(artifacts_root)).replace("\\", "/")
    suffix = path.suffix.lower()
    entry: dict[str, Any] = {
        "path": f"artifacts/{rel}",
        "artifact": rel,
        "kind": suffix.lstrip(".") or "file",
        "bytes": int(path.stat().st_size),
        "sha256": sha256_file(path),
    }
    if suffix == ".parquet":
        try:
            pf = pq.ParquetFile(path)
            entry["rows"] = int(pf.metadata.num_rows)
            entry["columns"] = int(pf.metadata.num_columns)
        except Exception as exc:  # pragma: no cover
            log.warning("handoff.parquet_meta_failed", path=rel, error=str(exc))
    elif suffix == ".csv":
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                entry["rows"] = max(0, sum(1 for _ in fh) - 1)
        except OSError:  # pragma: no cover
            pass
    return entry


def _inventory_artifacts(cfg: PipelineConfig) -> dict[str, dict[str, Any]]:
    root = cfg.root / cfg.paths.artifacts_dir
    inv: dict[str, dict[str, Any]] = {}
    if not root.exists():
        return inv
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part == "__pycache__" for part in path.parts):
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        if rel in EXCLUDED_ARTIFACTS or rel.endswith(".wal"):
            continue
        inv[rel] = _artifact_entry(path, root)
    return inv


def migrate_manifest(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    """Repair legacy dotted top-level phase records and refresh the artifact inventory."""
    cfg = cfg or get_config()
    path = cfg.artifact("run_manifest.json")
    manifest = load_json(path) if path.exists() else {}
    manifest.setdefault("project", {"name": cfg.project.name, "version": cfg.project.version})
    manifest.setdefault("fingerprints", {})
    phases = manifest.setdefault("phases", {})
    for key in [k for k in manifest if k.startswith("phases.")]:
        pname = key.split(".", 1)[1]
        old = manifest.pop(key)
        if not isinstance(old, dict):
            continue
        if pname not in phases or not isinstance(phases[pname], dict):
            phases[pname] = old
        else:
            for k, v in old.items():
                phases[pname].setdefault(k, v)
    if "explainability" in phases and not phases["explainability"].get("signature"):
        try:
            phases["explainability"]["signature"] = phase_signature(
                cfg, extra={"phase": "explainability_v1"}, upstream=["models/gbdt_final.txt"])
        except Exception as exc:  # pragma: no cover
            log.warning("handoff.explain_signature_failed", error=str(exc))
    manifest["fingerprints"]["code_hash"] = compute_code_hash(cfg)
    manifest["fingerprints"]["code_hash_computed_at"] = utc_now()
    manifest["artifacts"] = _inventory_artifacts(cfg)
    manifest["updated_at"] = utc_now()
    save_json(manifest, path)
    return manifest


def run_handoff(cfg: PipelineConfig | None = None, verbose: bool = True) -> dict[str, Any]:
    """Write ``artifacts/handoff_manifest.json`` and return it."""
    cfg = cfg or get_config()
    t0 = time.time()
    manifest = migrate_manifest(cfg)

    report_md = cfg.report("PITCHATLAS_RESEARCH_REPORT.md")
    report_entry: dict[str, Any] | None = None
    if report_md.exists():
        txt = report_md.read_text(encoding="utf-8")
        report_entry = {
            "path": str(report_md.relative_to(cfg.root)).replace("\\", "/"),
            "bytes": int(report_md.stat().st_size),
            "sha256": sha256_file(report_md),
            "n_figures_embedded": sum(1 for line in txt.splitlines() if line.startswith("![")),
            "n_lines": len(txt.splitlines()),
        }

    figures: list[dict[str, Any]] = []
    fig_manifest_path = cfg.report("figures_manifest.json")
    if fig_manifest_path.exists():
        fm = load_json(fig_manifest_path)
        for f in fm.get("figures", []):
            fp = cfg.root / f["path"]
            figures.append({
                "file": f["file"],
                "path": f["path"],
                "title": f["title"],
                "dpi": f.get("dpi", 300),
                "bytes": int(fp.stat().st_size) if fp.exists() else f.get("bytes"),
                "sha256": sha256_file(fp) if fp.exists() else f.get("sha256"),
                "exists": bool(fp.exists()),
            })

    leakage = load_json(cfg.artifact("features", "leakage_guard_report.json"))
    live = load_json(cfg.artifact("simulation", "live_summary.json"))
    hist = load_json(cfg.artifact("simulation", "historical_summary.json"))
    research = load_json(cfg.artifact("research", "research_summary.json"))
    arena = load_json(cfg.artifact("models", "arena_summary.json"))

    scan = scan_repository_terminology(cfg.root, include_artifacts=True)
    missing = [rel for rel in REQUIRED_ARTIFACTS if not cfg.artifact(*rel.split("/")).exists()]

    checks = {
        "pure_football_terminology_zero_hits": bool(scan["n_hits"] == 0),
        "leakage_guard_all_passed": bool(leakage.get("all_passed", False)),
        "required_artifacts_present": len(missing) == 0,
        "figures_present": len(figures) == 16 and all(f["exists"] for f in figures),
        "report_present": report_entry is not None,
        "phase_records_complete": all(
            isinstance(v, dict) and bool(v.get("signature")) and bool(v.get("completed_at")) and bool(v.get("summary"))
            for v in manifest.get("phases", {}).values()
        ),
        "simulation_has_six_historical_cases": (
            len(hist.get("cases", [])) == 6
            and load_json(cfg.artifact("simulation", "simulation_summary.json")).get("historical", {}).get("n_cases") == 6
        ),
        "live_twin_has_eight_leagues": len(live.get("leagues", [])) == 8,
        "research_has_five_studies": research.get("studies") == 5,
        "explainability_ok": load_json(cfg.artifact("models", "shap_report.json")).get("status") == "ok",
    }

    inv = manifest.get("artifacts", {})
    duck_views: list[str] = []
    try:
        import duckdb

        con = duckdb.connect(str(cfg.artifact("pitchatlas.duckdb")))
        duck_views = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
        con.close()
    except Exception:  # pragma: no cover
        duck_views = []
    handoff: dict[str, Any] = {
        "generated_at": utc_now(),
        "project": {"name": cfg.project.name, "version": cfg.project.version},
        "version": cfg.project.version,
        "fingerprints": manifest.get("fingerprints", {}),
        "phases": {
            k: {
                "signature": v.get("signature"),
                "completed_at": v.get("completed_at"),
                "summary": v.get("summary"),
            }
            for k, v in manifest.get("phases", {}).items()
        },
        "counts": {
            "n_artifacts": len(inv),
            "n_parquet": sum(1 for v in inv.values() if v["kind"] == "parquet"),
            "n_json": sum(1 for v in inv.values() if v["kind"] == "json"),
            "n_figures": len(figures),
            "n_live_leagues": len(live.get("leagues", [])),
            "n_historical_cases": len(hist.get("cases", [])),
            "n_research_studies": research.get("studies"),
            "n_required_artifacts": len(REQUIRED_ARTIFACTS),
            "n_missing_required": len(missing),
            "arena_winner": arena.get("winner_by_rps") or arena.get("winner"),
            "arena_n_oos_matches": arena.get("n_oos_matches"),
            "n_features": leakage.get("n_features"),
            "n_silver_rows": 296196 if "silver/matches.parquet" in inv and inv["silver/matches.parquet"].get("rows") == 296196 else inv.get("silver/matches.parquet", {}).get("rows"),
        },
        "checks": checks,
        "checks_all_passed": bool(all(checks.values())),
        "missing_required_artifacts": missing,
        "terminology_scan": {"n_files_scanned": scan["n_files_scanned"], "n_hits": scan["n_hits"], "hits": scan["hits"]},
        "artifacts": inv,
        "figures": figures,
        "report": report_entry,
        "interfaces": {
            "api": {"module": "app.api:app", "endpoints": API_ENDPOINTS},
            "dashboard": {"script": "app/dashboard.py", "command": "streamlit run app/dashboard.py"},
            "cli": {"entrypoint": "pitchatlas", "module": "pitchatlas.cli:app"},
            "duckdb": {"path": "artifacts/pitchatlas.duckdb", "views": duck_views},
        },
        "reproduce": {
            "all": "pitchatlas all --force",
            "tests": "pytest -q",
            "api": "uvicorn app.api:app --port 8000",
            "dashboard": "streamlit run app/dashboard.py",
        },
    }
    out = cfg.artifact("handoff_manifest.json")
    save_json(handoff, out)
    log.info("handoff.done", artifacts=len(inv), figures=len(figures),
             checks_all_passed=handoff["checks_all_passed"], seconds=round(time.time() - t0, 1))
    if verbose:
        print(f"Handoff manifest -> {out}")
        print(f"  artifacts: {len(inv)} | figures: {len(figures)} | phases: {len(handoff['phases'])}")
        print(f"  missing required: {len(missing)} | terminology hits: {scan['n_hits']} | checks passed: {handoff['checks_all_passed']}")
        if missing:
            print("  MISSING:", ", ".join(missing))
        if not handoff["checks_all_passed"]:
            failed = [k for k, v in checks.items() if not v]
            print("  FAILED CHECKS:", ", ".join(failed))
    return handoff
