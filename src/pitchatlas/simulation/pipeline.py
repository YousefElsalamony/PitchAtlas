"""Phase 4 simulation pipeline: live At-Stake twin, historical showcase + back-validation, counterfactuals."""

from __future__ import annotations

import time
from typing import Any

import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import Lakehouse, is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.simulation.at_stake_engine import run_historical, run_live_at_stake
from pitchatlas.simulation.counterfactual import run_counterfactuals
from pitchatlas.utils import load_json, save_json, sha256_file, update_json_section, utc_now

log = get_logger("pitchatlas.simulation.pipeline")

REQUIRED = [
    "simulation/live_season_simulations.parquet", "simulation/live_position_distributions.parquet",
    "simulation/live_at_stake.parquet", "simulation/live_remaining_fixtures.parquet",
    "simulation/live_dc_params.parquet", "simulation/live_summary.json",
    "simulation/historical_season_simulations.parquet", "simulation/historical_position_distributions.parquet",
    "simulation/historical_at_stake.parquet", "simulation/backvalidation.parquet",
    "simulation/backvalidation_by_objective.parquet", "simulation/backvalidation_overall.parquet",
    "simulation/historical_summary.json", "simulation/counterfactual_effects.parquet",
    "simulation/counterfactual_aggregate.parquet", "simulation/counterfactual_summary.json",
]


def run_simulation(cfg: PipelineConfig | None = None, force: bool = False, n_sims: int | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "simulation_v3"},
                          upstream=["silver/matches.parquet", "gold/dc_league_params.parquet"])
    if not force and n_sims is None and is_fresh(cfg, "simulation", sig, REQUIRED):
        log.info("simulation.cached")
        return load_json(cfg.artifact("simulation", "simulation_summary.json"))

    lh = Lakehouse(cfg)
    silver = pd.read_parquet(cfg.artifact("silver", "matches.parquet"))
    log.info("simulation.start", rows=len(silver))

    t1 = time.time()
    run_live_at_stake(silver, cfg, lh, n_sims=n_sims)
    live_seconds = round(time.time() - t1, 1)
    live = load_json(cfg.artifact("simulation", "live_summary.json"))

    t2 = time.time()
    run_historical(cfg, silver, lh, n_sims=n_sims)
    hist_seconds = round(time.time() - t2, 1)
    hist = load_json(cfg.artifact("simulation", "historical_summary.json"))

    cf = run_counterfactuals(cfg, force=True, n_sims=n_sims)

    summary = {
        "generated_at": utc_now(),
        "n_sims": int(live["n_sims"]),
        "live": {
            "season_label": live["season_label"], "n_leagues": len(live["leagues"]),
            "leagues": live["leagues"], "fixture_construction": live["fixture_construction"],
            "fixture_construction_note": live["fixture_construction_note"],
        },
        "historical": {
            "n_cases": len(hist["cases"]),
            "cases": [{k: c[k] for k in ("league_code", "season_label", "case_type", "as_of_date", "as_of_matchday",
                                          "played_matches", "remaining_matches", "teams", "top_k", "n_releg", "seconds")}
                      for c in hist["cases"]],
            "backvalidation_overall": hist["backvalidation_overall"],
            "backvalidation_by_objective": hist["backvalidation_by_objective"],
            "definition": hist["definition"],
        },
        "counterfactuals": {
            "leagues": cf["leagues"],
            "aggregate": cf["aggregate"],
            "scenario_definitions": cf["scenario_definitions"],
            "seed_policy": cf["seed_policy"],
            "caveats": cf["caveats"],
        },
        "timings_seconds": {"live": live_seconds, "historical": hist_seconds,
                            "counterfactual": cf["runtime_seconds"], "total": round(time.time() - t0, 1)},
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {
            "live_season_simulations.parquet": sha256_file(lh.path("simulation", "live_season_simulations.parquet")),
            "live_at_stake.parquet": sha256_file(lh.path("simulation", "live_at_stake.parquet")),
            "historical_season_simulations.parquet": sha256_file(lh.path("simulation", "historical_season_simulations.parquet")),
            "backvalidation.parquet": sha256_file(lh.path("simulation", "backvalidation.parquet")),
            "counterfactual_effects.parquet": sha256_file(lh.path("simulation", "counterfactual_effects.parquet")),
        },
    }
    save_json(summary, lh.path("simulation", "simulation_summary.json"))
    update_json_section(cfg.artifact("run_manifest.json"), "phases.simulation", {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"n_sims": summary["n_sims"], "live_leagues": len(live["leagues"]),
                    "historical_cases": len(hist["cases"]), "seconds": summary["runtime_seconds"]},
    })
    try:
        views = lh.refresh_views()
        log.info("simulation.views_refreshed", n=len(views))
    except Exception as exc:  # pragma: no cover
        log.warning("simulation.view_refresh_failed", error=str(exc))
    log.info("simulation.done", seconds=summary["runtime_seconds"], n_sims=summary["n_sims"])
    return summary


def print_simulation_summary(s: dict[str, Any]) -> None:
    print("\nPHASE 4 - SIMULATION / AT-STAKE / COUNTERFACTUALS  (n_sims =", s["n_sims"], ")")
    print(f"{'league':<7}{'as_of':<12}{'played':>7}{'remain':>8}{'teams':>6}  {'title favourite':<24}{'P(title)':>9}{'2nd':>9}")
    for r in s["live"]["leagues"]:
        print(f"{r['league_code']:<7}{r['as_of_date']:<12}{r['played_matches']:>7}{r['n_remaining']:>8}{r['teams']:>6}  "
              f"{r['title_favourite'][:23]:<24}{r['title_favourite_prob']:>9.3f}{r['second_favourite_prob']:>9.3f}")
    print("\nHistorical as-of cases and season-end back-validation:")
    for c in s["historical"]["cases"]:
        print(f"  {c['case_type']:<20}{c['league_code']:<5}{c['season_label']:<9}md{c['as_of_matchday']:<3} "
              f"played={c['played_matches']:<4} remaining={c['remaining_matches']:<4} teams={c['teams']}")
    print("\nBack-validation (Brier skill vs base rate):")
    for r in s["historical"]["backvalidation_by_objective"]:
        print(f"  {r['case_type']:<20}{r['objective']:<12} n={r['n_cases']:<3} Brier={r['mean_brier']:.4f} "
              f"skill={r['mean_brier_skill_vs_base']:+.4f}")
    print("\nCounterfactual headline deltas (mean over 8 live leagues):")
    for r in s["counterfactuals"]["aggregate"]:
        if r["objective"] in ("title", "relegation"):
            print(f"  {r['scenario']:<18}{r['objective']:<12} mean|delta|={r['mean_abs_delta']:.4f} "
                  f"max|delta|={r['max_abs_delta']:.4f}")
    print("Total seconds:", s["runtime_seconds"], "| timings:", s["timings_seconds"])
