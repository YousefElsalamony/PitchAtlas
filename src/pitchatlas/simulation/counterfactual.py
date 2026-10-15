"""What-if counterfactuals on the live 2026/27 Monte Carlo season twins.

Three scenarios are evaluated for each of the eight live partial leagues with common
baseline states and the same 10,000-simulation engine as the At-Stake showcase:

1. ``xg_boost_0_2``    - the title favourite scores +0.2 expected goals in every one of
                         its remaining fixtures (its own lambda only).
2. ``neutral_venue``   - home-field advantage is removed from every remaining fixture by
                         dividing the home lambda by ``exp(gamma)`` of the league's
                         time-decayed Dixon-Coles fit (away lambda unchanged).
3. ``promotion_shock`` - the club with the highest baseline relegation probability is
                         replaced by a promoted-calibre squad (attack = league mean - 0.20,
                         defence weakness = league mean + 0.20 in log-goal units) that
                         inherits the club's current points and goals record.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import Lakehouse, is_fresh, phase_signature
from pitchatlas.logging import get_logger
from pitchatlas.simulation.at_stake_engine import LIVE_LEAGUES, LIVE_SEASON
from pitchatlas.simulation.season_twin import FixtureSet, TwinCore, build_core
from pitchatlas.utils import load_json, save_json, sha256_file, update_json_section, utc_now, write_parquet

log = get_logger("pitchatlas.simulation.counterfactual")

SCENARIOS = ["xg_boost_0_2", "neutral_venue", "promotion_shock"]
OBJECTIVES = ["title", "top_k", "relegation"]


def _fixture_set_from_artifacts(obj: pd.DataFrame, fx: pd.DataFrame, teams: list[str]) -> FixtureSet:
    idx = {t: i for i, t in enumerate(teams)}
    return FixtureSet(
        home_idx=fx["home_team"].map(idx).to_numpy(dtype=int),
        away_idx=fx["away_team"].map(idx).to_numpy(dtype=int),
        lam_home=fx["lambda_home"].to_numpy(dtype=float),
        lam_away=fx["lambda_away"].to_numpy(dtype=float),
        teams=list(teams),
        match_ids=[str(x) for x in fx["match_id"].tolist()],
    )


def _state_arrays(obj: pd.DataFrame, teams: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    o = obj.set_index("team").loc[teams]
    bs = o["base_points"].to_numpy(dtype=float)
    if "base_gf" in o.columns and o["base_gf"].notna().all():
        gf = o["base_gf"].to_numpy(dtype=float)
        ga = o["base_ga"].to_numpy(dtype=float)
    else:
        # Fallback if base goals were not persisted: keep goal difference only.
        gd = o["base_gd"].to_numpy(dtype=float)
        gf = np.clip(gd, 0.0, None)
        ga = np.clip(-gd, 0.0, None)
    return bs, gf, ga


def _run_scenario(base_core: TwinCore, teams: list[str], bs, gf, ga, fx: FixtureSet,
                  n_sims: int, seed: int, lam_h: np.ndarray, lam_a: np.ndarray, labels: list[str]) -> TwinCore:
    fx2 = FixtureSet(home_idx=fx.home_idx.copy(), away_idx=fx.away_idx.copy(),
                     lam_home=np.clip(lam_h, 0.05, 6.0), lam_away=np.clip(lam_a, 0.05, 6.0),
                     teams=list(labels), match_ids=list(fx.match_ids))
    return build_core(teams, bs, gf, ga, fx2, n_sims, seed, top_k=base_core.top_k, top_k_alt=base_core.top_k_alt,
                      n_releg=base_core.n_releg)


def _objectives_df(core: TwinCore, teams: list[str]) -> pd.DataFrame:
    pos = core.positions()
    obj, _ = core.summarize_positions(pos)
    out = pd.DataFrame({"team_idx": np.arange(len(teams))})
    for o in OBJECTIVES:
        out[o] = obj[o]
    return out


def _add_effects(rows: list[dict], code: str, scenario: str, as_of: str, teams: list[str],
                 before: pd.DataFrame, after: pd.DataFrame, n_sims: int, note: str,
                 focal: str | None = None, replacement: dict[int, str] | None = None) -> None:
    replacement = replacement or {}
    for i, team in enumerate(teams):
        shown = replacement.get(i, team)
        for o in OBJECTIVES:
            pb = float(before.loc[i, o])
            pa = float(after.loc[i, o])
            rows.append({
                "league_code": code, "season_label": LIVE_SEASON, "as_of_date": as_of, "scenario": scenario,
                "focal_team": focal, "team": shown, "replaced_team": team if i in replacement else None,
                "objective": o, "prob_before": pb, "prob_after": pa, "delta": pa - pb,
                "n_sims": n_sims, "note": note,
            })


def run_counterfactuals(cfg: PipelineConfig | None = None, force: bool = False, n_sims: int | None = None) -> dict:
    cfg = cfg or get_config()
    t0 = time.time()
    sig = phase_signature(cfg, extra={"phase": "counterfactual_v2"},
                          upstream=["simulation/live_season_simulations.parquet",
                                    "simulation/live_remaining_fixtures.parquet",
                                    "simulation/live_dc_params.parquet"])
    required = ["simulation/counterfactual_effects.parquet", "simulation/counterfactual_summary.json"]
    if not force and is_fresh(cfg, "counterfactual", sig, required):
        log.info("counterfactual.cached")
        return load_json(cfg.artifact("simulation", "counterfactual_summary.json"))

    lh = Lakehouse(cfg)
    sim_cfg = cfg.simulation
    n_sims = int(n_sims if n_sims is not None else sim_cfg.get("n_sims", 10000))
    seed0 = int(sim_cfg.get("seed", 20261225))
    obj_all = pd.read_parquet(cfg.artifact("simulation", "live_season_simulations.parquet"))
    fx_all = pd.read_parquet(cfg.artifact("simulation", "live_remaining_fixtures.parquet"))
    dcp = pd.read_parquet(cfg.artifact("simulation", "live_dc_params.parquet"))

    effects: list[dict] = []
    league_summaries: list[dict] = []

    for li, code in enumerate(LIVE_LEAGUES):
        t1 = time.time()
        obj = obj_all[obj_all["league_code"] == code].reset_index(drop=True)
        fx = fx_all[fx_all["league_code"] == code].reset_index(drop=True)
        if len(obj) == 0:
            continue
        teams = sorted(obj["team"].astype(str).tolist())
        as_of = str(obj["as_of_date"].iloc[0])
        bs, gf, ga = _state_arrays(obj, teams)
        fxset = _fixture_set_from_artifacts(obj, fx, teams)
        seed = seed0 + li * 101
        base_core = build_core(teams, bs, gf, ga, fxset, n_sims, seed,
                               top_k=int(obj["top_k"].iloc[0]), top_k_alt=int(sim_cfg.get("top_k_alt", 5)))
        before = _objectives_df(base_core, teams)
        h_idx, a_idx = fxset.home_idx, fxset.away_idx
        lam_h0, lam_a0 = fxset.lam_home.copy(), fxset.lam_away.copy()

        # DC parameters from the live 3-season model: HFA gamma and club strength maps.
        dcl = dcp[dcp["league_code"] == code]
        if len(dcl):
            gamma = float(dcl["gamma"].iloc[0])
            att_map = dict(zip(dcl["team"].astype(str), dcl["attack"].astype(float)))
            dfc_map = dict(zip(dcl["team"].astype(str), dcl["defence_weakness"].astype(float)))
        else:  # pragma: no cover - defensive
            gamma = 0.25
            att_map, dfc_map = {}, {}
        att_league = float(np.mean(list(att_map.values()))) if att_map else 0.0
        dfc_league = float(np.mean(list(dfc_map.values()))) if dfc_map else 0.0

        # ---- scenario 1: +0.2 xG to the title favourite ----
        focal_i = int(before["title"].idxmax())
        focal = teams[focal_i]
        lam_h1 = lam_h0.copy()
        lam_a1 = lam_a0.copy()
        for m in range(len(fxset)):
            if h_idx[m] == focal_i:
                lam_h1[m] += 0.2
            elif a_idx[m] == focal_i:
                lam_a1[m] += 0.2
        core1 = _run_scenario(base_core, teams, bs, gf, ga, fxset, n_sims, seed,
                              lam_h1, lam_a1, teams)
        after1 = _objectives_df(core1, teams)
        _add_effects(effects, code, "xg_boost_0_2", as_of, teams, before, after1, n_sims,
                     note=f"Title favourite {focal} receives +0.2 expected goals in every remaining fixture it plays.",
                     focal=focal)
        ftitle_before = float(before.loc[focal_i, "title"])
        ftitle_after = float(after1.loc[focal_i, "title"])

        # ---- scenario 2: neutral venue (strip home advantage gamma) ----
        scale = float(np.exp(-gamma))
        core2 = _run_scenario(base_core, teams, bs, gf, ga, fxset, n_sims, seed,
                              lam_h0 * scale, lam_a0, teams)
        after2 = _objectives_df(core2, teams)
        _add_effects(effects, code, "neutral_venue", as_of, teams, before, after2, n_sims,
                     note=f"Home lambda multiplied by exp(-gamma) with gamma={gamma:.3f} for every remaining fixture; away lambda unchanged.",
                     focal=None)
        mean_abs_title_neutral = float(np.abs(after2["title"].to_numpy() - before["title"].to_numpy()).mean())
        home_fav_drop = float((after2["title"] - before["title"]).min())

        # ---- scenario 3: promotion shock (replace most likely relegated club) ----
        bottom_i = int(before["relegation"].idxmax())
        bottom = teams[bottom_i]
        att = np.array([att_map.get(t, 0.0) for t in teams], dtype=float)
        dfc = np.array([dfc_map.get(t, 0.0) for t in teams], dtype=float)
        att_p = att_league - 0.20
        dfc_p = dfc_league + 0.20
        att2, dfc2 = att.copy(), dfc.copy()
        att2[bottom_i] = att_p
        dfc2[bottom_i] = dfc_p
        lam_h3, lam_a3 = lam_h0.copy(), lam_a0.copy()
        for m in range(len(fxset)):
            h, a = int(h_idx[m]), int(a_idx[m])
            if h == bottom_i or a == bottom_i:
                if h == bottom_i:
                    lam_h3[m] = float(np.exp(np.clip(att2[h] + dfc2[a] + gamma, -3.2, 3.2)))
                    lam_a3[m] = float(np.exp(np.clip(att2[a] + dfc2[h], -3.2, 3.2)))
                else:
                    lam_h3[m] = float(np.exp(np.clip(att2[h] + dfc2[a] + gamma, -3.2, 3.2)))
                    lam_a3[m] = float(np.exp(np.clip(att2[a] + dfc2[h], -3.2, 3.2)))
        labels = list(teams)
        labels[bottom_i] = "Promoted XI"
        core3 = _run_scenario(base_core, teams, bs, gf, ga, fxset, n_sims, seed,
                              lam_h3, lam_a3, labels)
        after3 = _objectives_df(core3, teams)
        _add_effects(effects, code, "promotion_shock", as_of, teams, before, after3, n_sims,
                     note=(f"Club with highest baseline relegation probability ({bottom}) is replaced by a promoted-calibre "
                           f"squad (attack {att_p:.3f}, defence weakness {dfc_p:.3f}) keeping its points/goals record."),
                     focal=None, replacement={bottom_i: "Promoted XI"})
        others = [i for i in range(len(teams)) if i != bottom_i]
        max_spill_title = float(max(abs(after3.loc[i, "title"] - before.loc[i, "title"]) for i in others)) if others else 0.0
        prom_before = float(before.loc[bottom_i, "relegation"])
        prom_after = float(after3.loc[bottom_i, "relegation"])

        league_summaries.append({
            "league_code": code, "as_of_date": as_of, "teams": len(teams), "remaining_fixtures": int(len(fxset)),
            "n_sims": n_sims,
            "xg_boost": {"focal_team": focal, "title_prob_before": ftitle_before, "title_prob_after": ftitle_after,
                         "delta_title_prob": ftitle_after - ftitle_before},
            "neutral_venue": {"gamma": gamma, "mean_abs_delta_title_prob": mean_abs_title_neutral,
                              "largest_title_prob_drop": home_fav_drop},
            "promotion_shock": {"replaced_club": bottom, "relegation_prob_before": prom_before,
                                "promoted_xi_relegation_prob_after": prom_after,
                                "delta_relegation_prob": prom_after - prom_before,
                                "max_abs_spillover_title_prob": max_spill_title,
                                "promoted_xi_attack": att_p, "promoted_xi_defence_weakness": dfc_p},
            "seconds": round(time.time() - t1, 1),
        })
        log.info("counterfactual.league.done", league=code, seconds=round(time.time() - t1, 1),
                 focal=focal, delta_title=round(ftitle_after - ftitle_before, 4))

    eff = pd.DataFrame(effects)
    write_parquet(eff, lh.path("simulation", "counterfactual_effects.parquet"))

    # global scenario aggregate across leagues (mean over clubs / leagues)
    agg_rows = []
    for sc, g in eff.groupby("scenario", sort=True):
        for o in OBJECTIVES:
            go = g[g["objective"] == o]
            agg_rows.append({
                "scenario": sc, "objective": o, "n_league_team_rows": int(len(go)),
                "mean_abs_delta": float(go["delta"].abs().mean()),
                "max_abs_delta": float(go["delta"].abs().max()),
                "mean_delta": float(go["delta"].mean()),
            })
    aggregate = pd.DataFrame(agg_rows)
    write_parquet(aggregate, lh.path("simulation", "counterfactual_aggregate.parquet"))

    summary = {
        "generated_at": utc_now(),
        "n_sims": n_sims,
        "seed": seed0,
        "seed_policy": "Common random numbers: each league's baseline replay uses the same seed and fixture set as the live 2026/27 season twin, and every scenario re-ranks the same sampled scorelines with only the stated structural change.",
        "leagues": league_summaries,
        "aggregate": agg_rows,
        "scenario_definitions": {
            "xg_boost_0_2": "Title favourite of each live league gets +0.2 expected goals in every remaining fixture it plays; opponents' lambdas unchanged.",
            "neutral_venue": "Home-field advantage removed from all remaining fixtures via home lambda -> home lambda * exp(-gamma) from the league's time-decayed Dixon-Coles fit.",
            "promotion_shock": "Club with highest baseline relegation probability replaced by a synthetic promoted-calibre squad (attack = league mean - 0.20, defence weakness = league mean + 0.20) inheriting its points and goal record.",
        },
        "caveats": "All scenarios are model-conditional simulations on the constructed remaining-fixture template; they are illustrative structural what-ifs, not causal field experiments, and share Monte Carlo noise of 10,000 draws per league.",
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {"counterfactual_effects.parquet": sha256_file(lh.path("simulation", "counterfactual_effects.parquet"))},
    }
    save_json(summary, lh.path("simulation", "counterfactual_summary.json"))
    update_json_section(cfg.artifact("run_manifest.json"), "phases.counterfactual", {
        "signature": sig, "completed_at": utc_now(),
        "summary": {"n_leagues": len(league_summaries), "n_sims": n_sims, "seconds": summary["runtime_seconds"]},
    })
    log.info("counterfactual.done", leagues=len(league_summaries), seconds=summary["runtime_seconds"])
    return summary
