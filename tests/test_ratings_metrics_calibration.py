"""Dixon-Coles mathematics, scoring rules, calibration and arena artifacts."""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pandas as pd
import pytest

from pitchatlas.models.calibration import (
    DirichletCalibrator,
    TemperatureScaler,
    aps_sets,
    conformal_aps_threshold,
    conformal_lac_threshold,
    evaluate_sets,
    lac_sets,
    nll_from_logits,
    softmax,
    to_logits,
)
from pitchatlas.models.metrics import (
    accuracy,
    brier_score,
    evaluate_predictions,
    expected_calibration_error,
    log_loss,
    murphy_decomposition,
    poisson_deviance,
    rank_probability_score,
    reliability_curve,
)
from pitchatlas.ratings.dixon_coles import (
    DixonColesModel,
    predict_probs_batch,
    scoreline_matrix_from_lambdas,
)

# ---------------------------------------------------------------------------
# Dixon-Coles mathematics
# ---------------------------------------------------------------------------

def _independent_poisson(lh: float, la: float, max_goals: int = 10) -> np.ndarray:
    k = np.arange(max_goals + 1)
    ph = np.array([math.exp(-lh + i * math.log(lh) - math.lgamma(i + 1)) for i in k])
    pa = np.array([math.exp(-la + j * math.log(la) - math.lgamma(j + 1)) for j in k])
    return np.outer(ph, pa)


def test_scoreline_tau_terms_are_exact():
    lh, la, rho = 1.4, 1.1, -0.1
    raw = scoreline_matrix_from_lambdas(lh, la, rho, max_goals=10, normalize=False)
    indep = _independent_poisson(lh, la, max_goals=10)
    assert raw.shape == (11, 11)
    assert raw[0, 0] == pytest.approx(indep[0, 0] * (1.0 - lh * la * rho), rel=1e-12)
    assert raw[1, 0] == pytest.approx(indep[1, 0] * (1.0 + la * rho), rel=1e-12)
    assert raw[0, 1] == pytest.approx(indep[0, 1] * (1.0 + lh * rho), rel=1e-12)
    assert raw[1, 1] == pytest.approx(indep[1, 1] * (1.0 - rho), rel=1e-12)
    mask = np.ones_like(indep, dtype=bool)
    mask[0, 0] = mask[1, 0] = mask[0, 1] = mask[1, 1] = False
    np.testing.assert_allclose(raw[mask], indep[mask], rtol=1e-12, atol=0)

    norm = scoreline_matrix_from_lambdas(lh, la, rho, max_goals=10)
    assert norm.sum() == pytest.approx(1.0, abs=1e-12)
    np.testing.assert_allclose(norm, raw / raw.sum(), rtol=1e-12, atol=1e-15)
    assert norm.min() > 0.0

    # Negative rho lifts the two low-score diagonal cells relative to independence
    assert norm[0, 0] > indep[0, 0] / raw.sum()
    assert norm[1, 1] > indep[1, 1] / raw.sum()


def test_scoreline_rho_zero_is_independent_poisson():
    lh, la = 1.65, 0.95
    raw = scoreline_matrix_from_lambdas(lh, la, 0.0, max_goals=8, normalize=False)
    indep = _independent_poisson(lh, la, max_goals=8)
    np.testing.assert_allclose(raw, indep, rtol=1e-12, atol=0)


def test_scoreline_negative_cells_are_clipped():
    # At positive rho the (0,0) multiplier turns negative before clipping
    raw = scoreline_matrix_from_lambdas(2.0, 2.0, 0.5, max_goals=6, normalize=False)
    assert raw[0, 0] == 0.0
    assert raw.min() >= 0.0
    norm = scoreline_matrix_from_lambdas(2.0, 2.0, 0.5, max_goals=6)
    assert norm.min() >= 0.0
    assert norm.sum() == pytest.approx(1.0, abs=1e-12)


def test_dixon_coles_model_predictions_are_consistent():
    model = DixonColesModel(
        teams=["A", "B"],
        att=np.array([0.3, -0.1]),
        dfc=np.array([-0.2, 0.25]),
        gamma=0.25,
        rho=-0.08,
        xi=0.0045,
        n_matches=100,
    )
    lh, la = model.expected_goals("A", "B")
    assert lh == pytest.approx(math.exp(0.3 + 0.25 + 0.25), rel=1e-12)
    assert la == pytest.approx(math.exp(-0.1 - 0.2), rel=1e-12)
    # Unknown clubs receive zero attack/defence adjustments
    lh_u, la_u = model.expected_goals("Unknown", "Other")
    assert lh_u == pytest.approx(math.exp(0.25), rel=1e-12)
    assert la_u == pytest.approx(1.0, rel=1e-12)

    mat = model.scoreline_matrix("A", "B", max_goals=10)
    expected = scoreline_matrix_from_lambdas(lh, la, model.rho, max_goals=10)
    np.testing.assert_allclose(mat, expected, rtol=1e-12, atol=1e-15)
    probs = model.predict_1x2("A", "B")
    manual = np.array([np.tril(mat, -1).sum(), np.trace(mat), np.triu(mat, 1).sum()])
    np.testing.assert_allclose(probs, manual, rtol=1e-12, atol=1e-15)
    assert probs.sum() == pytest.approx(1.0, abs=1e-12)
    assert probs[0] > probs[2]  # stronger home side plus home advantage

    # Swap venues: home advantage removed and attack/defence roles swapped
    lh_b, la_b = model.expected_goals("B", "A")
    assert lh_b == pytest.approx(math.exp(-0.1 - 0.2 + 0.25), rel=1e-12)
    assert la_b == pytest.approx(math.exp(0.3 + 0.25), rel=1e-12)

    export = model.to_export_frame()
    assert list(export["team"]) == ["A", "B"]
    assert len(export) == 2


def test_predict_probs_batch_matches_single_predictions():
    model = DixonColesModel(
        teams=["A", "B", "C"],
        att=np.array([0.3, -0.1, 0.05]),
        dfc=np.array([-0.2, 0.25, 0.0]),
        gamma=0.25,
        rho=-0.08,
        xi=0.0045,
    )
    homes = np.array(["A", "B", "C", "A", "Unknown"])
    aways = np.array(["B", "C", "A", "Unknown", "B"])
    batch = predict_probs_batch(model, homes, aways, max_goals=8)
    probs = batch["probs"]
    assert probs.shape == (5, 3)
    assert batch["rho"] == pytest.approx(model.rho)
    assert batch["lambda_home"].shape == (5,)
    assert np.allclose(probs.sum(axis=1), 1.0, atol=1e-12)
    for i in range(len(homes)):
        np.testing.assert_allclose(
            probs[i], model.predict_1x2(str(homes[i]), str(aways[i]), max_goals=8), atol=1e-12
        )
        lh, la = model.expected_goals(str(homes[i]), str(aways[i]))
        assert batch["lambda_home"][i] == pytest.approx(lh, rel=1e-12)
        assert batch["lambda_away"][i] == pytest.approx(la, rel=1e-12)


def test_stored_dc_league_params_invariants(cfg):
    params = pd.read_parquet(cfg.artifact("gold", "dc_league_params.parquet"))
    assert params.shape == (952, 11)
    assert params["league_code"].nunique() == 38
    assert params["xi"].nunique() == 1
    assert float(params["xi"].iloc[0]) == pytest.approx(0.0045)
    assert params.groupby("league_code")["gamma"].nunique().max() == 1
    assert params.groupby("league_code")["rho"].nunique().max() == 1
    assert float(params.groupby("league_code")["attack"].mean().abs().max()) < 1e-15
    assert float(params.groupby("league_code")["defence_weakness"].mean().abs().max()) < 1e-15
    assert params["gamma"].min() == pytest.approx(0.10194976283366151, rel=1e-12)
    assert params["gamma"].max() == pytest.approx(0.5410982459514901, rel=1e-12)
    assert params["rho"].min() == pytest.approx(-0.2, rel=1e-12)
    assert params["rho"].max() == pytest.approx(0.03704229868280767, rel=1e-12)
    assert params["n_matches"].gt(0).all()
    assert params[["attack", "defence_weakness", "gamma", "rho"]].notna().all().all()
    assert params["train_start"].lt(params["train_end"]).all()


def test_stored_dc_scoreline_matrices_are_valid(cfg):
    with open(cfg.artifact("gold", "dc_matrices", "leagues.json"), "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    assert len(payload) == 38
    total = 0
    max_matrix_sum_err = 0.0
    max_prob_err = 0.0
    max_recompute_gap = 0.0
    min_entry = float("inf")
    for _league_code, entry in payload.items():
        assert entry["xi"] == pytest.approx(0.0045)
        teams = entry["teams"]
        assert len(teams) == 8
        assert len(set(teams)) == 8
        assert len(entry["matrices"]) == 8 * 7
        assert entry["max_abs_sum_error"] < 1e-12
        seen_pairs = set()
        for cell in entry["matrices"]:
            total += 1
            h, a = cell["home"], cell["away"]
            assert h in teams and a in teams and h != a
            seen_pairs.add((h, a))
            lh, la = float(cell["lambda_home"]), float(cell["lambda_away"])
            assert lh > 0 and la > 0
            ph, pd_, pa = float(cell["p_home"]), float(cell["p_draw"]), float(cell["p_away"])
            assert ph > 0 and pd_ > 0 and pa > 0
            assert ph + pd_ + pa == pytest.approx(1.0, abs=1e-12)
            max_prob_err = max(max_prob_err, abs(ph + pd_ + pa - 1.0))
            max_matrix_sum_err = max(max_matrix_sum_err, abs(float(cell["matrix_sum"]) - 1.0))
            min_entry = min(min_entry, float(cell["min_entry"]))
            # Lambdas are rounded to 4 decimals in the JSON, so exact stored
            # probabilities only reconcile within a few thousandths.
            mat = scoreline_matrix_from_lambdas(lh, la, entry["rho"], max_goals=10)
            rec = np.array([np.tril(mat, -1).sum(), np.trace(mat), np.triu(mat, 1).sum()])
            max_recompute_gap = max(max_recompute_gap, float(np.abs(rec - np.array([ph, pd_, pa])).max()))
        assert len(seen_pairs) == 56
    assert total == 2128
    assert max_prob_err < 1e-12
    assert max_matrix_sum_err < 1e-12
    assert min_entry >= 2.8274174535964377e-20
    assert max_recompute_gap < 0.006


def test_ratings_summary_dc_checks_match_artifacts(cfg):
    with open(cfg.artifact("gold", "ratings_summary.json"), "r", encoding="utf-8") as fh:
        summary = json.load(fh)
    params = pd.read_parquet(cfg.artifact("gold", "dc_league_params.parquet"))
    dc = summary["dc_checks"]
    assert dc["n_leagues"] == 38
    assert dc["rho_range"] == pytest.approx([float(params["rho"].min()), float(params["rho"].max())])
    assert dc["gamma_range"] == pytest.approx([float(params["gamma"].min()), float(params["gamma"].max())])
    assert dc["max_abs_matrix_sum_error"] < 1e-12
    assert dc["min_matrix_entry"] > 0
    assert summary["n_clubs"] == 1290
    assert summary["n_matches_enriched"] == 296196
    assert summary["n_leagues_hfa"] == 38 and summary["n_leagues_dc"] == 38
    assert summary["top25_global"][0]["team_name"] == "Bayern Munich"
    assert summary["top25_global"][0]["world_rank"] == 1
    assert summary["top25_global"][0]["elo"] == pytest.approx(2004.6140644392294, rel=1e-12)
    assert len(summary["top25_global"]) == 25
    elo = summary["elo_conservation"]
    assert elo["max_elo"] == pytest.approx(2004.6140644392294, rel=1e-12)
    assert elo["min_elo"] == pytest.approx(946.3715861659851, rel=1e-12)
    assert elo["mean_elo_latest"] == pytest.approx(1459.2942860872824, rel=1e-12)
    assert elo["median_elo_latest"] == pytest.approx(1446.2599280810468, rel=1e-12)
    eval_mean = summary["league_season_eval_mean"]
    assert eval_mean["elo_rps"] == pytest.approx(0.21191)
    assert eval_mean["dc_rps"] == pytest.approx(0.225)


# ---------------------------------------------------------------------------
# Scoring rules
# ---------------------------------------------------------------------------

def test_uniform_forecast_baselines():
    P = np.full((3, 3), 1.0 / 3.0)
    y = np.array([0, 1, 2])
    per_match = rank_probability_score(P, y)
    np.testing.assert_allclose(per_match, [5.0 / 18.0, 1.0 / 9.0, 5.0 / 18.0], rtol=1e-12)
    assert per_match.mean() == pytest.approx(2.0 / 9.0, rel=1e-12)
    np.testing.assert_allclose(log_loss(P, y), math.log(3.0), rtol=1e-12)
    np.testing.assert_allclose(brier_score(P, y), 2.0 / 3.0, rtol=1e-12)
    assert accuracy(P, y) == pytest.approx(1.0 / 3.0)
    assert expected_calibration_error(P, y) == pytest.approx(0.0, abs=1e-12)
    md = murphy_decomposition(P, y)
    assert md["reliability"] == pytest.approx(0.0, abs=1e-12)
    assert md["resolution"] == pytest.approx(0.0, abs=1e-12)
    assert md["uncertainty"] == pytest.approx(2.0 / 9.0, rel=1e-12)
    assert md["brier_decomp_sum"] == pytest.approx(2.0 / 9.0, rel=1e-12)


def test_hand_computed_scoring_example():
    P = np.array([[0.6, 0.25, 0.15], [0.2, 0.5, 0.3]])
    y = np.array([0, 1])
    rps = rank_probability_score(P, y)
    np.testing.assert_allclose(rps, [0.09125, 0.065], rtol=1e-12)
    assert rps.mean() == pytest.approx(0.078125, rel=1e-12)
    ll = log_loss(P, y)
    np.testing.assert_allclose(ll, [-math.log(0.6), -math.log(0.5)], rtol=1e-12)
    assert ll.mean() == pytest.approx(-(math.log(0.6) + math.log(0.5)) / 2.0, rel=1e-12)
    brier = brier_score(P, y)
    np.testing.assert_allclose(brier, [0.245, 0.38], rtol=1e-12)
    assert brier.mean() == pytest.approx(0.3125, rel=1e-12)
    assert accuracy(P, y) == 1.0


def test_perfect_predictions_score_zero():
    y = np.array([0, 1, 2, 0, 2])
    P = np.eye(3)[y]
    np.testing.assert_allclose(rank_probability_score(P, y), 0.0, atol=1e-15)
    # The scoring helpers clip probabilities at a tiny epsilon before logs
    np.testing.assert_allclose(log_loss(P, y), 0.0, atol=1e-11)
    np.testing.assert_allclose(brier_score(P, y), 0.0, atol=1e-15)
    assert accuracy(P, y) == 1.0
    assert expected_calibration_error(P, y) == pytest.approx(0.0, abs=1e-9)
    md = murphy_decomposition(P, y)
    base = np.eye(3)[y].mean(axis=0)
    uncertainty = float(np.mean(base * (1.0 - base)))
    assert md["uncertainty"] == pytest.approx(uncertainty, rel=1e-12)
    assert md["reliability"] == pytest.approx(0.0, abs=1e-9)
    assert md["resolution"] == pytest.approx(uncertainty, rel=1e-9)
    assert md["brier_decomp_sum"] == pytest.approx(0.0, abs=1e-9)


def test_evaluate_predictions_and_reliability_curve_consistency():
    rng = np.random.default_rng(11)
    logits = rng.normal(0.6, 0.9, size=(500, 3))
    P = softmax(logits)
    y = np.array([rng.choice(3, p=row) for row in P])
    out = evaluate_predictions(P, y)
    assert out["n"] == 500
    assert out["rps"] == pytest.approx(rank_probability_score(P, y).mean(), rel=1e-12)
    assert out["logloss"] == pytest.approx(log_loss(P, y).mean(), rel=1e-12)
    assert out["brier"] == pytest.approx(brier_score(P, y).mean(), rel=1e-12)
    assert out["accuracy"] == pytest.approx(accuracy(P, y), rel=1e-12)
    assert out["ece"] >= 0 and out["ece_equal_width"] >= 0
    assert out["ece"] == pytest.approx(expected_calibration_error(P, y, adaptive=True), rel=1e-12)

    curve = reliability_curve(P, y)
    assert list(curve.columns) == ["bin", "n", "mean_confidence", "accuracy", "gap"]
    assert int(curve["n"].sum()) == 500
    assert np.allclose(curve["gap"], curve["mean_confidence"] - curve["accuracy"])
    weighted_abs_gap = float((curve["n"] / curve["n"].sum() * curve["gap"].abs()).sum())
    assert out["ece"] == pytest.approx(weighted_abs_gap, abs=1e-12)

    md = murphy_decomposition(P, y)
    assert md["reliability"] >= 0 and md["resolution"] >= 0 and md["uncertainty"] >= 0
    onehot = np.eye(3)[y]
    base = onehot.mean(axis=0)
    assert md["uncertainty"] == pytest.approx(float(np.mean(base * (1.0 - base))), rel=1e-12)
    # The decomposition averages over the three classes, so it tracks Brier / 3
    assert md["brier_decomp_sum"] == pytest.approx(out["brier"] / 3.0, abs=0.02)


def test_poisson_deviance_formula():
    y = np.array([0.0, 1.0, 2.0, 3.0])
    lam = np.array([1.0, 2.0, 2.0, 1.5])
    dev = poisson_deviance(y, lam)
    expected = 2.0 * (
        np.where(y > 0, y * np.log(np.where(y > 0, y, 1.0) / lam), 0.0) - (y - lam)
    )
    np.testing.assert_allclose(dev, expected, rtol=1e-12)
    assert poisson_deviance(np.array([0.0]), np.array([1.0]))[0] == pytest.approx(2.0)
    assert poisson_deviance(np.array([2.0]), np.array([2.0]))[0] == pytest.approx(0.0, abs=1e-12)
    assert dev.min() >= 0.0


# ---------------------------------------------------------------------------
# Calibration primitives
# ---------------------------------------------------------------------------

def test_logit_softmax_roundtrip_and_nll():
    P = np.array([[0.6, 0.25, 0.15], [0.2, 0.5, 0.3], [1 / 3, 1 / 3, 1 / 3]])
    Z = to_logits(P)
    np.testing.assert_allclose(Z.sum(axis=1), 0.0, atol=1e-12)
    np.testing.assert_allclose(softmax(Z), P, rtol=1e-12, atol=1e-15)
    y = np.array([0, 1, 2])
    nll = nll_from_logits(Z, y)
    assert nll == pytest.approx(-np.log(np.array([0.6, 0.5, 1 / 3])).mean(), rel=1e-12)


def test_temperature_scaler_recovers_overconfidence_and_identity():
    rng = np.random.default_rng(42)
    n = 8000
    z = rng.normal(0.0, 1.2, size=(n, 3))
    z -= z.mean(axis=1, keepdims=True)
    p_true = softmax(z / 2.0)
    y = np.array([rng.choice(3, p=p) for p in p_true])
    p_over = softmax(z)

    identity = TemperatureScaler().transform(p_over)
    np.testing.assert_allclose(identity, p_over, rtol=1e-12, atol=1e-15)

    fitted = TemperatureScaler().fit(p_over, y)
    assert fitted.T == pytest.approx(2.0, abs=0.15)
    p_after = fitted.transform(p_over)
    assert np.allclose(p_after.sum(axis=1), 1.0, atol=1e-12)
    assert (p_after > 0).all()
    before = float(-np.log(p_over[np.arange(n), y]).mean())
    after = float(-np.log(p_after[np.arange(n), y]).mean())
    assert after < before
    # Temperature > 1 softens the overconfident distribution
    assert p_after.max(axis=1).mean() < p_over.max(axis=1).mean()


def test_dirichlet_calibrator_improves_nll_and_requires_fit():
    rng = np.random.default_rng(7)
    n = 4000
    z = rng.normal(0.0, 1.0, size=(n, 3))
    z -= z.mean(axis=1, keepdims=True)
    p_true = softmax(z * 1.8)
    y = np.array([rng.choice(3, p=p) for p in p_true])
    p_over = softmax(z)

    with pytest.raises(RuntimeError, match="not fitted"):
        DirichletCalibrator().transform(p_over[:2])

    calibrator = DirichletCalibrator(reg=0.01).fit(p_over[:2000], y[:2000])
    assert calibrator.W.shape == (3, 3)
    assert calibrator.b.shape == (3,)
    p_test = calibrator.transform(p_over[2000:])
    assert np.allclose(p_test.sum(axis=1), 1.0, atol=1e-10)
    assert (p_test > 0).all()
    before = float(-np.log(p_over[2000:][np.arange(2000), y[2000:]]).mean())
    after = float(-np.log(p_test[np.arange(2000), y[2000:]]).mean())
    assert after < before


def test_conformal_lac_and_aps_sets_and_quantiles():
    P = np.array([[0.6, 0.3, 0.1], [0.2, 0.5, 0.3], [0.1, 0.2, 0.7]])
    lac = lac_sets(P, 0.5)
    assert lac.dtype == bool and lac.shape == (3, 3)
    expected_lac = (1.0 - P) <= 0.5 + 1e-12
    np.testing.assert_array_equal(lac, expected_lac)
    # Row 0: classes with p >= .5 only the first
    np.testing.assert_array_equal(lac[0], [True, False, False])
    np.testing.assert_array_equal(lac[1], [False, True, False])

    aps = aps_sets(P, 0.8)
    # Row 0 scores: top .6 -> .3, second -> .7, third -> .95 => .8 includes top two
    np.testing.assert_array_equal(aps[0], [True, True, False])
    np.testing.assert_array_equal(aps[1], [False, True, True])
    np.testing.assert_array_equal(aps[2], [False, True, True])
    assert (aps.sum(axis=1) >= 1).all()

    rng = np.random.default_rng(21)
    p_cal = rng.dirichlet([1.2, 1.2, 1.2], size=500)
    y_cal = np.array([rng.choice(3, p=row) for row in p_cal])
    for alpha in (0.1, 0.05):
        target = 1.0 - alpha
        q_lac = conformal_lac_threshold(p_cal, y_cal, alpha)
        q_aps = conformal_aps_threshold(p_cal, y_cal, alpha)
        assert q_lac > 0 and q_aps > 0
        lac_cov = evaluate_sets(lac_sets(p_cal, q_lac), y_cal)
        aps_cov = evaluate_sets(aps_sets(p_cal, q_aps), y_cal)
        assert lac_cov["n"] == 500 and aps_cov["n"] == 500
        assert lac_cov["coverage"] >= target
        assert aps_cov["coverage"] >= target
        assert 1.0 <= lac_cov["avg_set_size"] <= 3.0
        assert 1.0 <= aps_cov["avg_set_size"] <= 3.0
        assert 0.0 <= aps_cov["singleton_share"] <= 1.0


# ---------------------------------------------------------------------------
# Stored arena, calibration and explainability artifacts
# ---------------------------------------------------------------------------

def test_leaderboard_reconciles_from_prediction_policy(cfg, arena_predictions, leaderboard):
    assert len(leaderboard) == 6
    assert leaderboard["rank"].tolist() == [1, 2, 3, 4, 5, 6]
    assert set(leaderboard["model"]) == {
        "ratings_logit", "meta_stack", "neural", "gbdt", "dixon_coles", "climatology"
    }
    assert leaderboard["rps"].is_monotonic_increasing
    assert (leaderboard["rps"].to_numpy()[1:] >= leaderboard["rps"].to_numpy()[:-1]).all()
    lb = leaderboard.set_index("model")
    for model, group in arena_predictions.groupby("model"):
        y = group["y"].to_numpy(dtype=int)
        for suffix, prefix_cols in (
            ("", ["p_home_cal", "p_draw_cal", "p_away_cal"]),
            ("raw_", ["p_home_raw", "p_draw_raw", "p_away_raw"]),
            ("dir_", ["p_home_dir", "p_draw_dir", "p_away_dir"]),
        ):
            P = group[prefix_cols].to_numpy(dtype=float)
            assert np.allclose(P.sum(axis=1), 1.0, atol=1e-12)
            assert (P > 0).all()
            assert lb.loc[model, f"{suffix}rps"] == pytest.approx(float(rank_probability_score(P, y).mean()), rel=1e-10)
            assert lb.loc[model, f"{suffix}logloss"] == pytest.approx(float(log_loss(P, y).mean()), rel=1e-10)
            assert lb.loc[model, f"{suffix}brier"] == pytest.approx(float(brier_score(P, y).mean()), rel=1e-10)
            assert lb.loc[model, f"{suffix}accuracy"] == pytest.approx(float(accuracy(P, y)), rel=1e-10)
    assert float(lb.loc["ratings_logit", "rps"]) == pytest.approx(0.20867772866673376, rel=1e-12)
    assert float(lb.loc["meta_stack", "logloss"]) == pytest.approx(1.0178678326604644, rel=1e-12)
    assert float(lb.loc["climatology", "ece"]) == pytest.approx(0.01466635092134066, rel=1e-12)
    assert int(lb["n"].iloc[0]) == 62130


def test_calibration_variants_reconcile_with_leaderboard_and_report(cfg, json_loader, leaderboard):
    cv = pd.read_parquet(cfg.artifact("models", "calibration_variants.parquet"))
    assert cv.shape == (18, 12)
    assert set(cv["variant"]) == {"raw", "temperature", "dirichlet"}
    assert cv.groupby("variant").size().to_dict() == {"dirichlet": 6, "raw": 6, "temperature": 6}
    lb = leaderboard.set_index("model")
    for variant, suffix in (("raw", "raw_"), ("temperature", ""), ("dirichlet", "dir_")):
        sub = cv[cv["variant"] == variant].set_index("model")
        for col in ("rps", "logloss", "brier", "ece", "accuracy"):
            diff = (sub[col] - lb.loc[sub.index, f"{suffix}{col}"]).abs().max()
            assert float(diff) < 1e-12, (variant, col, diff)
    report = json_loader("models/calibration_report.json")
    assert report["dirichlet_reg"] == 0.01
    comparison = pd.DataFrame(report["comparison"]).set_index(["model", "variant"]).sort_index()
    assert len(comparison) == 18
    numeric = ["n", "rps", "logloss", "brier", "ece", "ece_equal_width", "accuracy", "reliability", "resolution", "uncertainty"]
    np.testing.assert_allclose(
        comparison[numeric].to_numpy(dtype=float),
        cv.set_index(["model", "variant"]).sort_index()[numeric].to_numpy(dtype=float),
        rtol=0, atol=1e-12,
    )


def test_calibration_params_cover_every_model_and_oos_season(cfg, json_loader):
    params = json_loader("models/calibration_params.json")
    models = {"climatology", "dixon_coles", "ratings_logit", "gbdt", "neural", "meta_stack"}
    assert set(params) == models
    for _model, by_year in params.items():
        assert set(by_year) == {"2021", "2022", "2023", "2024", "2025"}
        for year, entry in by_year.items():
            T = float(entry["temperature"])
            assert math.isfinite(T) and T > 0
            W = np.asarray(entry["dirichlet_W"], dtype=float)
            b = np.asarray(entry["dirichlet_b"], dtype=float)
            assert W.shape == (3, 3) and b.shape == (3,)
            assert np.isfinite(W).all() and np.isfinite(b).all()
            assert float(entry["n_calibration_rows"]) > 0
            assert isinstance(year, str)


def test_dm_tests_are_complete_consistent_and_fdr_filtered(leaderboard, cfg):
    dm = pd.read_parquet(cfg.artifact("models", "dm_tests.parquet"))
    assert dm.shape == (30, 17)
    assert dm.groupby("variant").size().to_dict() == {"calibrated": 15, "raw": 15}
    assert dm["n_matches"].eq(62130).all()
    assert (dm["mean_diff_a_minus_b"] - (dm["mean_rps_a"] - dm["mean_rps_b"])).abs().max() < 1e-12
    assert dm["a_better_on_mean"].astype(bool).eq(dm["mean_diff_a_minus_b"] < 0).all()
    assert np.sign(dm["dm_stat"]).eq(np.sign(dm["mean_diff_a_minus_b"])).all()
    assert dm["p_value_dm"].between(0, 1).all()
    assert dm["q_value_dm_fdr"].ge(dm["p_value_dm"] - 1e-12).all()
    assert dm["q_value_boot_fdr"].ge(dm["p_value_boot"] - 1e-12).all()
    assert dm["boot_ci_low"].le(dm["boot_ci_high"]).all()
    assert dm["boot_ci_low"].le(dm["mean_diff_a_minus_b"]).all()
    assert dm["boot_ci_high"].ge(dm["mean_diff_a_minus_b"]).all()
    assert dm["significant_dm_fdr_05"].astype(bool).eq(dm["q_value_dm_fdr"] <= 0.05).all()
    assert dm["significant_boot_fdr_05"].astype(bool).eq(dm["q_value_boot_fdr"] <= 0.05).all()
    for _variant, group in dm.groupby("variant"):
        pairs = {tuple(sorted((a, b))) for a, b in zip(group["model_a"], group["model_b"])}
        assert len(pairs) == 15
        assert len(set(leaderboard["model"])) == 6
        assert int(group["significant_dm_fdr_05"].sum()) >= 10
    assert int(dm[dm["variant"] == "raw"]["significant_dm_fdr_05"].sum()) == 12
    assert int(dm[dm["variant"] == "calibrated"]["significant_dm_fdr_05"].sum()) == 13
    # The calibrated leaderboard's top model is not beaten on RPS by any rival
    cal = dm[dm["variant"] == "calibrated"]
    top_edges = cal[(cal["model_a"] == "ratings_logit") | (cal["model_b"] == "ratings_logit")]
    top_rps = top_edges["mean_rps_a"].where(top_edges["model_a"] == "ratings_logit", top_edges["mean_rps_b"])
    other_rps = top_edges["mean_rps_b"].where(top_edges["model_a"] == "ratings_logit", top_edges["mean_rps_a"])
    target_rps = float(leaderboard.loc[leaderboard["model"] == "ratings_logit", "rps"].iloc[0])
    np.testing.assert_allclose(top_rps, target_rps, rtol=1e-12, atol=1e-15)
    assert (target_rps <= other_rps + 1e-15).all()


def test_goal_metrics_artifact(cfg):
    gm = pd.read_parquet(cfg.artifact("models", "goal_metrics.parquet"))
    assert gm.shape == (3, 10)
    assert set(gm["model"]) == {"dixon_coles", "neural", "golo"}
    assert gm["n"].eq(62130).all()
    assert ((gm["mae_goals"] - (gm["mae_home_goals"] + gm["mae_away_goals"]) / 2.0).abs() < 1e-12).all()
    assert (gm["poisson_deviance"] > 0).all()
    assert (gm[["mean_lambda_home", "mean_lambda_away"]] > 0).all().all()
    assert gm["mean_actual_home"].nunique() == 1
    assert float(gm["mean_actual_home"].iloc[0]) == pytest.approx(1.4915177852889103, rel=1e-12)
    assert gm["mean_actual_away"].nunique() == 1
    with open(cfg.artifact("models", "arena_summary.json"), "r", encoding="utf-8") as fh:
        arena = json.load(fh)
    assert arena["winner_by_rps"] == "ratings_logit"
    assert arena["n_oos_matches"] == 62130
    assert arena["n_features"] == 59
    assert len(arena["models"]) == 6
    summary_goal = pd.DataFrame(arena["goal_metrics"]).set_index("model")
    parquet_goal = gm.set_index("model")
    for model in parquet_goal.index:
        for col in ("poisson_deviance", "mae_goals", "mean_lambda_home"):
            assert float(summary_goal.loc[model, col]) == pytest.approx(
                float(parquet_goal.loc[model, col]), rel=1e-12
            )


def test_arena_league_season_and_reliability_tables_reconcile(cfg, leaderboard):
    lb = leaderboard.set_index("model")
    alm = pd.read_parquet(cfg.artifact("models", "arena_league_metrics.parquet"))
    assert alm.shape == (228, 16)
    assert alm["league_code"].nunique() == 38
    assert set(alm["model"]) == set(lb.index)
    assert alm.groupby("model")["n"].sum().eq(62130).all()
    for metric in ("rps", "logloss", "brier", "accuracy"):
        weighted = alm.groupby("model").apply(lambda g, m=metric: np.average(g[m], weights=g["n"]), include_groups=False)
        np.testing.assert_allclose(weighted.loc[lb.index], lb[metric], rtol=1e-10, atol=1e-12)

    asm = pd.read_parquet(cfg.artifact("models", "arena_season_metrics.parquet"))
    assert asm.shape == (60, 12)
    assert asm["season_label"].nunique() == 10
    assert asm.groupby("model")["n"].sum().eq(62130).all()
    for metric in ("rps", "logloss"):
        weighted = asm.groupby("model").apply(lambda g, m=metric: np.average(g[m], weights=g["n"]), include_groups=False)
        np.testing.assert_allclose(weighted.loc[lb.index], lb[metric], rtol=1e-10, atol=1e-12)

    rel = pd.read_parquet(cfg.artifact("models", "arena_reliability.parquet"))
    assert rel.shape == (72, 6)
    assert rel["bin"].nunique() == 12
    assert rel.groupby("model")["n"].sum().eq(62130).all()
    assert (rel["gap"] - (rel["mean_confidence"] - rel["accuracy"])).abs().max() < 1e-12
    assert rel["mean_confidence"].between(0, 1).all() and rel["accuracy"].between(0, 1).all()


def test_conformal_report_and_sets_artifact(cfg, json_loader):
    cs = pd.read_parquet(cfg.artifact("models", "conformal_sets.parquet"))
    assert cs.shape == (24, 10)
    assert set(cs["model"]) == {"climatology", "dixon_coles", "ratings_logit", "gbdt", "neural", "meta_stack"}
    assert set(cs["method"]) == {"LAC", "APS"}
    assert sorted(cs["target_coverage"].unique().tolist()) == [0.9, 0.95]
    assert cs["n_cal"].eq(31061).all() and cs["n_test"].eq(31069).all()
    assert (cs["alpha"] - (1.0 - cs["target_coverage"])).abs().max() < 1e-15
    assert (cs["q"] > 0).all()
    coverage_gap = (cs["empirical_coverage"] - cs["target_coverage"]).abs()
    assert float(coverage_gap.max()) < 0.006
    assert cs["avg_set_size"].between(1.0, 3.0).all()
    assert cs["singleton_share"].between(0.0, 1.0).all()
    for (_, _), group in cs.groupby(["model", "method"]):
        by_target = group.set_index("target_coverage")["avg_set_size"]
        assert by_target.loc[0.95] >= by_target.loc[0.9]
    report = json_loader("models/conformal_report.json")
    assert report["n_cal"] == 31061 and report["n_test"] == 31069
    assert report["target_coverages"] == [0.9, 0.95]
    assert len(report["results"]) == 24
    results = pd.DataFrame(report["results"])
    numeric = ["target_coverage", "alpha", "q", "empirical_coverage", "avg_set_size", "singleton_share", "n_cal", "n_test"]
    assert list(results.columns) == list(cs.columns)
    np.testing.assert_allclose(
        results.sort_values(["model", "method", "target_coverage"])[numeric].to_numpy(dtype=float),
        cs.sort_values(["model", "method", "target_coverage"])[numeric].to_numpy(dtype=float),
        rtol=0, atol=1e-12,
    )


def test_shap_and_global_feature_importance_artifacts(cfg, json_loader):
    shap = pd.read_parquet(cfg.artifact("models", "shap_global.parquet"))
    assert shap.shape == (59, 8)
    assert shap["feature"].is_unique
    mean_abs = shap[["mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away"]].mean(axis=1)
    assert (shap["mean_abs_shap"] - mean_abs).abs().max() < 1e-15
    assert shap["mean_abs_shap"].gt(0).all()
    assert shap["feature"].iloc[0] == "elo_diff_prior"

    fi = pd.read_parquet(cfg.artifact("models", "feature_importance.parquet"))
    assert fi.shape == (59, 4)
    assert float(fi["gain_share"].sum()) == pytest.approx(1.0, abs=1e-12)
    assert fi["gain"].gt(0).all() and fi["split"].gt(0).all()
    top_fi = fi.sort_values("gain_share", ascending=False)
    assert top_fi["feature"].iloc[0] == "elo_diff_prior"
    assert float(top_fi["gain_share"].iloc[0]) == pytest.approx(0.269278, abs=1e-5)

    perm = pd.read_parquet(cfg.artifact("models", "permutation_importance.parquet"))
    assert perm.shape == (59, 2)
    assert perm["feature"].is_unique and np.isfinite(perm["perm_logloss_increase"]).all()
    top_perm = perm.sort_values("perm_logloss_increase", ascending=False)
    assert top_perm["feature"].iloc[0] == "elo_diff_prior"
    assert float(top_perm["perm_logloss_increase"].iloc[0]) == pytest.approx(0.014886, abs=1e-5)

    sample = pd.read_parquet(cfg.artifact("models", "shap_sample.parquet"))
    assert sample.shape == (23600, 6)
    assert sample["sample_pos"].nunique() == 400
    assert sample.groupby("sample_pos").size().eq(59).all()
    assert np.isfinite(sample[["value", "shap_home", "shap_draw", "shap_away"]].to_numpy()).all()

    report = json_loader("models/shap_report.json")
    assert report["status"] == "ok" and report["error"] is None
    assert report["n_explain_rows"] == 1500
    assert report["explain_season"] == "season_start_year == 2024 (out-of-training)"
    assert report["n_train_rows"] == 267902
    assert report["mean_abs_shap_all_features"] == pytest.approx(float(shap["mean_abs_shap"].mean()), rel=1e-12)
    top15 = shap.sort_values("mean_abs_shap", ascending=False)["feature"].head(15).tolist()
    assert [row["feature"] for row in report["top15_features"]] == top15
    assert [row["feature"] for row in report["feature_importance_top10"]] == top_fi["feature"].head(10).tolist()
    booster_hash = hashlib.sha256(cfg.artifact("models", "gbdt_final.txt").read_bytes()).hexdigest()
    assert report["gbdt_final_booster_sha256"] == booster_hash
