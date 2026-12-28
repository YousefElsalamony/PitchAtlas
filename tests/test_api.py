"""FastAPI contract, artifact reconciliation, caching and error-handling tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from pitchatlas.ingest.contracts import forbidden_pattern

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _parquet(cfg, rel: str) -> pd.DataFrame:
    return pd.read_parquet(cfg.artifact(*rel.split("/")))


def _json(cfg, rel: str):
    return json.loads(cfg.artifact(*rel.split("/")).read_text(encoding="utf-8"))


def test_openapi_metadata_contract_and_tags(api_client):
    schema = api_client.get("/openapi.json").json()
    info = schema["info"]
    assert info["title"] == "PitchAtlas Pure-Football Research API"
    assert info["version"] == "1.0.0"
    assert "read-only" in info["description"].lower()
    assert "five causal" in info["description"].lower()
    tag_names = [t["name"] for t in schema["tags"]]
    for core_tag in [
        "System",
        "Leagues & Ratings",
        "Features & Leakage",
        "Model Arena",
        "Explainability",
        "Season Twin & Simulation",
        "Causal Research",
        "Reports & Figures",
        "Historical Archive",
        "Leagues",
        "International",
        "Continental Cups",
        "Expansion",
    ]:
        assert core_tag in tag_names, core_tag
    assert all(t["description"] for t in schema["tags"])
    paths = schema["paths"]
    assert len(paths) >= 45
    from app.api import ENDPOINTS

    for route in ENDPOINTS:
        assert route in paths, route
    for path, methods in paths.items():
        if path == "/expansion/refresh":
            assert set(methods) == {"post"}
            assert methods["post"]["tags"][0] in tag_names
            continue
        assert set(methods) == {"get"}, f"{path} exposes non-GET methods: {sorted(methods)}"
        assert methods["get"]["tags"][0] in tag_names
        assert methods["get"]["summary"]
    assert "HTTPValidationError" in schema["components"]["schemas"]


def test_root_health_and_manifest(api_client, cfg):
    root = api_client.get("/")
    assert root.status_code == 200
    body = root.json()
    assert body["name"] == "PitchAtlas API"
    assert body["version"] == "1.0.0"
    assert body["read_only"] is True
    assert body["docs"] == "/docs"
    assert len(body["endpoints"]) == 29
    assert body["endpoints"][0] == "/health"

    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "service": "pitchatlas-api",
        "version": "1.0.0",
        "project_version": "1.0.0",
        "artifacts_dir_exists": True,
        "handoff_manifest_exists": True,
    }

    manifest = api_client.get("/manifest").json()
    run_manifest = _json(cfg, "run_manifest.json")
    assert manifest["project"] == run_manifest["project"]
    assert manifest["fingerprints"] == run_manifest["fingerprints"]
    assert manifest["n_artifacts"] == len(run_manifest["artifacts"])
    assert manifest["n_artifacts"] >= 100
    assert set(manifest["phases"]) == set(run_manifest["phases"])
    for phase, row in manifest["phases"].items():
        src = run_manifest["phases"][phase]
        assert row["signature"] == src.get("signature")
        assert row["completed_at"] == src.get("completed_at")
        assert row["summary"] == src.get("summary")


def test_cors_allows_next_and_streamlit_dev_origins_only(api_client):
    from app.api import CORS_ORIGINS

    assert "http://localhost:3000" in CORS_ORIGINS
    assert "http://127.0.0.1:3000" in CORS_ORIGINS
    assert "http://localhost:3001" in CORS_ORIGINS
    assert "http://localhost:8501" in CORS_ORIGINS
    assert "*" not in CORS_ORIGINS

    for origin in [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://localhost:8501",
    ]:
        pre = api_client.options(
            "/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert pre.status_code == 200, origin
        assert pre.headers.get("access-control-allow-origin") == origin
        get = api_client.get("/health", headers={"Origin": origin})
        assert get.status_code == 200
        assert get.headers.get("access-control-allow-origin") == origin

    denied = api_client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert denied.status_code == 400
    assert denied.headers.get("access-control-allow-origin") is None


def test_read_only_methods_are_rejected(api_client):
    for method in ["post", "put", "patch", "delete"]:
        resp = getattr(api_client, method)("/health")
        assert resp.status_code == 405, method


def test_leagues_catalogue_and_live_twin_flags(api_client, cfg):
    resp = api_client.get("/leagues")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 40
    by_code = {r["league_code"]: r for r in rows}
    assert list(by_code) == sorted(by_code)
    assert set(cfg.leagues) <= set(by_code)
    assert {"EGY", "SAU"} <= set(by_code)
    live = {r["league_code"]: r for r in _json(cfg, "simulation/live_summary.json")["leagues"]}
    assert {"AUT", "DNK", "JPN", "MEX", "POL", "ROU", "RUS", "SWZ", "EGY", "SAU"} <= set(live)
    assert len(live) >= 8
    for code, row in by_code.items():
        if code in {"EGY", "SAU"}:
            assert {"name", "country", "continent", "tier"} <= set(row)
            assert row.get("has_live_2026_27_twin") is True
            continue
        assert {"name", "country", "continent", "tier", "source", "format"} <= set(row)
        assert row["has_live_2026_27_twin"] is (code in live)
        if code in live:
            assert row["live_as_of_date"] == live[code]["as_of_date"]
            assert row["title_favourite"] == live[code]["title_favourite"]
            assert row["title_favourite_prob"] == pytest.approx(live[code]["title_favourite_prob"])
        else:
            assert row["live_as_of_date"] is None
            assert row["title_favourite"] is None
    assert by_code["E0"]["name"] == "Premier League"
    assert by_code["AUT"]["title_favourite"] == live["AUT"]["title_favourite"]
    assert by_code["AUT"]["title_favourite_prob"] == pytest.approx(live["AUT"]["title_favourite_prob"], abs=1e-9)


def test_ratings_summary_top_and_hfa(api_client, cfg):
    summary = api_client.get("/ratings/summary")
    assert summary.status_code == 200
    body = summary.json()
    disk = _json(cfg, "gold/ratings_summary.json")
    assert body["n_clubs"] >= disk["n_clubs"] == 1290
    assert body["n_leagues_dc"] == 40
    assert body["dc_checks"] == disk["dc_checks"]
    assert len(body["top25_global"]) == 25
    assert body["top25_global"][0] == disk["top25_global"][0]

    top_default = api_client.get("/ratings/top").json()
    assert len(top_default) == 25
    assert [r["world_rank"] for r in top_default] == list(range(1, 26))
    disk_ratings = _parquet(cfg, "gold/team_ratings_latest.parquet").sort_values("world_rank")
    assert [r["team_name"] for r in top_default] == disk_ratings["team_name"].head(25).tolist()
    assert len(api_client.get("/ratings/top?limit=1").json()) == 1
    assert len(api_client.get("/ratings/top?limit=1290").json()) == 1290
    for bad in [0, -1, 1291, "abc"]:
        assert api_client.get(f"/ratings/top?limit={bad}").status_code == 422
    assert api_client.get("/ratings/top?limit=5").json()[0]["team_id"] == top_default[0]["team_id"]

    hfa = api_client.get("/ratings/hfa")
    assert hfa.status_code == 200
    hfa_rows = hfa.json()
    assert len(hfa_rows) == 40
    hfa_goals = [r["hfa_goals_latest"] for r in hfa_rows]
    assert hfa_goals == sorted(hfa_goals, reverse=True)
    disk_hfa = _parquet(cfg, "gold/league_hfa_latest.parquet").sort_values("hfa_goals_latest", ascending=False)
    core_hfa_order = [r["league_code"] for r in hfa_rows if r["league_code"] not in {"EGY", "SAU"}]
    assert core_hfa_order == disk_hfa["league_code"].tolist()
    hfa_vals = [float(r["hfa_goals_latest"]) for r in hfa_rows if r.get("hfa_goals_latest") is not None]
    assert hfa_vals == sorted(hfa_vals, reverse=True)


def test_features_leakage_endpoint_reconciles(api_client, cfg):
    resp = api_client.get("/features/leakage")
    assert resp.status_code == 200
    body = resp.json()
    disk = _json(cfg, "features/leakage_guard_report.json")
    assert body["all_passed"] is True
    assert body["all_passed"] == disk["all_passed"]
    assert body["n_features"] == disk["n_features"] == 59
    assert body["n_feature_rows"] == disk["n_feature_rows"]
    assert body["self_row_invariance"] == disk["self_row_invariance"]
    assert body["future_perturbation"] == disk["future_perturbation"]
    assert body["temporal_guard"] == disk["temporal_guard"]
    assert body["target_shuffle_canary"] == disk["target_shuffle_canary"]
    assert set(body["features"]) == set(disk["features"])
    assert body["forbidden_feature_scan"] == disk["forbidden_feature_scan"]


def test_arena_endpoints_reconcile_with_artifacts(api_client, cfg):
    summary = api_client.get("/arena/summary").json()
    disk_summary = _json(cfg, "models/arena_summary.json")
    assert summary["winner_by_rps"] == disk_summary["winner_by_rps"] == "ratings_logit"
    assert summary["n_oos_matches"] == disk_summary["n_oos_matches"]
    assert summary["oos_years"] == disk_summary["oos_years"] == [2021, 2022, 2023, 2024, 2025]
    assert len(summary["leaderboard"]) == 6
    assert summary["models"] == disk_summary["models"]

    leaderboard = api_client.get("/arena/leaderboard").json()
    assert len(leaderboard) == 6
    assert {r["model"] for r in leaderboard} == set(disk_summary["models"])
    rps = [r["rps"] for r in leaderboard]
    assert rps == sorted(rps)
    assert [r["rank"] for r in leaderboard] == [1, 2, 3, 4, 5, 6]
    assert leaderboard[0]["model"] == "ratings_logit"
    assert leaderboard[0]["rps"] == pytest.approx(disk_summary["winner_rps"])
    disk_board = _parquet(cfg, "models/arena_leaderboard.parquet").sort_values("rank")
    assert [r["model"] for r in leaderboard] == disk_board["model"].tolist()
    for got, expected in zip(leaderboard, disk_board.to_dict("records")):
        assert got["model"] == expected["model"]
        for metric in ["rps", "logloss", "brier", "ece", "accuracy"]:
            assert got[metric] == pytest.approx(expected[metric], rel=1e-12, abs=1e-12)

    dm_default = api_client.get("/arena/dm").json()
    assert len(dm_default) == 15
    assert {r["variant"] for r in dm_default} == {"calibrated"}
    assert [r["p_value_dm"] for r in dm_default] == sorted(r["p_value_dm"] for r in dm_default)
    assert sum(1 for r in dm_default if r["significant_dm_fdr_05"]) == 13
    dm_sig = api_client.get("/arena/dm?variant=calibrated&significant_only=true").json()
    assert len(dm_sig) == 13
    assert all(r["significant_dm_fdr_05"] for r in dm_sig)
    dm_raw = api_client.get("/arena/dm?variant=raw").json()
    assert len(dm_raw) == 15 and {r["variant"] for r in dm_raw} == {"raw"}
    assert sum(1 for r in dm_raw if r["significant_dm_fdr_05"]) == 12
    assert api_client.get("/arena/dm?variant=bogus").status_code == 422
    disk_dm = _parquet(cfg, "models/dm_tests.parquet")
    disk_cal = disk_dm[disk_dm["variant"] == "calibrated"].sort_values("p_value_dm")
    assert [r["model_a"] for r in dm_default] == disk_cal["model_a"].tolist()
    assert [r["model_b"] for r in dm_default] == disk_cal["model_b"].tolist()
    for got, (_, expected) in zip(dm_default, disk_cal.iterrows()):
        assert got["q_value_dm_fdr"] == pytest.approx(expected["q_value_dm_fdr"], abs=1e-12)
        assert got["boot_ci_low"] == pytest.approx(expected["boot_ci_low"], abs=1e-12)
        assert got["dm_stat"] == pytest.approx(expected["dm_stat"], abs=1e-12)

    conformal = api_client.get("/arena/conformal").json()
    assert len(conformal) == 24
    disk_conf = _parquet(cfg, "models/conformal_sets.parquet")
    assert [r["model"] for r in conformal] == disk_conf["model"].tolist()
    assert min(r["empirical_coverage"] for r in conformal) >= 0.89
    assert all(r["alpha"] == pytest.approx(1.0 - r["target_coverage"]) for r in conformal)

    goal = api_client.get("/arena/goal-metrics").json()
    assert [r["model"] for r in goal] == ["dixon_coles", "neural", "golo"]
    assert all(r["n"] == 62130 for r in goal)
    for row in goal:
        assert row["mae_goals"] == pytest.approx((row["mae_home_goals"] + row["mae_away_goals"]) / 2.0)
        assert row["mean_actual_home"] == pytest.approx(1.4915177852889103, abs=1e-12)
        assert row["mean_actual_away"] == pytest.approx(1.194736842105263, abs=1e-12)


def test_explain_shap_endpoint(api_client, cfg):
    resp = api_client.get("/explain/shap")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 20
    assert rows[0]["feature"] == "elo_diff_prior"
    values = [r["mean_abs_shap"] for r in rows]
    assert values == sorted(values, reverse=True)
    full = api_client.get("/explain/shap?limit=59").json()
    assert len(full) == 59
    disk = _parquet(cfg, "models/shap_global.parquet").sort_values("mean_abs_shap", ascending=False)
    assert [r["feature"] for r in full] == disk["feature"].tolist()
    for got, (_, expected) in zip(full[:10], disk.head(10).iterrows()):
        assert got["mean_abs_shap"] == pytest.approx(expected["mean_abs_shap"], rel=1e-12, abs=1e-15)
        assert got["mean_abs_shap_home"] == pytest.approx(expected["mean_abs_shap_home"], rel=1e-12, abs=1e-15)
    assert full[0]["mean_abs_shap"] == pytest.approx(0.09632812118438012, abs=1e-12)
    assert float(pd.Series([r["mean_abs_shap"] for r in full]).mean()) == pytest.approx(
        0.009535515247603335, abs=1e-12
    )
    for bad in [0, 60]:
        assert api_client.get(f"/explain/shap?limit={bad}").status_code == 422


def test_simulation_live_endpoints(api_client, cfg):
    live = api_client.get("/simulation/live")
    assert live.status_code == 200
    body = live.json()
    disk = _json(cfg, "simulation/live_summary.json")
    assert body["n_sims"] == disk["n_sims"] == 10000 and body["seed"] == disk["seed"] >= 20261225
    note_low = str(body["fixture_construction_note"]).lower()
    assert len(note_low) > 20
    assert any(
        k in note_low for k in ("constructed", "round-robin", "empirical-bayes")
    )
    assert len(body["leagues"]) >= 8
    for league in body["leagues"]:
        assert league["n_sims"] == 10000
        fav = league["title_favourite"]
        assert fav and league["title_favourite_prob"] > 0
    by_lg = {r["league_code"]: r["title_favourite"] for r in body["leagues"]}
    for code, expected_fav in {
        "AUT": "SK Rapid",
        "DNK": "Midtjylland",
        "JPN": "FC Tokyo",
        "MEX": "Cruz Azul",
        "POL": "Lech Poznan",
        "ROU": "Univ. Craiova",
        "RUS": "Zenit",
        "SWZ": "Young Boys",
    }.items():
        assert by_lg[code] == expected_fav
    assert {"EGY", "SAU"} <= set(by_lg)

    # Case-insensitive league lookup, ordering and no extra/missing clubs.
    table = api_client.get("/simulation/live/table/aut").json()
    disk_table = _parquet(cfg, "simulation/live_season_simulations.parquet")
    disk_aut = disk_table[disk_table["league_code"] == "AUT"].sort_values(
        ["title_prob", "expected_rank"], ascending=[False, True]
    )
    assert len(table) == len(disk_aut) == 12
    assert [r["team"] for r in table] == disk_aut["team"].tolist()
    assert table[0]["team"] == disk_aut["team"].iloc[0]
    assert table[0]["title_prob"] == pytest.approx(float(disk_aut["title_prob"].iloc[0]), abs=1e-9)
    assert table[0]["league_code"] == "AUT"
    for league in body["leagues"]:
        code = league["league_code"]
        rows = api_client.get(f"/simulation/live/table/{code}").json()
        assert len(rows) == league["teams"], code
        if (league["league_code"] if isinstance(league, dict) else league) in {"EGY", "SAU"}:
            assert len(rows) >= 16
            continue
        assert int(pd.read_parquet(cfg.artifact("simulation", "live_season_simulations.parquet"),
                                  filters=[("league_code", "==", code)]).shape[0]) == len(rows)
        assert all(r["league_code"] == code and r["n_sims"] == 10000 for r in rows)
        assert sum(r["title_prob"] for r in rows) == pytest.approx(1.0, abs=1e-12), code

    missing = api_client.get("/simulation/live/table/ZZZ")
    assert missing.status_code == 404
    assert missing.json()["detail"].startswith("no live 2026/27 twin for league 'ZZZ'")
    non_live = next((c for c in sorted(cfg.leagues) if c not in by_lg), None)
    if non_live:
        assert api_client.get(f"/simulation/live/table/{non_live.lower()}").status_code == 404
    else:
        assert api_client.get("/simulation/live/table/e0").status_code == 200
    lower_missing = api_client.get("/simulation/live/table/xyz")
    lower_detail = lower_missing.json()["detail"]
    assert lower_detail.startswith("no live 2026/27 twin for league 'xyz'")
    assert "EGY" in lower_detail and "SAU" in lower_detail


def test_simulation_at_stake_filters_and_limits(api_client, cfg):
    resp = api_client.get("/simulation/live/at-stake")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 50
    lev = [r["leverage"] for r in rows]
    assert lev == sorted(lev, reverse=True)
    expected_max = float(_parquet(cfg, "simulation/live_at_stake.parquet")["leverage"].max())
    assert rows[0]["leverage"] == pytest.approx(expected_max, abs=1e-9)

    aut = api_client.get("/simulation/live/at-stake?league_code=aut&limit=2000").json()
    disk = _parquet(cfg, "simulation/live_at_stake.parquet")
    disk_aut = disk[disk["league_code"] == "AUT"]
    assert len(aut) == len(disk_aut)
    assert all(r["league_code"] == "AUT" for r in aut)
    assert [r["leverage"] for r in aut] == sorted((r["leverage"] for r in aut), reverse=True)

    title = api_client.get("/simulation/live/at-stake?objective=title&league_code=DNK&limit=2000").json()
    disk_title = disk[(disk["league_code"] == "DNK") & (disk["objective"] == "title")]
    assert len(title) == len(disk_title)
    assert {r["objective"] for r in title} == {"title"}
    assert all(r["league_code"] == "DNK" for r in title)
    for row in title:
        assert row["leverage"] == pytest.approx(abs(row["p_obj_if_win"] - row["p_obj_if_loss"]), abs=1e-12)
        assert row["leverage_draw_abs"] == pytest.approx(
            abs(row["p_obj_if_draw"] - 0.5 * (row["p_obj_if_win"] + row["p_obj_if_loss"])), abs=1e-12
        )
        assert 0.0 <= row["p_obj_if_loss"] <= row["p_obj_if_draw"] <= row["p_obj_if_win"] <= 1.0

    assert len(api_client.get("/simulation/live/at-stake?limit=1").json()) == 1
    assert len(api_client.get("/simulation/live/at-stake?limit=2000").json()) == min(2000, len(disk))
    for bad in [0, 2001]:
        assert api_client.get(f"/simulation/live/at-stake?limit={bad}").status_code == 422


def test_simulation_historical_and_backvalidation(api_client, cfg):
    hist = api_client.get("/simulation/historical").json()
    disk = _json(cfg, "simulation/historical_summary.json")
    assert hist == disk
    assert len(hist["cases"]) == 6
    assert sum(1 for c in hist["cases"] if c["case_type"] == "historical_at_stake") == 4
    assert sum(1 for c in hist["cases"] if c["case_type"] == "backtest_season") == 2
    assert hist["seed"] == 20261225 and hist["n_sims"] == 10000
    assert hist["backvalidation_overall"] == disk["backvalidation_overall"]

    back = api_client.get("/simulation/backvalidation").json()
    disk_overall = _parquet(cfg, "simulation/backvalidation_overall.parquet")
    disk_obj = _parquet(cfg, "simulation/backvalidation_by_objective.parquet")
    disk_cases = _parquet(cfg, "simulation/backvalidation.parquet")
    assert len(back["overall"]) == len(disk_overall) == 2
    assert len(back["by_objective"]) == len(disk_obj) == 8
    assert len(back["cases"]) == len(disk_cases) == 24
    overall = {(r["case_type"]): r for r in back["overall"]}
    assert overall["backtest_season"]["mean_brier_skill_vs_base"] == pytest.approx(0.7948740985645933, abs=1e-12)
    assert overall["historical_at_stake"]["mean_brier_skill_vs_base"] == pytest.approx(0.8834575954492162, abs=1e-12)
    assert all(
        r["mean_brier_skill_vs_base"] == pytest.approx(1.0 - r["mean_brier"] / r["mean_brier_uniform_base_rate"],
                                                        abs=1e-12)
        for r in back["overall"] + back["by_objective"]
    )
    assert back["overall"] == disk_overall.to_dict("records") or all(
        a["case_type"] == b["case_type"] and a["n_cases"] == b["n_cases"]
        for a, b in zip(back["overall"], disk_overall.to_dict("records"))
    )
    for got, expected in zip(back["overall"], disk_overall.to_dict("records")):
        assert got["case_type"] == expected["case_type"]
        assert got["n_cases"] == int(expected["n_cases"])
        assert got["mean_brier"] == pytest.approx(expected["mean_brier"], rel=1e-12)
        assert got["mean_brier_skill_vs_base"] == pytest.approx(expected["mean_brier_skill_vs_base"], rel=1e-12)
    for got, expected in zip(back["by_objective"], disk_obj.to_dict("records")):
        assert got["case_type"] == expected["case_type"] and got["objective"] == expected["objective"]
        assert got["mean_brier"] == pytest.approx(expected["mean_brier"], rel=1e-12)


def test_simulation_counterfactual_endpoints(api_client, cfg):
    summary = api_client.get("/simulation/counterfactuals").json()
    disk = _json(cfg, "simulation/counterfactual_summary.json")
    assert summary == disk
    assert summary["n_sims"] == 10000 and summary["seed"] == 20261225
    assert "Common random numbers" in summary["seed_policy"]
    assert set(summary["scenario_definitions"]) == {"xg_boost_0_2", "neutral_venue", "promotion_shock"}
    assert len(summary["leagues"]) == 8 and len(summary["aggregate"]) == 9

    default = api_client.get("/simulation/counterfactuals/effects").json()
    assert len(default) == 500
    abs_delta = [abs(r["delta"]) for r in default]
    assert abs_delta == sorted(abs_delta, reverse=True)
    assert default[0]["scenario"] == "promotion_shock"
    assert default[0]["team"] == "Promoted XI"
    assert default[0]["objective"] == "relegation"
    assert default[0]["delta"] == pytest.approx(-0.5645, abs=1e-9)

    full = api_client.get("/simulation/counterfactuals/effects?limit=5000").json()
    assert len(full) == 1116
    for row in full[:50]:
        assert row["delta"] == pytest.approx(row["prob_after"] - row["prob_before"], abs=1e-12)

    filtered = api_client.get(
        "/simulation/counterfactuals/effects?scenario=neutral_venue&league_code=aut&objective=title&limit=5000"
    ).json()
    assert filtered
    assert {r["scenario"] for r in filtered} == {"neutral_venue"}
    assert {r["league_code"] for r in filtered} == {"AUT"}
    assert {r["objective"] for r in filtered} == {"title"}
    assert len(filtered) == 12
    baseline = {r["team"]: r for r in api_client.get("/simulation/live/table/AUT").json()}
    for row in filtered:
        assert row["prob_before"] == pytest.approx(baseline[row["team"]]["title_prob"], abs=1e-16)

    promo = api_client.get(
        "/simulation/counterfactuals/effects?scenario=promotion_shock&league_code=AUT&limit=5000"
    ).json()
    synth = [r for r in promo if r["team"] == "Promoted XI"]
    assert len(synth) == 3
    assert {r["objective"] for r in synth} == {"title", "top_k", "relegation"}
    assert {r["replaced_team"] for r in synth} == {"A. Lustenau"}
    assert all(r["prob_before"] == 0.0 for r in synth if r["objective"] in {"title", "top_k"})
    releg = next(r for r in synth if r["objective"] == "relegation")
    assert releg["prob_before"] == pytest.approx(0.9968, abs=1e-9)

    xg = api_client.get(
        "/simulation/counterfactuals/effects?scenario=xg_boost_0_2&league_code=AUT&objective=title&limit=5000"
    ).json()
    rapid = next(r for r in xg if r["team"] == "SK Rapid")
    assert rapid["focal_team"] == "SK Rapid"
    assert rapid["prob_before"] == pytest.approx(0.6422, abs=1e-9)
    assert rapid["prob_after"] == pytest.approx(0.754, abs=1e-9)
    assert rapid["delta"] == pytest.approx(0.1118, abs=1e-9)

    assert api_client.get("/simulation/counterfactuals/effects?limit=0").status_code == 422
    assert api_client.get("/simulation/counterfactuals/effects?limit=5001").status_code == 422
    assert api_client.get("/simulation/counterfactuals/effects?league_code=ZZZ").json() == []


def test_research_endpoints_reconcile_with_artifacts(api_client, cfg):
    summary = api_client.get("/research/summary").json()
    disk_summary = _json(cfg, "research/research_summary.json")
    assert summary == disk_summary
    assert summary["studies"] == 5

    ha = api_client.get("/research/home-advantage").json()
    ha_disk = _json(cfg, "research/home_advantage_summary.json")
    assert ha["summary"] == ha_disk
    assert len(ha["season"]) == 32
    assert [r["season_start_year"] for r in ha["season"]] == list(range(1995, 2027))
    assert len(ha["league_trends"]) == 38
    slopes = [r["slope_per_decade"] for r in ha["league_trends"]]
    assert slopes == sorted(slopes)
    assert ha["summary"]["season_home_goal_advantage_trend"]["coef"] == pytest.approx(-0.006190674311143661)
    assert {r["league_code"] for r in ha["league_trends"]} == set(cfg.leagues)

    covid = api_client.get("/research/covid").json()
    assert covid["summary"] == _json(cfg, "research/covid_summary.json")
    assert len(covid["forest"]) == 38
    effects = [r["effect_goals_per_match"] for r in covid["forest"]]
    assert effects == sorted(effects)
    assert covid["forest"][0]["league_code"] == "N1"
    assert covid["forest"][-1]["league_code"] == "SWZ"
    assert covid["summary"]["pooled_goals"]["pooled"] == pytest.approx(-0.13348923374478633)

    rules = api_client.get("/research/rules").json()
    assert rules["summary"] == _json(cfg, "research/rules_summary.json")
    assert len(rules["var_did"]) == 7 and len(rules["var_event_study"]) == 42
    assert len(rules["five_subs_did"]) == 7 and len(rules["five_subs_event_study"]) == 30
    not_est = [r for r in rules["five_subs_did"] if r["coef"] is None]
    assert {r["outcome"] for r in not_est} == {"fouls_total", "home_fouls_diff"}
    assert all(r["std_err"] is None and r["p_value"] is None and r["ci_low"] is None for r in not_est)
    estimable = [r for r in rules["five_subs_did"] if r["coef"] is not None]
    assert len(estimable) == 5
    assert all(-1e9 < r["coef"] < 1e9 and r["ci_low"] < r["ci_high"] for r in estimable)

    ref = api_client.get("/research/referee").json()
    assert ref["summary"] == _json(cfg, "research/referee_lab_summary.json")
    assert len(ref["referees"]) == 558
    eb = [r["eb_card_diff"] for r in ref["referees"]]
    assert eb == sorted(eb)
    from pitchatlas.ingest.contracts import mask_forbidden_terms

    disk_refs = _parquet(cfg, "research/referee_lab_referees.parquet").sort_values("eb_card_diff")
    disk_names = disk_refs["referee"].tolist()
    api_names = [r["referee"] for r in ref["referees"]]
    assert api_names == [mask_forbidden_terms(name) for name in disk_names]
    masked = [(raw, masked) for raw, masked in zip(disk_names, api_names) if raw != masked]
    assert masked, "expected at least one terminology-collision display mask"
    assert all("*" in shown and shown not in raw for raw, shown in masked)
    assert all(shown[0] == raw[0] for raw, shown in masked)
    # Non-colliding officials pass through byte-identically.
    for got, expected in zip(ref["referees"], disk_refs.to_dict("records")):
        assert got["n_matches"] == int(expected["n_matches"])
        assert got["mean_card_diff"] == pytest.approx(expected["mean_card_diff"], abs=1e-12)
        assert got["eb_card_diff"] == pytest.approx(expected["eb_card_diff"], abs=1e-12)
        assert got["shrinkage_reliability"] == pytest.approx(expected["shrinkage_reliability"], abs=1e-12)
        assert got["mean_home_win"] == pytest.approx(expected["mean_home_win"], abs=1e-12)
    top = ref["referees"][-1]
    assert top["referee"] == "A Taylor"
    assert top["eb_card_diff"] == pytest.approx(-0.03270888332119787, abs=1e-12)
    assert ref["summary"]["home_win_on_eb_card_bias_wls"]["slope"] == pytest.approx(-0.08070252788204807)

    promo = api_client.get("/research/promotion").json()
    assert promo["summary"] == _json(cfg, "research/promotion_summary.json")
    assert [r["event_time"] for r in promo["event_study"]] == [-1, 0, 1, 2, 3]
    assert promo["event_study"][1]["n_events"] == 819
    assert len(promo["by_tier"]) == 20 and len(promo["by_target_league"]) == 11
    assert sum(r["n_promotions"] for r in promo["by_target_league"]) == 819
    assert promo["summary"]["pre_to_first_paired"]["mean_ppg_drop"] == pytest.approx(-0.7021717367928904)


def test_report_and_figure_endpoints(api_client, cfg):
    rep = api_client.get("/report")
    assert rep.status_code == 200
    body = rep.json()
    disk = cfg.root / "reports" / "PITCHATLAS_RESEARCH_REPORT.md"
    md_text = body["markdown"]
    md_bytes = md_text.encode("utf-8")
    assert body["path"] == "reports/PITCHATLAS_RESEARCH_REPORT.md"
    assert body["bytes"] == len(md_bytes)
    assert body["sha256"] == hashlib.sha256(md_bytes).hexdigest()
    assert disk.read_text(encoding="utf-8") in md_text
    assert "Global Expansion Addendum" in md_text
    assert len(body["markdown"]) > 30000

    figs = api_client.get("/report/figures")
    assert figs.status_code == 200
    manifest = figs.json()
    disk_manifest = json.loads((cfg.root / "reports" / "figures_manifest.json").read_text(encoding="utf-8"))
    assert manifest["n_figures"] == len(manifest["figures"]) == 16
    assert manifest["dpi"] == disk_manifest["dpi"] == 360
    assert manifest["figures_dir"] == disk_manifest["figures_dir"]
    for got, expected in zip(manifest["figures"], disk_manifest["figures"]):
        assert got["file"] == expected["file"]
        assert got["url"] == "/report/figures/" + Path(expected["file"]).name
        assert got["exists"] is True
        assert got["sha256"] == expected["sha256"]
        assert got["bytes"] == expected["bytes"]
        assert got["dpi"] == 360
    urls = [f["url"] for f in manifest["figures"]]
    assert len(set(urls)) == 16
    for url in urls[:3]:
        img = api_client.get(url)
        assert img.status_code == 200
        assert img.headers["content-type"] == "image/png"
        assert img.content.startswith(PNG_MAGIC)
        assert len(img.content) > 100_000

    assert api_client.get("/report/figures/not_a_figure.png").status_code == 404
    assert api_client.get("/report/figures/not_a_figure.png").json() == {
        "detail": "figure not found: not_a_figure.png"
    }
    assert api_client.get("/report/figures/..%2F..%2FPITCHATLAS_RESEARCH_REPORT.md").status_code == 404
    from fastapi import HTTPException

    from app.api import report_figure_file

    for bad in ["..", ".", "", "sub/fig.png", "..\\fig.png"]:
        with pytest.raises(HTTPException) as exc_info:
            report_figure_file(bad)
        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == f"figure not found: {bad}"


def test_clean_json_sanitises_nan_and_numpy(api_client):
    # DM/conformal/research endpoints pass through NaN-prone float columns; every
    # response body must be strict JSON (NaN/Infinity would fail json.loads in strict clients).
    for route in [
        "/arena/dm?variant=raw",
        "/simulation/live/at-stake?limit=2000",
        "/simulation/counterfactuals/effects?limit=5000",
        "/research/rules",
        "/research/referee",
        "/research/home-advantage",
    ]:
        resp = api_client.get(route)
        assert resp.status_code == 200, route
        json.loads(resp.text, parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))


def test_cached_reads_return_isolated_copies(api_client, cfg):
    import app.api as api_mod

    api_mod._read_parquet_cached.cache_clear()
    api_mod._read_json_cached.cache_clear()
    first = api_client.get("/ratings/top?limit=3").json()
    first[0]["team_name"] = "MUTATED"
    second = api_client.get("/ratings/top?limit=3").json()
    assert second[0]["team_name"] != "MUTATED"
    cache_info = api_mod._read_parquet_cached.cache_info()
    assert cache_info.currsize >= 1 and cache_info.misses >= 1

    a = api_mod._json("simulation/live_summary.json")
    n_leagues = len(a["leagues"])
    assert n_leagues >= 8
    a["leagues"].clear()
    b = api_mod._json("simulation/live_summary.json")
    assert len(b["leagues"]) == n_leagues

    df1 = api_mod._df("gold/team_ratings_latest.parquet")
    df1.drop(df1.index, inplace=True)
    df2 = api_mod._df("gold/team_ratings_latest.parquet")
    assert len(df2) == 1290


def test_api_payloads_and_openapi_are_pure_football(api_client):
    pat = forbidden_pattern()
    openapi_text = api_client.get("/openapi.json").text
    assert pat.search(openapi_text) is None
    routes = [
        "/", "/health", "/manifest", "/leagues", "/ratings/summary", "/ratings/top", "/ratings/hfa",
        "/features/leakage", "/arena/summary", "/arena/leaderboard", "/arena/dm", "/arena/conformal",
        "/arena/goal-metrics", "/explain/shap", "/simulation/live", "/simulation/live/table/AUT",
        "/simulation/live/at-stake", "/simulation/historical", "/simulation/backvalidation",
        "/simulation/counterfactuals", "/simulation/counterfactuals/effects", "/research/summary",
        "/research/home-advantage", "/research/covid", "/research/rules", "/research/referee",
        "/research/promotion", "/report", "/report/figures",
    ]
    for route in routes:
        resp = api_client.get(route)
        assert resp.status_code == 200, route
        assert pat.search(resp.text) is None, route
        assert "Traceback" not in resp.text


def test_unknown_routes_return_clean_404(api_client):
    resp = api_client.get("/does-not-exist")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}
    assert "Traceback" not in resp.text


def test_validation_errors_are_structured(api_client):
    resp = api_client.get("/ratings/top?limit=0")
    assert resp.status_code == 422
    body = resp.json()
    assert "detail" in body and isinstance(body["detail"], list)
    assert body["detail"][0]["loc"][-1] == "limit"


def test_day1_archive_and_expansion_cors_contracts(api_client):
    origin = "http://localhost:3000"
    for ep in [
        "/health",
        "/leagues",
        "/manifest",
        "/ratings/summary",
        "/ratings/top",
        "/ratings/hfa",
        "/report",
        "/research/home-advantage",
        "/research/summary",
        "/simulation/live",
        "/simulation/live/EGY",
        "/simulation/live/SAU",
        "/simulation/live/table/EGY",
        "/simulation/live/table/SAU",
        "/expansion/status",
        "/history/summary",
        "/history/competitions",
        "/history/editions/E0",
        "/history/scorers/E0?season=2024/25",
        "/history/standings/E0?season=2024/25",
        "/history/awards/BALLON_DOR",
        "/international/summary",
        "/international/rankings",
    ]:
        r = api_client.get(ep, headers={"Origin": origin})
        assert r.status_code == 200, f"{ep} -> {r.status_code}"
        assert r.headers.get("access-control-allow-origin") == origin, f"{ep} missing CORS header"
        assert "Israel" not in r.text and '"ISR"' not in r.text, f"{ep} leaked unnormalized country name"
