"""2026/27 live season twin, historical backtests, at-stake leverage and what-ifs."""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import pytest

LIVE_LEAGUES = {"AUT", "DNK", "JPN", "MEX", "POL", "ROU", "RUS", "SWZ"}
FIXTURE_COUNTS = {
    "AUT": 86, "DNK": 72, "JPN": 181, "MEX": 174,
    "POL": 144, "ROU": 134, "RUS": 224, "SWZ": 105,
}
TEAM_COUNTS = {
    "AUT": 12, "DNK": 12, "JPN": 20, "MEX": 18,
    "POL": 18, "ROU": 16, "RUS": 16, "SWZ": 12,
}
OBJECTIVE_TO_COLUMN = {
    "title": "title_prob",
    "top_k": "top_k_prob",
    "top_k_alt": "top_k_alt_prob",
    "relegation": "relegation_prob",
}


def _sim(cfg, name: str) -> pd.DataFrame:
    return pd.read_parquet(cfg.artifact("simulation", name))


def test_live_fixture_template_and_lambdas_reconcile(cfg, json_loader, live_fixtures):
    summary = json_loader("simulation/live_summary.json")
    combined = json_loader("simulation/simulation_summary.json")
    assert summary["n_sims"] == 10000 and summary["seed"] >= 20261225
    assert summary["season_label"] == "2026/27"
    assert summary["fixture_construction"] == combined["live"]["fixture_construction"]
    note_low = str(summary["fixture_construction_note"]).lower()
    assert len(note_low) > 20
    assert any(
        k in note_low for k in ("constructed", "round-robin", "empirical-bayes")
    )

    assert len(live_fixtures) == sum(r["n_remaining"] for r in summary["leagues"])
    assert live_fixtures.columns.tolist() == [
        "league_code", "season_label", "match_id", "home_team", "away_team",
        "lambda_home", "lambda_away",
    ]
    exp_fc = {r["league_code"]: r["n_remaining"] for r in summary["leagues"] if r["n_remaining"] > 0}
    assert live_fixtures.groupby("league_code").size().to_dict() == exp_fc
    assert live_fixtures.groupby("league_code")["match_id"].nunique().to_dict() == exp_fc
    assert not live_fixtures.duplicated(["league_code", "match_id"]).any()
    assert (live_fixtures["home_team"] != live_fixtures["away_team"]).all()
    assert live_fixtures["season_label"].eq("2026/27").all()
    lambda_cols = live_fixtures[["lambda_home", "lambda_away"]]
    assert float(lambda_cols.min().min()) > 0.0
    core_lams = live_fixtures.loc[
        live_fixtures["league_code"].isin(LIVE_LEAGUES), ["lambda_home", "lambda_away"]
    ]
    assert float(core_lams.max().max()) == pytest.approx(4.0)
    assert float(lambda_cols.max().max()) <= 5.5 + 1e-12
    assert (live_fixtures["lambda_home"] <= 5.5 + 1e-12).all()
    assert (live_fixtures["lambda_away"] <= 5.5 + 1e-12).all()

    by_league_summary = {row["league_code"]: row for row in summary["leagues"]}
    for league_code, construction in summary["fixture_construction"].items():
        assert construction["fallback_double_round_robin"] is False
        assert construction["template_season"] in {"2025", "2025/26"}
        assert construction["remaining_fixtures"] == FIXTURE_COUNTS[league_code]
        exp_t = next(r["teams"] for r in summary["leagues"] if r["league_code"] == league_code)
        assert construction["teams"] == exp_t
        assert 0 < construction["remaining_min_per_team"] <= construction["remaining_max_per_team"]
        assert by_league_summary[league_code]["played_matches"] == construction["played_matches"]
        sub = live_fixtures[live_fixtures["league_code"] == league_code]
        assert len(sub) == construction["remaining_fixtures"]
        counts = pd.concat([sub["home_team"], sub["away_team"]]).value_counts()
        assert len(counts) == construction["teams"]
        assert int(counts.min()) == construction["remaining_min_per_team"]
        assert int(counts.max()) == construction["remaining_max_per_team"]

    # The stored fixture expected goals equal the fitted league attack/defence
    # model with home advantage, capped at 4.0 expected goals.
    params = _sim(cfg, "live_dc_params.parquet")
    p = params[["league_code", "team", "attack", "defence_weakness"]]
    m = live_fixtures.merge(
        p.rename(columns={"team": "home_team", "attack": "att_h", "defence_weakness": "dfc_h"}),
        on=["league_code", "home_team"], how="left",
    ).merge(
        p.rename(columns={"team": "away_team", "attack": "att_a", "defence_weakness": "dfc_a"}),
        on=["league_code", "away_team"], how="left",
    )
    g = params.groupby("league_code")[["gamma", "rho"]].first()
    m = m.join(g, on="league_code")
    assert m[["att_h", "dfc_h", "att_a", "dfc_a"]].notna().all().all()
    raw_h = np.exp(m["att_h"] + m["dfc_a"] + m["gamma"])
    raw_a = np.exp(m["att_a"] + m["dfc_h"])
    cap = np.where(m["league_code"].isin(LIVE_LEAGUES), 4.0, 5.5)
    exp_h = np.clip(raw_h, 0.0, cap)
    exp_a = np.clip(raw_a, 0.0, cap)
    np.testing.assert_allclose(m["lambda_home"], exp_h, rtol=0, atol=1e-12)
    np.testing.assert_allclose(m["lambda_away"], exp_a, rtol=0, atol=1e-12)
    # The cap binds for a handful of fixtures only.
    assert 0 < int((raw_h > 4.0).sum()) < max(10, int(0.05 * len(live_fixtures)))
    assert 0 <= int((raw_a > 4.0).sum()) < max(10, int(0.05 * len(live_fixtures)))

    fixture_teams = set(zip(live_fixtures["league_code"], live_fixtures["home_team"])) | set(
        zip(live_fixtures["league_code"], live_fixtures["away_team"])
    )
    assert len(fixture_teams) == sum(r["teams"] for r in summary["leagues"] if r["n_remaining"] > 0)
    assert fixture_teams.issubset(set(zip(params["league_code"], params["team"])))
    assert len(params) >= len(fixture_teams)


def test_live_dc_params_invariants(cfg):
    params = _sim(cfg, "live_dc_params.parquet")
    assert params.shape[1] == 13 and len(params) >= 152
    assert LIVE_LEAGUES <= set(params["league_code"])
    assert not params.duplicated(["league_code", "team"]).any()
    assert float(params.groupby("league_code")["attack"].mean().abs().max()) < 1e-15
    core_dc = params[params["league_code"].isin(LIVE_LEAGUES)]
    core_def = core_dc.groupby("league_code")["defence_weakness"].mean().abs()
    assert float(core_def.max()) < 1e-15
    assert np.isfinite(params["defence_weakness"]).all()
    all_def = params.groupby("league_code")["defence_weakness"].mean().abs()
    assert float(all_def.max()) < 1.0
    assert params.groupby("league_code")["gamma"].nunique().max() == 1
    assert params.groupby("league_code")["rho"].nunique().max() == 1
    assert core_dc["xi"].nunique() == 1
    assert float(core_dc["xi"].iloc[0]) == pytest.approx(0.0045)
    assert params["xi"].between(0.0, 0.05).all()
    assert core_dc["fit_seasons_min"].eq(2024).all()
    assert params["fit_seasons_min"].between(2020, 2026).all()
    assert (params["fit_seasons_min"] <= params["fit_seasons_max"]).all()
    assert params["fit_seasons_max"].eq(2026).all()
    assert params["n_matches"].gt(0).all()
    assert (params["train_start"] < params["train_end"]).all()
    assert params["rho"].between(-0.2, 0.1).all()
    assert core_dc["gamma"].between(0.2, 0.45).all()
    assert params["gamma"].between(0.0, 0.5).all()


def test_live_season_simulation_marginals_and_summary(cfg, json_loader, live_simulations):
    summary = json_loader("simulation/live_summary.json")
    expected_team_counts = {r["league_code"]: r["teams"] for r in summary["leagues"]}
    expected_fixture_counts = {r["league_code"]: r["n_remaining"] for r in summary["leagues"]}
    assert len(live_simulations) == sum(expected_team_counts.values())
    assert len(live_simulations.columns) == 22
    assert LIVE_LEAGUES <= set(live_simulations["league_code"])
    assert live_simulations.groupby("league_code").size().to_dict() == expected_team_counts
    assert live_simulations["season_label"].eq("2026/27").all()
    assert live_simulations["n_sims"].eq(10000).all()
    prob_cols = [
        "title_prob", "top_k_prob", "top_k_alt_prob", "top_half_prob",
        "relegation_prob", "expected_rank",
    ]
    assert live_simulations[prob_cols].notna().all().all()
    max_teams = int(live_simulations.groupby("league_code").size().max())
    assert live_simulations["expected_rank"].between(1.0, float(max_teams)).all()
    assert live_simulations["points_sd"].gt(0).all()
    assert (live_simulations["base_gd"] == live_simulations["base_gf"] - live_simulations["base_ga"]).all()
    assert (live_simulations["played"] >= 1).all()
    assert (live_simulations["expected_points"] >= live_simulations["base_points"]).all()
    assert (
        live_simulations["expected_points"]
        <= live_simulations["base_points"] + 3 * live_simulations["n_remaining_fixtures"]
    ).all()
    assert (live_simulations["title_prob"] <= live_simulations["top_k_prob"] + 1e-9).all()
    assert (live_simulations["top_k_prob"] <= live_simulations["top_k_alt_prob"] + 1e-9).all()
    assert (live_simulations["top_k_alt_prob"] <= live_simulations["top_half_prob"] + 1e-9).all()
    assert (live_simulations["title_prob"] > 0).sum() >= 24
    assert (live_simulations[[
        "title_prob", "top_k_prob", "top_k_alt_prob", "top_half_prob", "relegation_prob"
    ]] >= 0).all().all()
    assert (live_simulations[[
        "title_prob", "top_k_prob", "top_k_alt_prob", "top_half_prob", "relegation_prob"
    ]] <= 1).all().all()

    for league, group in live_simulations.groupby("league_code"):
        n = expected_team_counts[league]
        top_k = int(group["top_k"].iloc[0])
        assert 1 <= top_k < n
        assert group["title_prob"].sum() == pytest.approx(1.0, abs=1e-12)
        assert group["top_k_prob"].sum() == pytest.approx(float(top_k), abs=1e-12)
        top_k_alt_sum = float(group["top_k_alt_prob"].sum())
        top_k_alt = int(round(top_k_alt_sum))
        assert top_k <= top_k_alt < n
        if league in LIVE_LEAGUES:
            assert top_k_alt == top_k + 1
        assert top_k_alt_sum == pytest.approx(float(top_k_alt), abs=1e-12)
        assert group["top_half_prob"].sum() == pytest.approx(n / 2.0, abs=1e-12)
        expected_releg = int(group["n_releg"].iloc[0])
        if league in LIVE_LEAGUES:
            assert expected_releg == (2 if league in {"AUT", "DNK", "ROU", "RUS", "SWZ"} else 3)
        else:
            assert 1 <= expected_releg <= 5
        assert group["relegation_prob"].sum() == pytest.approx(float(expected_releg), abs=1e-12)
        assert group["n_remaining_fixtures"].eq(expected_fixture_counts[league]).all()
        assert group["expected_rank"].mean() == pytest.approx((n + 1) / 2.0, abs=1e-9)

    by_league = {row["league_code"]: row for row in summary["leagues"]}
    assert LIVE_LEAGUES <= set(by_league)
    for league, group in live_simulations.groupby("league_code"):
        row = by_league[league]
        assert group["as_of_date"].nunique() == 1
        assert row["as_of_date"] == group["as_of_date"].iloc[0]
        assert row["seconds"] >= 0
        ordered = group.sort_values(["title_prob", "team"], ascending=[False, True])
        assert row["title_favourite"] == ordered["team"].iloc[0]
        assert row["title_favourite_prob"] == pytest.approx(float(ordered["title_prob"].iloc[0]))
        assert row["second_favourite"] == ordered["team"].iloc[1]
        assert row["second_favourite_prob"] == pytest.approx(float(ordered["title_prob"].iloc[1]))
        top4 = group.sort_values(["top_k_prob", "title_prob", "team"], ascending=[False, False, True])
        assert row["top4_favourite"] == top4["team"].iloc[0]
        assert row["n_remaining"] == expected_fixture_counts[league]
        assert row["teams"] == expected_team_counts[league]
        assert row["n_sims"] == 10000
    if summary["seed"] == 20261225:
        assert by_league["AUT"]["title_favourite"] == "SK Rapid"
        assert by_league["AUT"]["title_favourite_prob"] == pytest.approx(0.6422)
        assert by_league["DNK"]["title_favourite_prob"] == pytest.approx(0.9097)
        assert by_league["ROU"]["title_favourite_prob"] == pytest.approx(0.9455)
        assert by_league["SWZ"]["title_favourite_prob"] == pytest.approx(0.4963)
        assert by_league["SWZ"]["title_favourite"] == "Young Boys"
    else:
        for code in ("AUT", "DNK", "ROU", "SWZ"):
            assert by_league[code]["title_favourite"]
            assert 0.0 < by_league[code]["title_favourite_prob"] <= 1.0


def test_live_position_distributions_match_marginals(cfg, live_simulations):
    dist = _sim(cfg, "live_position_distributions.parquet")
    expected_rows = int((live_simulations.groupby("league_code").size() ** 2).sum())
    assert len(dist) == expected_rows
    assert dist.columns.tolist() == [
        "league_code", "season_label", "team", "final_position", "probability"
    ]
    assert dist["season_label"].eq("2026/27").all()
    assert not dist.duplicated(["league_code", "team", "final_position"]).any()
    assert float((dist.groupby(["league_code", "team"])["probability"].sum() - 1.0).abs().max()) < 1e-12
    assert float((dist.groupby(["league_code", "final_position"])["probability"].sum() - 1.0).abs().max()) < 1e-12
    assert dist["probability"].between(0, 1).all()
    assert len(dist) == expected_rows

    m = dist.merge(
        live_simulations.drop(columns="season_label"),
        on=["league_code", "team"],
        suffixes=("", "_sim"),
        validate="many_to_one",
    )
    assert len(m) == len(dist)
    teams_per_league = live_simulations.groupby("league_code").size()
    base = live_simulations.set_index(["league_code", "team"])
    n_map = m["league_code"].map(teams_per_league)
    assert (m["final_position"] <= n_map).all()
    assert (m["final_position"] >= 1).all()

    p1 = m.loc[m["final_position"] == 1].set_index(["league_code", "team"])["probability"]
    assert float((p1.reindex(base.index) - base["title_prob"]).abs().max()) < 1e-12
    p_top_k = m[m["final_position"] <= m["top_k"]].groupby(["league_code", "team"])["probability"].sum()
    assert float((p_top_k.reindex(base.index) - base["top_k_prob"]).abs().max()) < 1e-12
    k_alt_map = (
        live_simulations.groupby("league_code")["top_k_alt_prob"]
        .sum()
        .round()
        .astype(int)
    )
    p_top_alt = m[m["final_position"] <= m["league_code"].map(k_alt_map)].groupby(
        ["league_code", "team"]
    )["probability"].sum()
    alt_diff = (p_top_alt.reindex(base.index).fillna(0.0) - base["top_k_alt_prob"]).abs()
    assert float(alt_diff.max()) < 1e-12
    p_half = m[m["final_position"] <= n_map // 2].groupby(["league_code", "team"])["probability"].sum()
    assert float((p_half.reindex(base.index) - base["top_half_prob"]).abs().max()) < 1e-12
    releg_mask = m["final_position"] > (n_map - m["n_releg"])
    p_releg = m[releg_mask].groupby(["league_code", "team"])["probability"].sum()
    assert float((p_releg.reindex(base.index) - base["relegation_prob"]).abs().max()) < 1e-12
    er = (m["final_position"] * m["probability"]).groupby(
        [m["league_code"], m["team"]]
    ).sum()
    assert float((er.reindex(base.index) - base["expected_rank"]).abs().max()) < 1e-11


def test_live_at_stake_leverage_identities(cfg, live_at_stake, live_fixtures, live_simulations):
    n_fix = len(live_fixtures)
    assert live_at_stake.shape == (n_fix * 2 * 4, 17)
    assert live_at_stake.groupby("objective").size().to_dict() == {
        "title": n_fix * 2, "top_k": n_fix * 2, "top_k_alt": n_fix * 2, "relegation": n_fix * 2
    }
    core_st = live_at_stake["league_code"].isin(LIVE_LEAGUES)
    assert live_at_stake.loc[core_st, "n_sims"].eq(10000).all()
    assert live_at_stake["n_sims"].isin([4000, 10000]).all()
    assert live_at_stake["side"].value_counts().to_dict() == {"home": n_fix * 4, "away": n_fix * 4}
    assert not live_at_stake.duplicated(["league_code", "match_id", "side", "objective"]).any()
    assert live_at_stake["season_label"].eq("2026/27").all()
    assert len(live_at_stake) == n_fix * 2 * 4

    p_cols = ["p_objective_unconditional", "p_obj_if_win", "p_obj_if_draw", "p_obj_if_loss"]
    assert live_at_stake[p_cols].apply(lambda s: s.between(0, 1).all()).all()
    lev = (live_at_stake["p_obj_if_win"] - live_at_stake["p_obj_if_loss"]).abs()
    assert float((live_at_stake["leverage"] - lev).abs().max()) == 0.0
    ld = (
        live_at_stake["p_obj_if_draw"]
        - 0.5 * (live_at_stake["p_obj_if_win"] + live_at_stake["p_obj_if_loss"])
    ).abs()
    assert float((live_at_stake["leverage_draw_abs"] - ld).abs().max()) == 0.0
    assert 0.0 < float(live_at_stake["leverage"].max()) <= 1.0
    assert 0.0 < float(live_at_stake["leverage_draw_abs"].max()) <= 1.0
    assert (live_at_stake["p_obj_if_win"] >= live_at_stake["p_obj_if_loss"]).any()
    assert (live_at_stake["p_obj_if_win"] <= live_at_stake["p_obj_if_loss"]).any()

    home = live_at_stake[live_at_stake["side"] == "home"]
    away = live_at_stake[live_at_stake["side"] == "away"]
    assert (home["team"] == home["home_team"]).all() and (home["opponent"] == home["away_team"]).all()
    assert (away["team"] == away["away_team"]).all() and (away["opponent"] == away["home_team"]).all()
    assert set(zip(live_at_stake["home_team"], live_at_stake["away_team"])) == set(
        zip(live_fixtures["home_team"], live_fixtures["away_team"])
    )
    fix_counts = live_fixtures.groupby("league_code").size().to_dict()
    for league in sorted(live_simulations["league_code"].unique()):
        sub = live_at_stake[(live_at_stake["league_code"] == league) & (live_at_stake["objective"] == "title")]
        assert sub["match_id"].nunique() == fix_counts[league]
        assert sub["as_of_date"].nunique() == 1
        sim_date = live_simulations.loc[live_simulations["league_code"] == league, "as_of_date"].iloc[0]
        assert sub["as_of_date"].iloc[0] == sim_date

    base = live_simulations.set_index(["league_code", "team"])
    for objective, col in OBJECTIVE_TO_COLUMN.items():
        sub = live_at_stake[live_at_stake["objective"] == objective][
            ["league_code", "team", "p_objective_unconditional"]
        ].drop_duplicates()
        assert len(sub) == len(live_simulations)
        joined = sub.set_index(["league_code", "team"]).join(base[[col]], how="left")
        assert joined[col].notna().all()
        core_j = joined.loc[joined.index.get_level_values(0).isin(LIVE_LEAGUES)]
        uc_core = (core_j["p_objective_unconditional"] - core_j[col]).abs()
        assert float(uc_core.max()) == 0.0
        uc_all = (joined["p_objective_unconditional"] - joined[col]).abs()
        assert float(uc_all.max()) <= 0.020101


def test_historical_cases_simulations_and_backvalidation(cfg, json_loader):
    hsim = _sim(cfg, "historical_season_simulations.parquet")
    hdist = _sim(cfg, "historical_position_distributions.parquet")
    hstake = _sim(cfg, "historical_at_stake.parquet")
    summary = json_loader("simulation/historical_summary.json")

    assert len(summary["cases"]) == 6
    assert summary["n_sims"] == 10000 and summary["seed"] == 20261225
    types = pd.Series([c["case_type"] for c in summary["cases"]]).value_counts().to_dict()
    assert types == {"historical_at_stake": 4, "backtest_season": 2}
    case_keys = [(c["league_code"], c["season_label"], c["as_of_date"]) for c in summary["cases"]]
    assert len(set(case_keys)) == 6
    assert set(zip(hsim["league_code"], hsim["season_label"], hsim["as_of_date"])) == set(case_keys)
    assert len(hsim) == 118
    assert len(hsim.columns) == 23
    assert hsim["n_sims"].eq(10000).all()
    assert (hsim["base_gd"] == hsim["base_gf"] - hsim["base_ga"]).all()
    assert hsim["played"].gt(0).all()
    assert hsim["title_prob"].sum() > 0

    for case in summary["cases"]:
        key = (case["league_code"], case["season_label"], case["as_of_date"])
        group = hsim[
            (hsim["league_code"] == key[0])
            & (hsim["season_label"] == key[1])
            & (hsim["as_of_date"] == key[2])
        ]
        assert len(group) == case["teams"]
        assert group["as_of_matchday"].eq(case["as_of_matchday"]).all()
        assert group["title_prob"].sum() == pytest.approx(1.0, abs=1e-12)
        assert group["top_k_prob"].sum() == pytest.approx(float(case["top_k"]), abs=1e-12)
        assert group["relegation_prob"].sum() == pytest.approx(float(case["n_releg"]), abs=1e-12)
        assert group["top_half_prob"].sum() == pytest.approx(case["teams"] / 2.0, abs=1e-12)
        assert group["expected_rank"].mean() == pytest.approx((case["teams"] + 1) / 2.0, abs=1e-9)
        assert group["n_remaining_fixtures"].eq(case["remaining_matches"]).all()
        assert (group["title_prob"] <= group["top_k_prob"] + 1e-9).all()

    assert len(hdist) == 2324
    assert hdist.columns.tolist() == [
        "league_code", "season_label", "as_of_date", "team", "final_position", "probability"
    ]
    assert not hdist.duplicated(["league_code", "season_label", "as_of_date", "team", "final_position"]).any()
    assert float(
        (hdist.groupby(["league_code", "season_label", "as_of_date", "team"])["probability"].sum() - 1.0).abs().max()
    ) < 1e-12
    assert float(
        (hdist.groupby(["league_code", "season_label", "as_of_date", "final_position"])["probability"].sum() - 1.0).abs().max()
    ) < 1e-12
    for key, group in hsim.groupby(["league_code", "season_label", "as_of_date"]):
        sub = hdist[
            (hdist["league_code"] == key[0])
            & (hdist["season_label"] == key[1])
            & (hdist["as_of_date"] == key[2])
        ]
        base = group.set_index("team")
        p1 = sub[sub["final_position"] == 1].set_index("team")["probability"].reindex(base.index)
        assert float((p1.to_numpy() - base["title_prob"].to_numpy()).__abs__().max()) < 1e-12
        mm = sub.merge(
            group[["team", "top_k", "n_releg", "top_k_prob", "top_k_alt_prob", "top_half_prob"]],
            on="team",
        )
        p_top = mm[mm["final_position"] <= mm["top_k"]].groupby("team")["probability"].sum().reindex(base.index)
        assert float(np.abs(p_top.to_numpy() - base["top_k_prob"].to_numpy()).max()) < 1e-12
        p_alt = mm[mm["final_position"] <= mm["top_k"] + 1].groupby("team")["probability"].sum().reindex(base.index)
        assert float(np.abs(p_alt.to_numpy() - base["top_k_alt_prob"].to_numpy()).max()) < 1e-12
        n_teams = len(group)
        p_half = mm[mm["final_position"] <= n_teams // 2].groupby("team")["probability"].sum().reindex(base.index)
        assert float(np.abs(p_half.to_numpy() - base["top_half_prob"].to_numpy()).max()) < 1e-12
        p_releg = mm[mm["final_position"] > n_teams - mm["n_releg"]].groupby(
            "team"
        )["probability"].sum().reindex(base.index)
        assert float(np.abs(p_releg.to_numpy() - base["relegation_prob"].to_numpy()).max()) < 1e-12
        er = (sub["final_position"] * sub["probability"]).groupby(sub["team"]).sum().reindex(base.index)
        assert float(np.abs(er.to_numpy() - base["expected_rank"].to_numpy()).max()) < 1e-11

    # At-stake replay covers only the four historical in-season cases
    hist_cases = {
        (c["league_code"], c["season_label"], c["as_of_date"]): c
        for c in summary["cases"] if c["case_type"] == "historical_at_stake"
    }
    assert len(hist_cases) == 4
    assert set(zip(hstake["league_code"], hstake["season_label"], hstake["as_of_date"])) == set(hist_cases)
    assert len(hstake) == 2352
    assert hstake["n_sims"].eq(10000).all()
    expected_hstake_rows = sum(c["remaining_matches"] * 2 * 4 for c in hist_cases.values())
    assert len(hstake) == expected_hstake_rows
    for key, case in hist_cases.items():
        sub = hstake[
            (hstake["league_code"] == key[0])
            & (hstake["season_label"] == key[1])
            & (hstake["as_of_date"] == key[2])
        ]
        assert sub["objective"].nunique() == 4
        assert sub["match_id"].nunique() == case["remaining_matches"]
        assert len(sub) == case["remaining_matches"] * 2 * 4
        assert set(sub["side"]) == {"home", "away"}
    home = hstake[hstake["side"] == "home"]
    away = hstake[hstake["side"] == "away"]
    assert (home["team"] == home["home_team"]).all() and (home["opponent"] == home["away_team"]).all()
    assert (away["team"] == away["away_team"]).all() and (away["opponent"] == away["home_team"]).all()
    lev = (hstake["p_obj_if_win"] - hstake["p_obj_if_loss"]).abs()
    assert float((hstake["leverage"] - lev).abs().max()) == 0.0
    ld = (hstake["p_obj_if_draw"] - 0.5 * (hstake["p_obj_if_win"] + hstake["p_obj_if_loss"])).abs()
    assert float((hstake["leverage_draw_abs"] - ld).abs().max()) == 0.0
    assert float(hstake["leverage"].max()) == pytest.approx(0.5421)
    assert float(hstake["leverage_draw_abs"].max()) == pytest.approx(0.068)
    assert hstake[[
        "p_objective_unconditional", "p_obj_if_win", "p_obj_if_draw", "p_obj_if_loss"
    ]].apply(lambda s: s.between(0, 1).all()).all()
    for objective, col in OBJECTIVE_TO_COLUMN.items():
        sub = hstake[hstake["objective"] == objective][
            ["league_code", "season_label", "as_of_date", "team", "p_objective_unconditional"]
        ].drop_duplicates()
        assert len(sub) == 78
        joined = sub.merge(
            hsim[["league_code", "season_label", "as_of_date", "team", col]],
            on=["league_code", "season_label", "as_of_date", "team"],
            how="left",
            validate="many_to_one",
        )
        assert len(joined) == len(sub) and joined[col].notna().all()
        assert float((joined["p_objective_unconditional"] - joined[col]).abs().max()) == 0.0


def test_backvalidation_skill_reconciles(cfg, json_loader):
    bv = _sim(cfg, "backvalidation.parquet")
    by_obj = _sim(cfg, "backvalidation_by_objective.parquet")
    overall = _sim(cfg, "backvalidation_overall.parquet")
    summary = json_loader("simulation/historical_summary.json")

    assert bv.shape == (24, 13)
    assert bv.groupby("case_type")["case_key"].nunique().to_dict() == {
        "backtest_season": 2, "historical_at_stake": 4
    }
    assert bv.groupby("case_type").size().to_dict() == {"backtest_season": 8, "historical_at_stake": 16}
    assert set(bv["objective"]) == {"title", "top_k", "top_k_alt", "relegation"}
    assert bv["n_sims"].eq(10000).all()
    assert bv[["brier", "brier_uniform_base_rate"]].apply(lambda s: s.between(0, 1).all()).all()
    assert bv["brier_skill_vs_base"].abs().le(1.0).all()
    assert float(bv["brier_skill_vs_base"].min()) < 0.0
    assert float((bv["brier_skill_vs_base"] - (1.0 - bv["brier"] / bv["brier_uniform_base_rate"])).abs().max()) == 0.0

    grouped = bv.groupby("case_type").agg(
        n_cases=("case_key", "nunique"),
        n_objective_rows=("objective", "size"),
        mean_brier=("brier", "mean"),
        mean_brier_uniform_base_rate=("brier_uniform_base_rate", "mean"),
        mean_row_skill=("brier_skill_vs_base", "mean"),
    ).reset_index()
    merged = overall.merge(grouped, on="case_type", suffixes=("", "_recomputed"))
    assert len(merged) == len(overall) == 2
    for col in ("n_cases", "n_objective_rows"):
        assert (merged[col].to_numpy() == merged[f"{col}_recomputed"].to_numpy()).all()
    for col in ("mean_brier", "mean_brier_uniform_base_rate"):
        np.testing.assert_allclose(merged[col], merged[f"{col}_recomputed"], rtol=1e-10, atol=1e-12)
    # Overall skill is recomputed from the averaged Brier score and baseline,
    # which is not the same as averaging the per-case skill rows.
    skill_identity = 1.0 - overall["mean_brier"] / overall["mean_brier_uniform_base_rate"]
    np.testing.assert_allclose(overall["mean_brier_skill_vs_base"], skill_identity, rtol=1e-12, atol=1e-15)
    assert float((grouped["mean_row_skill"] - overall["mean_brier_skill_vs_base"]).abs().max()) > 0.02
    backtest = overall[overall["case_type"] == "backtest_season"].iloc[0]
    hist = overall[overall["case_type"] == "historical_at_stake"].iloc[0]
    assert float(backtest["mean_brier_skill_vs_base"]) == pytest.approx(0.7948740985645933, rel=1e-12)
    assert float(hist["mean_brier_skill_vs_base"]) == pytest.approx(0.8834575954492162, rel=1e-12)

    assert by_obj.shape == (8, 6)
    assert by_obj.groupby("case_type").size().to_dict() == {"backtest_season": 4, "historical_at_stake": 4}
    grouped_obj = bv.groupby(["case_type", "objective"]).agg(
        n_cases=("case_key", "nunique"),
        mean_brier=("brier", "mean"),
        mean_brier_uniform_base_rate=("brier_uniform_base_rate", "mean"),
    ).reset_index()
    check = by_obj.merge(grouped_obj, on=["case_type", "objective"], suffixes=("", "_recomputed"))
    assert len(check) == 8
    assert (check["n_cases"].to_numpy() == check["n_cases_recomputed"].to_numpy()).all()
    for col in ("mean_brier", "mean_brier_uniform_base_rate"):
        np.testing.assert_allclose(check[col], check[f"{col}_recomputed"], rtol=1e-10, atol=1e-12)
    np.testing.assert_allclose(
        by_obj["mean_brier_skill_vs_base"],
        1.0 - by_obj["mean_brier"] / by_obj["mean_brier_uniform_base_rate"],
        rtol=1e-12, atol=1e-15,
    )

    # Summary JSON embeds the same overall and by-objective rows
    summary_overall = pd.DataFrame(summary["backvalidation_overall"]).set_index("case_type")
    parquet_overall = overall.set_index("case_type")
    for case_type in parquet_overall.index:
        for col in (
            "n_cases", "n_objective_rows", "mean_brier",
            "mean_brier_uniform_base_rate", "mean_brier_skill_vs_base",
        ):
            assert float(summary_overall.loc[case_type, col]) == pytest.approx(
                float(parquet_overall.loc[case_type, col]), rel=1e-12
            )
    summary_by_obj = pd.DataFrame(summary["backvalidation_by_objective"]).set_index(["case_type", "objective"])
    parquet_by_obj = by_obj.set_index(["case_type", "objective"])
    assert len(summary_by_obj) == 8
    for key in parquet_by_obj.index:
        for col in ("n_cases", "mean_brier", "mean_brier_skill_vs_base"):
            assert float(summary_by_obj.loc[key, col]) == pytest.approx(
                float(parquet_by_obj.loc[key, col]), rel=1e-12
            )


def test_counterfactual_what_if_effects_and_aggregates(
    cfg, json_loader, live_simulations
):
    effects = _sim(cfg, "counterfactual_effects.parquet")
    aggregate = _sim(cfg, "counterfactual_aggregate.parquet")
    live_dc_params = _sim(cfg, "live_dc_params.parquet")
    summary = json_loader("simulation/counterfactual_summary.json")
    sim_summary = json_loader("simulation/simulation_summary.json")
    live_summary = json_loader("simulation/live_summary.json")

    assert effects.shape == (1116, 13)
    assert effects.columns.tolist() == [
        "league_code", "season_label", "as_of_date", "scenario", "focal_team", "team",
        "replaced_team", "objective", "prob_before", "prob_after", "delta", "n_sims", "note",
    ]
    assert set(effects["scenario"]) == {"xg_boost_0_2", "neutral_venue", "promotion_shock"}
    assert effects.groupby("scenario").size().to_dict() == {
        "xg_boost_0_2": 372, "neutral_venue": 372, "promotion_shock": 372
    }
    assert set(effects["objective"]) == {"title", "top_k", "relegation"}
    assert effects.groupby(["scenario", "objective"]).size().eq(124).all()
    assert effects.groupby("scenario")["league_code"].nunique().eq(8).all()
    assert effects["n_sims"].eq(10000).all()
    assert effects["season_label"].eq("2026/27").all()
    assert effects[["prob_before", "prob_after"]].apply(lambda s: s.between(0, 1).all()).all()
    assert effects["delta"].between(-1, 1).all()
    assert float((effects["delta"] - (effects["prob_after"] - effects["prob_before"])).abs().max()) == 0.0
    # Every (scenario, league, objective) covers exactly the league's club count.
    for (scenario, league, objective), group in effects.groupby(["scenario", "league_code", "objective"]):
        assert len(group) == TEAM_COUNTS[league], (scenario, league, objective)
        assert not group["team"].duplicated().any()
        assert group["as_of_date"].eq(
            live_simulations.loc[live_simulations["league_code"] == league, "as_of_date"].iloc[0]
        ).all()
        assert group["note"].str.len().gt(20).all()

    # Baseline probabilities reconcile with the live 2026/27 twin on every real club
    base = live_simulations.set_index(["league_code", "team"])
    for objective, col in (("title", "title_prob"), ("top_k", "top_k_prob"), ("relegation", "relegation_prob")):
        sub = effects[effects["objective"] == objective]
        assert int((sub["team"] == "Promoted XI").sum()) == 8
        for scenario in ("xg_boost_0_2", "neutral_venue"):
            sc = sub[sub["scenario"] == scenario]
            assert len(sc) == 124
            assert float((sc.set_index(["league_code", "team"])["prob_before"].reindex(base.index) - base[col]).abs().max()) == 0.0
        ps = sub[sub["scenario"] == "promotion_shock"]
        synthetic = ps["team"] == "Promoted XI"
        assert int(synthetic.sum()) == 8
        assert ps.loc[synthetic, "replaced_team"].notna().all()
        assert ps.loc[~synthetic, "replaced_team"].isna().all()
        for league in LIVE_LEAGUES:
            replaced = ps[(ps["league_code"] == league) & synthetic]["replaced_team"].iloc[0]
            assert replaced not in set(ps[(ps["league_code"] == league) & ~synthetic]["team"])
            live_lg = live_simulations[live_simulations["league_code"] == league].set_index("team")
            # every remaining real club keeps its exact baseline probability
            keep = ps[(ps["league_code"] == league) & ~synthetic].set_index("team")
            assert float((keep["prob_before"] - live_lg[col].drop(labels=[replaced])).abs().max()) == 0.0
            # The synthetic slot opens at the replaced club's baseline: zero for
            # title/top-k, and its relegation probability for the relegation objective.
            synth_row = ps[(ps["league_code"] == league) & synthetic].iloc[0]
            expected_before = float(live_lg.loc[replaced, col]) if objective == "relegation" else 0.0
            assert float(synth_row["prob_before"]) == pytest.approx(expected_before, abs=0.0)

    # xg boost: only the title favourite receives the +0.2 xG boost
    xg = effects[effects["scenario"] == "xg_boost_0_2"]
    assert xg["focal_team"].notna().all() and xg["replaced_team"].isna().all()
    for league in LIVE_LEAGUES:
        lg = xg[xg["league_code"] == league]
        row = next(x for x in live_summary["leagues"] if x["league_code"] == league)
        fav = row["title_favourite"]
        assert set(lg["focal_team"]) == {fav}
        focal_title = lg[(lg["objective"] == "title") & (lg["team"] == fav)].iloc[0]
        assert focal_title["prob_before"] == pytest.approx(row["title_favourite_prob"])
        assert focal_title["delta"] > 0
        cf_league = next(x for x in summary["leagues"] if x["league_code"] == league)
        assert float(focal_title["prob_before"]) == pytest.approx(cf_league["xg_boost"]["title_prob_before"])
        assert float(focal_title["prob_after"]) == pytest.approx(cf_league["xg_boost"]["title_prob_after"])
        assert float(focal_title["delta"]) == pytest.approx(cf_league["xg_boost"]["delta_title_prob"])
        assert cf_league["xg_boost"]["focal_team"] == fav
    # A boosted favourite never loses title probability; effects conserve total probability
    assert (xg[xg["objective"] == "title"].groupby("league_code")["delta"].max() > 0).all()
    assert float(xg.groupby(["scenario", "objective"])["delta"].sum().abs().max()) < 1e-12

    # Neutral venue removes home advantage: effects sum to ~0 across clubs
    nv = effects[effects["scenario"] == "neutral_venue"]
    assert nv["focal_team"].isna().all() and nv["replaced_team"].isna().all()
    assert float(nv.groupby(["league_code", "objective"])["delta"].sum().abs().max()) < 1e-12
    assert float(nv["delta"].abs().max()) > 0.05
    for league in LIVE_LEAGUES:
        lg = nv[(nv["league_code"] == league) & (nv["objective"] == "title")]
        cf_league = next(x for x in summary["leagues"] if x["league_code"] == league)
        assert float(lg["delta"].abs().mean()) == pytest.approx(
            cf_league["neutral_venue"]["mean_abs_delta_title_prob"], rel=1e-9
        )
        assert float(lg["delta"].min()) == pytest.approx(
            cf_league["neutral_venue"]["largest_title_prob_drop"], rel=1e-9
        )
        gamma = live_dc_params.loc[live_dc_params["league_code"] == league, "gamma"].iloc[0]
        assert float(cf_league["neutral_venue"]["gamma"]) == pytest.approx(float(gamma), rel=1e-12)

    # Promotion shock replaces the most relegation-threatened club with a synthetic promoted side
    ps = effects[effects["scenario"] == "promotion_shock"]
    assert ps["focal_team"].isna().all()
    synth = ps[ps["team"] == "Promoted XI"]
    assert len(synth) == 24
    assert synth["replaced_team"].notna().all()
    assert ps[ps["team"] != "Promoted XI"]["replaced_team"].isna().all()
    assert float(synth.loc[synth["objective"] != "relegation", "prob_before"].abs().max()) == 0.0
    for league in LIVE_LEAGUES:
        cf_league = next(x for x in summary["leagues"] if x["league_code"] == league)
        shock = cf_league["promotion_shock"]
        row = synth[(synth["league_code"] == league) & (synth["objective"] == "relegation")].iloc[0]
        replaced = row["replaced_team"]
        assert replaced == shock["replaced_club"]
        live_releg = live_simulations[live_simulations["league_code"] == league].sort_values(
            ["relegation_prob", "team"], ascending=[False, True]
        )
        assert replaced == live_releg["team"].iloc[0]
        assert float(shock["relegation_prob_before"]) == pytest.approx(
            float(live_releg["relegation_prob"].iloc[0])
        )
        assert float(row["prob_before"]) == pytest.approx(shock["relegation_prob_before"])
        assert float(row["delta"]) == pytest.approx(shock["delta_relegation_prob"])
        assert float(row["prob_after"]) == pytest.approx(shock["promoted_xi_relegation_prob_after"])
        assert float(shock["promoted_xi_attack"]) == pytest.approx(-0.2)
        assert float(shock["promoted_xi_defence_weakness"]) == pytest.approx(0.2)
        assert float(row["prob_after"]) == pytest.approx(
            float(shock["relegation_prob_before"]) + float(row["delta"])
        )
        lg_title = ps[(ps["league_code"] == league) & (ps["objective"] == "title")]
        spill = lg_title[(lg_title["team"] != "Promoted XI")]["delta"].abs().max()
        assert float(spill) == pytest.approx(shock["max_abs_spillover_title_prob"], rel=1e-9)
    assert float(ps.groupby(["scenario", "objective"])["delta"].sum().abs().max()) < 1e-12

    # Aggregate table is a direct group-by of the effects table
    grouped = effects.groupby(["scenario", "objective"]).agg(
        n_league_team_rows=("team", "size"),
        mean_abs_delta=("delta", lambda s: s.abs().mean()),
        max_abs_delta=("delta", lambda s: s.abs().max()),
        mean_delta=("delta", "mean"),
    ).reset_index()
    merged = aggregate.merge(grouped, on=["scenario", "objective"], suffixes=("", "_recomputed"))
    assert len(merged) == len(aggregate) == 9
    assert (merged["n_league_team_rows"].to_numpy() == merged["n_league_team_rows_recomputed"].to_numpy()).all()
    for col in ("mean_abs_delta", "max_abs_delta"):
        np.testing.assert_allclose(merged[col], merged[f"{col}_recomputed"], rtol=1e-10, atol=1e-15)
    np.testing.assert_allclose(merged["mean_delta"], merged["mean_delta_recomputed"], atol=1e-15)
    summary_agg = pd.DataFrame(summary["aggregate"]).set_index(["scenario", "objective"])
    parquet_agg = aggregate.set_index(["scenario", "objective"])
    assert len(summary_agg) == 9
    for key in parquet_agg.index:
        for col in ("n_league_team_rows", "mean_abs_delta", "max_abs_delta"):
            assert float(summary_agg.loc[key, col]) == pytest.approx(float(parquet_agg.loc[key, col]), rel=1e-12)
        assert float(summary_agg.loc[key, "mean_delta"]) == pytest.approx(
            float(parquet_agg.loc[key, "mean_delta"]), abs=1e-15
        )

    # Summary metadata and artifact fingerprints
    assert sim_summary["n_sims"] == 10000
    assert set(sim_summary["sha256"]) == {
        "live_season_simulations.parquet", "live_at_stake.parquet",
        "historical_season_simulations.parquet", "backvalidation.parquet",
        "counterfactual_effects.parquet",
    }
    for name, expected_hash in sim_summary["sha256"].items():
        assert hashlib.sha256(cfg.artifact("simulation", name).read_bytes()).hexdigest() == expected_hash, name
    assert summary["n_sims"] == 10000 and summary["seed"] == 20261225
    assert summary["sha256"]["counterfactual_effects.parquet"] == hashlib.sha256(
        cfg.artifact("simulation", "counterfactual_effects.parquet").read_bytes()
    ).hexdigest()
    assert set(summary["scenario_definitions"]) == {"xg_boost_0_2", "neutral_venue", "promotion_shock"}
    assert "Common random numbers" in summary["seed_policy"]
    assert {row["league_code"] for row in summary["leagues"]} == LIVE_LEAGUES
    assert len(summary["leagues"]) == 8
    for row in summary["leagues"]:
        league = row["league_code"]
        assert row["teams"] == TEAM_COUNTS[league]
        assert row["remaining_fixtures"] == FIXTURE_COUNTS[league]
        assert row["n_sims"] == 10000
        assert row["as_of_date"] == live_summary["leagues"][[r["league_code"] for r in live_summary["leagues"]].index(league)]["as_of_date"]
        assert row["seconds"] >= 0
