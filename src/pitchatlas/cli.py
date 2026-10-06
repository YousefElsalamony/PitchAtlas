"""PitchAtlas command line interface (Typer).

Examples
--------
``pitchatlas all --force``
    Re-run the full pipeline: ingest -> ratings -> features -> arena -> explainability
    -> simulation -> research -> figures -> report -> handoff manifest.

``pitchatlas status`` / ``pitchatlas verify``
    Inspect recorded phase signatures and verify deliverables and the terminology scan.
"""

from __future__ import annotations

import sys
import time
from typing import Optional

import typer

app = typer.Typer(
    name="pitchatlas",
    add_completion=False,
    no_args_is_help=True,
    help="PitchAtlas: pure-football probabilistic digital twin, dynamic rating engine and causal sports-science platform.",
)


def _cfg():
    from pitchatlas.config import get_config

    return get_config()


@app.command()
def version() -> None:
    """Print the PitchAtlas version."""
    from pitchatlas import __version__

    typer.echo(f"PitchAtlas {__version__}")


@app.command()
def ingest(force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and rebuild Silver.")) -> None:
    """Phase 1: Bronze -> Silver ingestion, contract enforcement, DuckDB catalog."""
    from pitchatlas.ingest.lakehouse import print_reconciliation, run_ingest

    cfg = _cfg()
    report = run_ingest(cfg, force=force)
    print_reconciliation(report, cfg)


@app.command()
def ratings(force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and refit ratings.")) -> None:
    """Phase 2: global Elo/Golo, Glicko-2, Pi, league HFA and time-decayed Dixon-Coles."""
    from pitchatlas.ratings.pipeline import print_ratings_summary, run_ratings

    cfg = _cfg()
    s = run_ratings(cfg, force=force)
    print_ratings_summary(s, cfg)


@app.command()
def features(force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and rebuild features.")) -> None:
    """Phase 3a: causal pre-match feature store plus the leakage firewall."""
    from pitchatlas.features.pipeline import run_features

    cfg = _cfg()
    m = run_features(cfg, force=force)
    guard = m.get("leakage_guard_passed")
    typer.echo(f"Features: {m['n_rows']:,} rows x {m['n_features']} features | leakage guard passed: {guard}")
    if guard is False:
        raise typer.Exit(1)


@app.command()
def arena(force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and refit the arena.")) -> None:
    """Phase 3b: walk-forward out-of-sample model arena, calibration, conformal, DM tests."""
    from pitchatlas.models.arena import print_arena_summary, run_arena

    cfg = _cfg()
    s = run_arena(cfg, force=force)
    print_arena_summary(s)


@app.command()
def explain(
    force: bool = typer.Option(False, "--force", "-f", help="Recompute SHAP and permutation importance."),
    n_explain: int = typer.Option(1500, "--n-explain", min=50, help="Rows sampled from the held-out 2024 cohort."),
) -> None:
    """Phase 3c: SHAP explainability and permutation importance for the final GBDT."""
    from pitchatlas.models.explainability import run_explainability

    cfg = _cfg()
    rep = run_explainability(cfg, n_explain=n_explain, force=force)
    typer.echo(f"Explainability status: {rep['status']} | rows: {rep['n_explain_rows']} | season: {rep['explain_season']}")
    for r in rep.get("top15_features", [])[:8]:
        typer.echo(f"  {r['feature']:<26} mean |SHAP| = {r['mean_abs_shap']:.5f}")


@app.command()
def simulate(
    force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and re-run simulations."),
    n_sims: Optional[int] = typer.Option(None, "--n-sims", min=100, help="Override Monte Carlo runs per league (default 10,000)."),
) -> None:
    """Phase 4: Monte Carlo season twin (10,000 runs), At-Stake engine and counterfactuals."""
    from pitchatlas.simulation.pipeline import print_simulation_summary, run_simulation

    cfg = _cfg()
    s = run_simulation(cfg, force=force, n_sims=n_sims)
    print_simulation_summary(s)


@app.command()
def counterfactual(
    force: bool = typer.Option(False, "--force", "-f", help="Ignore cached counterfactual outputs."),
    n_sims: Optional[int] = typer.Option(None, "--n-sims", min=100, help="Override Monte Carlo runs."),
) -> None:
    """Phase 4b: model-conditional counterfactual scenarios on the live 2026/27 twin."""
    from pitchatlas.simulation.counterfactual import run_counterfactuals

    cfg = _cfg()
    cf = run_counterfactuals(cfg, force=force, n_sims=n_sims)
    typer.echo(f"Counterfactuals: {len(cf['leagues'])} leagues x {len(cf['scenario_definitions'])} scenarios")
    for r in cf["aggregate"]:
        typer.echo(f"  {r['scenario']:<18} {r['objective']:<10} mean|delta|={r['mean_abs_delta']:.5f} max|delta|={r['max_abs_delta']:.4f}")


@app.command()
def research(force: bool = typer.Option(False, "--force", "-f", help="Ignore cached phase and rerun all five studies.")) -> None:
    """Phase 5: causal sports-science studies (HA 31Y, COVID, VAR & 5-subs, referees, promotion)."""
    from pitchatlas.research.pipeline import print_research_summary, run_research

    cfg = _cfg()
    s = run_research(cfg, force=force)
    print_research_summary(s)


@app.command()
def figures(force: bool = typer.Option(True, "--force/--no-force", help="Regenerate all figures (default true).")) -> None:
    """Phase 6a: generate the 10 publication figures at 300 DPI into reports/figures/."""
    from pitchatlas.reporting.figures import run_figures

    cfg = _cfg()
    m = run_figures(cfg, force=force)
    typer.echo(f"Generated {m['n_figures']} figures at {m['dpi']} DPI in {m['runtime_seconds']}s -> {m['figures_dir']}/")
    for f in m["figures"]:
        typer.echo(f"  {f['file']:<42} {f['bytes'] / 1024:7.1f} KB")


@app.command()
def report() -> None:
    """Phase 6b: rebuild reports/PITCHATLAS_RESEARCH_REPORT.md from artifacts."""
    from pitchatlas.reporting.report import build_report

    cfg = _cfg()
    meta = build_report(cfg)
    typer.echo(f"Report -> {meta['report_path']} ({meta['bytes']:,} bytes, {meta['n_lines']} lines, "
               f"{meta['n_figures_embedded']} figures embedded) in {meta['runtime_seconds']}s")


@app.command()
def handoff() -> None:
    """Phase 6c: repair the run manifest and write artifacts/handoff_manifest.json."""
    from pitchatlas.reporting.handoff import run_handoff

    cfg = _cfg()
    run_handoff(cfg)


@app.command("all")
def all_cmd(
    force: bool = typer.Option(False, "--force", "-f", help="Force every phase to recompute."),
    n_sims: Optional[int] = typer.Option(None, "--n-sims", min=100, help="Override Monte Carlo runs."),
) -> None:
    """Run the full pipeline end to end and write every artifact, figure, report and manifest."""
    from pitchatlas.features.pipeline import run_features
    from pitchatlas.ingest.lakehouse import print_reconciliation, run_ingest
    from pitchatlas.models.arena import print_arena_summary, run_arena
    from pitchatlas.models.explainability import run_explainability
    from pitchatlas.ratings.pipeline import print_ratings_summary, run_ratings
    from pitchatlas.reporting.figures import run_figures
    from pitchatlas.reporting.handoff import run_handoff
    from pitchatlas.reporting.report import build_report
    from pitchatlas.research.pipeline import print_research_summary, run_research
    from pitchatlas.simulation.pipeline import print_simulation_summary, run_simulation

    cfg = _cfg()
    t_all = time.time()
    steps: list[tuple[str, float]] = []

    t = time.time()
    typer.echo("== Phase 1: ingest ==")
    rep = run_ingest(cfg, force=force)
    print_reconciliation(rep, cfg)
    steps.append(("ingest", time.time() - t))

    t = time.time()
    typer.echo("== Phase 2: ratings ==")
    print_ratings_summary(run_ratings(cfg, force=force), cfg)
    steps.append(("ratings", time.time() - t))

    t = time.time()
    typer.echo("== Phase 3a: features + leakage firewall ==")
    fm = run_features(cfg, force=force)
    typer.echo(f"features={fm['n_rows']:,} rows x {fm['n_features']} | guard={fm['leakage_guard_passed']}")
    steps.append(("features", time.time() - t))

    t = time.time()
    typer.echo("== Phase 3b: model arena ==")
    print_arena_summary(run_arena(cfg, force=force))
    steps.append(("arena", time.time() - t))

    t = time.time()
    typer.echo("== Phase 3c: explainability ==")
    ex = run_explainability(cfg, force=force)
    typer.echo(f"SHAP status={ex['status']} rows={ex['n_explain_rows']}")
    steps.append(("explainability", time.time() - t))

    t = time.time()
    typer.echo("== Phase 4: season twin / At-Stake / counterfactuals ==")
    print_simulation_summary(run_simulation(cfg, force=force, n_sims=n_sims))
    steps.append(("simulation", time.time() - t))

    t = time.time()
    typer.echo("== Phase 5: causal research ==")
    print_research_summary(run_research(cfg, force=force))
    steps.append(("research", time.time() - t))

    t = time.time()
    typer.echo("== Phase 6a: figures ==")
    figm = run_figures(cfg, force=True)
    typer.echo(f"figures={figm['n_figures']} at {figm['dpi']} DPI")
    steps.append(("figures", time.time() - t))

    t = time.time()
    typer.echo("== Phase 6b: report ==")
    rm = build_report(cfg)
    typer.echo(f"report={rm['report_path']} bytes={rm['bytes']}")
    steps.append(("report", time.time() - t))

    t = time.time()
    typer.echo("== Phase 6c: handoff ==")
    hm = run_handoff(cfg, verbose=False)
    typer.echo(f"handoff checks_all_passed={hm['checks_all_passed']} artifacts={hm['counts']['n_artifacts']}")
    steps.append(("handoff", time.time() - t))

    typer.echo("\nFull pipeline finished in %.1fs" % (time.time() - t_all))
    for name, sec in steps:
        typer.echo(f"  {name:<16} {sec:8.1f}s")
    if not hm["checks_all_passed"]:
        failed = [k for k, v in hm["checks"].items() if not v]
        typer.echo("FAILED CHECKS: " + ", ".join(failed))
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Show recorded phases, artifact counts and handoff checks."""
    from pitchatlas.utils import load_json

    cfg = _cfg()
    rp = cfg.artifact("run_manifest.json")
    hp = cfg.artifact("handoff_manifest.json")
    if not rp.exists():
        typer.echo("No run manifest found. Run `pitchatlas all` first.")
        raise typer.Exit(1)
    man = load_json(rp)
    typer.echo(f"PitchAtlas {man.get('project', {}).get('version', '?')} | manifest updated {man.get('updated_at', 'n/a')}")
    typer.echo(f"Artifacts inventoried: {len(man.get('artifacts', {}))}")
    typer.echo(f"{'phase':<16}{'completed_at':<24}{'signature':<16}summary")
    for name, rec in man.get("phases", {}).items():
        sig = str(rec.get("signature", ""))[:12]
        summ = rec.get("summary", {})
        typer.echo(f"{name:<16}{str(rec.get('completed_at', 'n/a')):<24}{sig:<16}{summ}")
    if hp.exists():
        h = load_json(hp)
        typer.echo(f"\nHandoff: checks_all_passed={h.get('checks_all_passed')} | figures={len(h.get('figures', []))} | "
                   f"report={'yes' if h.get('report') else 'no'} | missing={len(h.get('missing_required_artifacts', []))}")
        if not h.get("checks_all_passed"):
            for k, v in h.get("checks", {}).items():
                if not v:
                    typer.echo(f"  FAILED: {k}")
    else:
        typer.echo("\nNo handoff manifest yet. Run `pitchatlas handoff`.")


@app.command()
def verify() -> None:
    """Verify required artifacts, figures, report, leakage guard and zero forbidden terminology."""
    from pitchatlas.ingest.contracts import scan_repository_terminology
    from pitchatlas.reporting.handoff import REQUIRED_ARTIFACTS
    from pitchatlas.utils import load_json

    cfg = _cfg()
    issues: list[str] = []
    missing = [rel for rel in REQUIRED_ARTIFACTS if not cfg.artifact(*rel.split("/")).exists()]
    if missing:
        issues.append(f"missing {len(missing)} required artifacts: {missing[:5]}")
    scan = scan_repository_terminology(cfg.root, include_artifacts=True)
    typer.echo(f"Terminology scan: {scan['n_files_scanned']} files, {scan['n_hits']} hits")
    for h in scan["hits"][:10]:
        typer.echo(f"  HIT {h['file']}:{h['line']} -> {h['term']}")
    if scan["n_hits"]:
        issues.append(f"{scan['n_hits']} forbidden terminology hits")
    lg = cfg.artifact("features", "leakage_guard_report.json")
    if lg.exists():
        passed = bool(load_json(lg).get("all_passed"))
        typer.echo(f"Leakage firewall: all_passed={passed}")
        if not passed:
            issues.append("leakage firewall failed")
    else:
        issues.append("leakage guard report missing")
    for f in (cfg.report("PITCHATLAS_RESEARCH_REPORT.md"), cfg.report("figures_manifest.json"), cfg.artifact("handoff_manifest.json")):
        if not f.exists():
            issues.append(f"missing deliverable {f}")
    figs = sorted(cfg.report("figures").glob("fig*.png")) if cfg.report("figures").exists() else []
    typer.echo(f"Figures on disk: {len(figs)}")
    if len(figs) != 10:
        issues.append(f"expected 10 figures, found {len(figs)}")
    if issues:
        for i in issues:
            typer.echo(f"FAIL: {i}")
        raise typer.Exit(1)
    typer.echo("All verification checks passed.")


@app.command()
def serve(
    host: Optional[str] = typer.Option(None, "--host", help="Bind host (default from config)."),
    port: Optional[int] = typer.Option(None, "--port", help="Bind port (default from config)."),
) -> None:
    """Serve the read-only FastAPI artifact API (app/api.py)."""
    import uvicorn

    cfg = _cfg()
    if str(cfg.root) not in sys.path:
        sys.path.insert(0, str(cfg.root))
    h = host or str(cfg.api.get("host", "0.0.0.0"))
    p = port or int(cfg.api.get("port", 8000))
    uvicorn.run("app.api:app", host=h, port=p, reload=False)


@app.command()
def dashboard(port: int = typer.Option(8501, "--port", help="Streamlit server port.")) -> None:
    """Launch the read-only Streamlit dashboard (app/dashboard.py)."""
    import subprocess

    cfg = _cfg()
    script = cfg.root / "app" / "dashboard.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(script), "--server.port", str(port)]
    raise typer.Exit(subprocess.call(cmd, cwd=str(cfg.root)))


if __name__ == "__main__":
    app()
