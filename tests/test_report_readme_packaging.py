"""Documentation integrity and release-packaging contracts for PitchAtlas."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pandas as pd
import pytest
import yaml

from pitchatlas.ingest.contracts import forbidden_pattern

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
REPORT = ROOT / "reports" / "PITCHATLAS_RESEARCH_REPORT.md"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _artifact_json(cfg, rel: str) -> dict:
    return _json(cfg.artifact(*rel.split("/")))


def _md_escape(text: str) -> str:
    return re.escape(text)


# ---------------------------------------------------------------------------
# README evidence
# ---------------------------------------------------------------------------


def test_readme_exists_and_has_required_sections():
    assert README.is_file()
    text = README.read_text(encoding="utf-8")
    assert len(text) > 12_000
    for heading in [
        "# PitchAtlas",
        "## Headline results",
        "## Architecture",
        "## Data foundation and pure-football contract",
        "## Model arena, calibration and conformal coverage",
        "## Live season twin, At-Stake and counterfactuals",
        "## Five causal sports-science studies",
        "## Figures",
        "## Editorial cockpit, API and Next.js app",
        "## Quickstart",
        "## Verification and reproducibility",
    ]:
        assert heading in text, heading
    assert "```mermaid" in text
    assert "Medallion Lakehouse" in text
    assert "Leakage Firewall" in text or "Leakage firewall" in text
    assert "10k Monte Carlo Digital Twin" in text or "10,000" in text
    assert "Causal" in text and "Streamlit" in text and "FastAPI" in text and "Next.js" in text
    assert "TODO" not in text and "FIXME" not in text


def test_readme_embeds_all_ten_figures_with_valid_relative_paths(cfg):
    text = README.read_text(encoding="utf-8")
    links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    manifest = _json(cfg.report("figures_manifest.json"))
    expected = [f"reports/figures/{f['file']}" for f in manifest["figures"]]
    assert len(manifest["figures"]) == 16
    assert sorted(links) == sorted(expected)
    assert len(set(links)) == 16
    for rel in links:
        path = ROOT / rel
        assert rel.startswith("reports/figures/")
        assert path.is_file(), rel
        assert path.stat().st_size > 10_000, rel
    # The figures table also documents every manifest figure.
    for fig in manifest["figures"]:
        assert fig["file"] in text
        assert f"{fig['bytes']:,}" in text


def test_readme_model_arena_table_matches_artifacts(cfg):
    text = README.read_text(encoding="utf-8")
    board = pd.read_parquet(cfg.artifact("models", "arena_leaderboard.parquet")).sort_values("rank")
    conf = pd.read_parquet(cfg.artifact("models", "conformal_sets.parquet"))

    def coverage(model: str, target: float) -> float:
        rows = conf[(conf["model"] == model) & (conf["target_coverage"].round(6) == target)]
        assert len(rows) == 2
        return float(rows["empirical_coverage"].mean())

    rows = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|\s*([a-z_]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)%\s*/\s*([0-9.]+)%\s*\|$", line)
        if m:
            rows[m.group(2)] = m
    assert set(rows) == set(board["model"]) == {
        "ratings_logit", "meta_stack", "neural", "gbdt", "dixon_coles", "climatology",
    }
    for r in board.itertuples(index=False):
        m = rows[r.model]
        assert int(m.group(1)) == int(r.rank)
        assert float(m.group(3)) == pytest.approx(r.rps, abs=5e-6)
        assert float(m.group(4)) == pytest.approx(r.logloss, abs=5e-6)
        assert float(m.group(5)) == pytest.approx(r.brier, abs=5e-6)
        assert float(m.group(6)) == pytest.approx(r.ece, abs=5e-6)
        assert float(m.group(7)) == pytest.approx(coverage(r.model, 0.90) * 100, abs=0.005)
        assert float(m.group(8)) == pytest.approx(coverage(r.model, 0.95) * 100, abs=0.005)

    summary = _artifact_json(cfg, "models/arena_summary.json")
    assert summary["n_oos_matches"] == 62130
    assert "62,130" in text
    assert summary["winner_by_rps"] == "ratings_logit"
    assert "0.20868" in text
    assert "1.01787" in text and "0.00664" in text
    assert "13/15" in text and "q < 0.05" in text
    assert "31,061" in text and "31,069" in text

    # Pooled conformal table.
    group = conf.groupby(["method", "target_coverage"], as_index=False).agg(
        coverage=("empirical_coverage", "mean"), size=("avg_set_size", "mean"), n=("n_test", "first")
    )
    for row in group.itertuples(index=False):
        target = int(round(row.target_coverage * 100))
        line = f"| {row.method} | {target}% | {row.coverage:.4f} | {row.size:.3f} | {int(row.n):,} |"
        assert line in text, line
    # SHAP summary and explainability.
    shap = pd.read_parquet(cfg.artifact("models", "shap_global.parquet")).sort_values("mean_abs_shap", ascending=False)
    assert "0.0095" in text
    assert f"{shap['mean_abs_shap'].mean():.4f}" == "0.0095"
    for feat in shap.head(10)["feature"]:
        assert f"| {feat} |" in text, feat
    assert f"| elo_diff_prior | {shap.iloc[0]['mean_abs_shap']:.4f} |" in text


def test_readme_causal_study_findings_match_artifacts(cfg):
    text = README.read_text(encoding="utf-8")

    ha = _artifact_json(cfg, "research/home_advantage_summary.json")
    st = ha["season_home_goal_advantage_trend"]
    me = ha["league_slope_meta"]
    assert f"**{st['coef']:.5f} per season**" in text
    assert f"95% CI **[{st['ci_low']:.5f}, {st['ci_high']:.5f}]**" in text
    assert f"p = **{st['p_value']:.2e}**" in text
    assert f"**{me['pooled']:.4f} goals per match per decade**" in text
    assert f"95% CI **[{me['ci_low']:.4f}, {me['ci_high']:.4f}]**" in text
    assert f"p = **{me['p_value']:.2e}**" in text
    assert f"I² = {me['I2_percent']:.1f}%" in text
    assert f"{ha['n_leagues_negative_slope']}/{ha['n_leagues']} leagues have negative slopes" in text
    assert f"{ha['n_leagues_trend_sig_fdr_05']} remain significant at BH FDR 5%" in text
    assert "0.445 versus 0.302" in text
    assert "294,720" in text and "32 season cohorts" in text

    cv = _artifact_json(cfg, "research/covid_summary.json")
    pg = cv["pooled_goals"]
    assert f"**{pg['pooled']:.3f} goals per match**" in text
    assert f"95% CI **[{pg['ci_low']:.3f}, {pg['ci_high']:.3f}]**" in text
    assert f"p = **{pg['p_value']:.2e}**" in text
    assert f"negative in **{cv['n_leagues_negative_goal_effect']}/{cv['n_leagues']} leagues**" in text
    sen = cv["sensitivity_excluding_ended_early"]["pooled"]
    assert f"**{sen['pooled']:.4f}** (95% CI **[{sen['ci_low']:.4f}, {sen['ci_high']:.4f}]**, p = **{sen['p_value']:.2e}**" in text
    assert f"{cv['n_matches_exposed']:,}" in text and f"{cv['n_matches_baseline']:,}" in text
    assert "13,389" in text and "23,070" in text
    for key, label in [("pooled_home_win", "Home win share"), ("pooled_home_pts_share", "Home points share")]:
        block = cv[key]
        row = f"| {label} | 38 | {block['pooled']:.4f} | [{block['ci_low']:.4f}, {block['ci_high']:.4f}] | {block['p_value']:.2e} | {block['I2_percent']:.1f}% |"
        assert row in text, row

    rules = _artifact_json(cfg, "research/rules_summary.json")
    var = rules["var_results"]
    hf = var["home_fouls_diff"]
    assert f"**{hf['coef']:.4f}** | [{hf['ci_low']:.4f}, {hf['ci_high']:.4f}] | **{hf['p_value']:.2e}**" in text
    assert f"| Total goals | {var['goals_total']['coef']:.4f} |" in text
    assert f"{var['goals_total']['p_value']:.4f}" in text
    assert "48,608" in text and "132,934" in text and "21 rich leagues" in text
    subs = rules["five_subs_results"]
    yt = subs["yellow_total"]
    assert f"**{yt['coef']:.4f}** (95% CI [{yt['ci_low']:.4f}, {yt['ci_high']:.4f}]) | **{yt['p_value']:.2e}**" in text
    assert f"| Total goals | {subs['goals_total']['coef']:.4f} | {subs['goals_total']['p_value']:.4f} |" in text
    assert "not estimable" in text.lower()
    assert rules["five_subs_n_estimable_outcomes"] == 5
    assert len(rules["five_subs_not_estimable"]) == 2

    ref = _artifact_json(cfg, "research/referee_lab_summary.json")
    assert f"{ref['n_matches']:,}" in text
    assert f"{ref['n_referees_total']} distinct referees, {ref['n_referees_analysed']}" in text
    icc = ref["variance_components"]["icc"]
    assert f"{icc:.5f}" in text and f"{icc * 100:.2f}%" in text
    assert f"{ref['sd_referee_eb_card_diff']:.4f}" in text
    assert f"{ref['p95_minus_p05_eb_card_diff']:.4f}" in text
    wls = ref["home_win_on_eb_card_bias_wls"]
    assert f"**{wls['slope']:.4f}** (SE {wls['std_err']:.4f}, p = {wls['p_value']:.2e})" in text
    egs = ref["england_vs_scotland"]
    assert f"{egs['mean_eb_england']:.4f} vs {egs['mean_eb_scotland']:.4f} (Welch t = {egs['welch_t']:.2f}, p = {egs['p_value']:.4f})" in text
    assert "72,949" in text

    promo = _artifact_json(cfg, "research/promotion_summary.json")
    paired = promo["pre_to_first_paired"]
    assert f"**{promo['n_promotion_events']} promotion events**" in text
    assert f"**{paired['mean_ppg_drop']:.3f}** (SE {paired['se_ppg_drop']:.3f}, t = {paired['t_ppg_drop']:.2f}, p = {paired['p_ppg_drop']:.2e})" in text
    assert f"1.865 to {paired['mean_ppg_first']:.3f}" in text
    ev0 = next(r for r in promo["event_regression"] if r["model"] == "event_m1_to_3_ref_event_m1" and r["term"] == "event_0")
    assert f"**{ev0['coef']:.4f}** (95% CI **[{ev0['ci_low']:.4f}, {ev0['ci_high']:.4f}]**" in text
    assert f"{promo['survival']['share_still_in_promoted_league_year1'] * 100:.1f}%" in text
    assert f"{promo['survival']['share_relegated_within_3_seasons'] * 100:.1f}%" in text
    assert f"{promo['survival']['share_promoted_again_within_3_seasons_tier_gt1'] * 100:.1f}%" in text


def test_readme_data_ratings_simulation_and_quickstart_match_artifacts(cfg):
    text = README.read_text(encoding="utf-8")
    forensic = _artifact_json(cfg, "audit/forensic_remediation_report.json")
    assert f"{forensic['rows']['silver_clean_rows']:,}" in text
    assert f"{forensic['silver_sha256']}" in text
    assert f"{forensic['entity_resolution']['unique_team_ids']:,} canonical clubs" in text
    assert f"{forensic['n_files']} workbooks" in text or "47 workbooks" in text
    bronze = _artifact_json(cfg, "bronze/ingest_audit.json")
    dropped = bronze["n_columns_dropped_euro"] + bronze["n_columns_dropped_extra"]
    assert dropped == 30869
    assert "30,869" in text

    ratings = _artifact_json(cfg, "gold/ratings_summary.json")
    top = ratings["top25_global"][0]
    assert top["team_name"] == "Bayern Munich"
    assert f"Bayern Munich ({top['elo']:.1f}" in text
    for model, key in [("golo", "golo"), ("elo", "elo"), ("pi", "pi"), ("glicko", "glicko"), ("dc", "dc")]:
        rps = ratings["league_season_eval_mean"][f"{key}_rps"]
        ll = ratings["league_season_eval_mean"][f"{key}_logloss"]
        assert f"{rps:.5f} | {ll:.5f}" in text, model
    checks = ratings["dc_checks"]
    assert f"{checks['max_abs_matrix_sum_error']:.2e}" in text

    guard = _artifact_json(cfg, "features/leakage_guard_report.json")
    assert guard["all_passed"] is True
    assert f"{guard['n_feature_rows']:,}".replace(",", ",") in text.replace("296,196", "296,196")
    assert "296,196" in text and "59 pre-match features" in text
    assert f"{guard['future_perturbation']['n_future_rows_perturbed']:,}" in text

    live = _artifact_json(cfg, "simulation/live_summary.json")
    assert live["seed"] >= 20261225 and live["n_sims"] == 10000
    assert f"seed `{live['seed']}`" in text
    by_code = {lg["league_code"]: lg for lg in live["leagues"]}
    assert {"AUT", "DNK", "JPN", "MEX", "POL", "ROU", "RUS", "SWZ"} <= set(by_code)
    for lg in live["leagues"]:
        row_start = (
            f"| {lg['league_code']} | {lg['as_of_date']} | {lg['played_matches']} "
            f"| {lg['n_remaining']} | {lg['teams']} | {lg['title_favourite']} "
            f"| {lg['title_favourite_prob']:.3f} | {lg['second_favourite']} "
            f"| {lg['second_favourite_prob']:.3f} |"
        )
        assert row_start in text, row_start
    total_teams = sum(int(lg["teams"]) for lg in live["leagues"])
    total_remaining = sum(int(lg["n_remaining"]) for lg in live["leagues"])
    assert f"{total_teams} teams" in text and f"{total_remaining:,}" in text

    hist = _artifact_json(cfg, "simulation/historical_summary.json")
    overall = {r["case_type"]: r for r in hist["backvalidation_overall"]}
    assert f"**{overall['historical_at_stake']['mean_brier_skill_vs_base']:.3f}**" in text
    assert f"**{overall['backtest_season']['mean_brier_skill_vs_base']:.3f}**" in text
    assert "six as-of cases" in text and "24 case-objective rows" in text

    cf = _artifact_json(cfg, "simulation/counterfactual_summary.json")
    agg = {(r["scenario"], r["objective"]): r for r in cf["aggregate"]}
    for (scenario, objective), r in agg.items():
        line = f"| {scenario} | {objective} | {r['n_league_team_rows']} | {r['mean_abs_delta']:.5f} | {r['max_abs_delta']:.4f} |"
        assert line in text, line
    assert "0.5645" in text and "0.9958" in text and "0.4313" in text

    for command in [
        'pip install -e ".[dev]"',
        "pitchatlas verify",
        "pitchatlas all --force",
        "python -m uvicorn app.api:app --host 127.0.0.1 --port 8000",
        "streamlit run app/dashboard.py",
        "npm run dev",
        "npm run build",
        "docker compose up --build",
        "start_pitchatlas.ps1",
        "pytest -v",
        "ruff check .",
    ]:
        assert command in text, command
    # Quickstart commands mirror real entrypoints.
    cli = (ROOT / "src" / "pitchatlas" / "cli.py").read_text(encoding="utf-8")
    for name in ["verify", "status", "all", "ingest", "ratings", "features", "arena", "explain", "simulate",
                 "counterfactual", "research", "figures", "report", "handoff", "serve", "dashboard"]:
        assert re.search(rf"^def {name}\b|@app\.command\(\"{name}\"\)|@app\.command\('{name}'\)", cli, re.M), name
    ts = (ROOT / "frontend" / "package.json").read_text(encoding="utf-8")
    assert '"dev": "next dev"' in ts and '"build": "next build"' in ts


def test_readme_and_new_packaging_files_are_pure_football():
    pat = forbidden_pattern()
    files = [
        ROOT / "README.md",
        ROOT / "Dockerfile",
        ROOT / "docker-compose.yml",
        ROOT / ".dockerignore",
        ROOT / ".gitignore",
        ROOT / "start_pitchatlas.ps1",
        ROOT / ".github" / "workflows" / "ci.yml",
    ]
    for path in files:
        assert path.is_file(), path
        text = path.read_text(encoding="utf-8")
        hits = [m.group(0) for m in pat.finditer(text)]
        assert hits == [], f"{path.name}: {hits[:5]}"


# ---------------------------------------------------------------------------
# Research report integrity
# ---------------------------------------------------------------------------


def test_research_report_embeds_valid_figures_and_matches_manifest(cfg):
    assert REPORT.is_file()
    text = REPORT.read_text(encoding="utf-8")
    links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    manifest = _json(cfg.report("figures_manifest.json"))
    expected = [f"figures/{f['file']}" for f in manifest["figures"]]
    assert len(links) == 16
    assert sorted(links) == sorted(expected)
    for fig in manifest["figures"]:
        path = cfg.report("figures", fig["file"])
        assert path.is_file()
        raw = path.read_bytes()
        assert len(raw) == fig["bytes"]
        assert hashlib.sha256(raw).hexdigest() == fig["sha256"]
    for f in manifest["figures"]:
        assert f["file"] in text
    assert text.startswith("# PitchAtlas Research Report")
    assert "## 0. Executive summary" in text
    assert "### 6.1 Home Advantage over 31 years" in text
    assert "### 6.2 COVID-19 and home advantage: 38-league meta-analysis" in text
    assert "### 6.3 VAR adoption and five-substitutions shock (DiD)" in text
    assert "### 6.4 British referee lab" in text
    assert "### 6.5 Promotion shock across six national pyramids" in text
    assert "TODO" not in text and "FIXME" not in text


def test_handoff_manifest_records_complete_deliverables(cfg):
    handoff = _artifact_json(cfg, "handoff_manifest.json")
    assert handoff["checks_all_passed"] is True
    assert all(handoff["checks"].values())
    assert handoff["missing_required_artifacts"] == []
    assert handoff["counts"]["n_figures"] == 16
    assert handoff["counts"]["n_missing_required"] == 0
    assert handoff["terminology_scan"]["n_hits"] == 0
    assert handoff["terminology_scan"]["n_files_scanned"] >= 120
    assert len(handoff["figures"]) == 16
    assert all(f["exists"] for f in handoff["figures"])
    rec = handoff["report"]
    raw = REPORT.read_bytes()
    assert rec["bytes"] == len(raw)
    assert rec["sha256"] == hashlib.sha256(raw).hexdigest()
    assert rec["n_figures_embedded"] == 16
    assert rec["n_lines"] == len(REPORT.read_text(encoding="utf-8").splitlines())
    for name, item in handoff["artifacts"].items():
        rel_path = (item.get("path") or item.get("rel_path") or name) if isinstance(item, dict) else item
        assert (ROOT / rel_path).exists() or (cfg.root / rel_path).exists() or (cfg.root / "artifacts" / name).exists()


# ---------------------------------------------------------------------------
# Packaging, CI and launcher
# ---------------------------------------------------------------------------


def test_gitignore_excludes_heavy_and_ephemeral_files_but_keeps_deliverables():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    for required in [
        "*.xlsx", "*.xls", "*.xlsm", "*.duckdb", "*.parquet",
        "__pycache__/", ".pytest_cache/", ".ruff_cache/", ".mypy_cache/",
        ".venv/", "venv/", "node_modules/", ".next/",
        ".DS_Store", "Thumbs.db", "desktop.ini", "*.log", ".env",
    ]:
        assert required in lines, required
    assert "*.json" not in lines
    assert "reports/" not in lines
    assert "reports/figures" not in lines
    assert "artifacts/" not in lines
    assert "*.png" not in lines
    assert "*.md" not in lines
    assert "!artifacts/**/*.json" in lines
    assert "!reports/figures/*.png" in lines
    assert "!reports/*.md" in lines
    assert "SVG" not in text and "svg" not in text


def test_dockerfile_and_compose_define_both_services_with_healthchecks():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.startswith("FROM python:3.13-slim")
    for needle in [
        "COPY pyproject.toml README.md ./",
        "COPY src ./src",
        "COPY app ./app",
        "COPY artifacts ./artifacts",
        "COPY reports ./reports",
        "pip install --no-cache-dir -e .",
        "EXPOSE 8000 8501",
        "HEALTHCHECK",
        "http://127.0.0.1:8000/health",
        'CMD ["python", "-m", "uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]',
    ]:
        assert needle in dockerfile, needle

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert set(compose["services"]) == {"api", "dashboard"}
    api = compose["services"]["api"]
    dashboard = compose["services"]["dashboard"]
    assert "8000:8000" in api["ports"]
    assert "8501:8501" in dashboard["ports"]
    assert all("build" in svc and svc["build"]["dockerfile"] == "Dockerfile" for svc in (api, dashboard))
    api_hc = " ".join(api["healthcheck"]["test"])
    dash_hc = " ".join(dashboard["healthcheck"]["test"])
    assert "http://127.0.0.1:8000/health" in api_hc
    assert "http://127.0.0.1:8501/_stcore/health" in dash_hc
    assert api["healthcheck"]["interval"] and api["healthcheck"]["retries"] >= 3
    assert dashboard["healthcheck"]["start_period"] and dashboard["healthcheck"]["retries"] >= 3
    dash_cmd = " ".join(dashboard["command"])
    assert "streamlit run app/dashboard.py" in dash_cmd
    assert "--server.port=8501" in dash_cmd
    assert "--server.address=0.0.0.0" in dash_cmd
    assert api["environment"]["PITCHATLAS_ROOT"] == "/app"
    assert dashboard["environment"]["PITCHATLAS_ROOT"] == "/app"

    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for required in [".git", "frontend", "node_modules", ".next/", ".venv", "__pycache__", "*.xlsx", "*.duckdb", "tests"]:
        assert required in ignore, required
    assert "artifacts" not in ignore and "reports" not in ignore


def test_ci_workflow_runs_ruff_pytest_and_frontend_checks():
    wf_path = ROOT / ".github" / "workflows" / "ci.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    on = wf.get("on") or wf.get(True)
    assert "push" in on and "pull_request" in on
    assert {"python", "frontend"} <= set(wf["jobs"])
    py = wf["jobs"]["python"]["steps"]
    py_text = "\n".join(
        str(s.get("run", "")) + " " + str(s.get("uses", "")) + " " + str(s.get("with", ""))
        for s in py
    )
    assert "actions/checkout@v4" in py_text
    assert "actions/setup-python@v5" in py_text
    assert "'python-version': '3.13'" in py_text
    assert 'pip install --no-cache-dir -e ".[dev]"' in py_text
    assert "download.pytorch.org/whl/cpu" in py_text
    assert "ruff check ." in py_text
    assert "pytest -v" in py_text
    assert any("ruff" in str(s.get("run", "")) and "Lint" in str(s.get("name", "")) for s in py)
    assert any("pytest" in str(s.get("run", "")) for s in py)

    fe = wf["jobs"]["frontend"]
    assert fe["defaults"]["run"]["working-directory"] == "frontend"
    fe_text = "\n".join(str(s.get("run", "")) for s in fe["steps"])
    assert "npm ci" in fe_text
    assert "npx tsc --noEmit" in fe_text
    assert "npm run build" in fe_text
    assert "cache-dependency-path: frontend/package-lock.json" in yaml.safe_dump(fe)


def test_launcher_checks_ports_polls_health_and_supports_webpack_switch():
    script = (ROOT / "start_pitchatlas.ps1").read_text(encoding="utf-8")
    for needle in [
        "[switch]$Webpack",
        "GetIPGlobalProperties",
        "GetActiveTcpListeners",
        "$ApiPort = 8000",
        "$WebPort = 3000",
        "is already in use",
        'Start-Process -FilePath "python"',
        '"app.api:app"',
        '"--host", "127.0.0.1", "--port", "$ApiPort"',
        'http://127.0.0.1:$ApiPort/health',
        "Invoke-WebRequest",
        "Start-Sleep -Seconds 1",
        "if ($Webpack) { $nextArgs += \"--webpack\" }",
        '$nextArgs += @("-p", "$WebPort")',
        "& npx @nextArgs",
        "Stop-Process -Id $apiProc.Id",
    ]:
        assert needle in script, needle
    # Both ports are probed through the shared loop and the API command is literal.
    assert "foreach ($port in @($ApiPort, $WebPort))" in script
    assert 'python -m uvicorn app.api:app --host 127.0.0.1 --port' in script
    assert "npx next dev --webpack -p 3000" in script or "$($nextArgs -join ' ')" in script

    if shutil.which("powershell") or shutil.which("pwsh"):
        exe = shutil.which("powershell") or shutil.which("pwsh")
        cmd = (
            "$errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{ROOT / 'start_pitchatlas.ps1'}', [ref]$null, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }"
        )
        proc = subprocess.run([exe, "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stdout + proc.stderr


def test_pyproject_declares_dev_tooling_and_ruff_configuration():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert project["readme"] == "README.md"
    assert (ROOT / project["readme"]).is_file()
    dev = project["optional-dependencies"]["dev"]
    assert any(dep.startswith("pytest") for dep in dev)
    assert any(dep.startswith("ruff") for dep in dev)
    assert data["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]
    ruff = data["tool"]["ruff"]
    assert ruff["line-length"] == 120
    assert ruff["target-version"] == "py311"
    lint = ruff["lint"]
    assert set(lint["select"]) >= {"E4", "E7", "E9", "F", "I"}
    assert "frontend" in ruff["extend-exclude"]
    assert "app/dashboard.py" in lint["per-file-ignores"]


def test_release_docs_reference_only_verified_local_assets():
    text = README.read_text(encoding="utf-8")
    for url in re.findall(r"https?://[^\s)`\"']+", text):
        # The README only links local docs; all visible URLs are localhost endpoints
        # in quickstart commands and must stay on loopback or the API docs path.
        host = url.split("://", 1)[1].split("/", 1)[0]
        assert host.startswith(("127.0.0.1", "localhost")), url
    # Markdown relative links resolve inside the repository.
    targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", text)
    local = [t for t in targets if not t.startswith(("http://", "https://", "#"))]
    assert "reports/PITCHATLAS_RESEARCH_REPORT.md" in local
    for target in local:
        assert (ROOT / target).is_file(), target
