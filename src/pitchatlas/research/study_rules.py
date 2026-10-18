"""Study 3 - VAR adoption and the five-substitutions shock.

Two quasi-experimental designs on regular-season league matches:

* VAR adoption (league-specific seasons in config: D1/I1 2017/18, SP1/F1 2018/19,
  E0 2019/20) vs top-flight comparison leagues not listed as adopters, with league and
  season fixed effects; outcomes are yellow cards, card differential, fouls and goal
  variables.  Event-study dummies trace pre-trends and dynamic effects around adoption.
* Five-substitutions rule (2020/21 onward): DiD comparing config-rich European leagues
  with other leagues, with league/season FE and an event-study around 2020/21.  Because
  the rule change was universal and coincided with COVID-19 scheduling, estimates are
  associational and documented with that caveat.

Standard errors are clustered by league (few clusters: interpret p-values cautiously).
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.lakehouse import Lakehouse
from pitchatlas.logging import get_logger
from pitchatlas.research.data import regular_matches
from pitchatlas.research.stats_utils import ols_cluster
from pitchatlas.utils import save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.research.rules")

VAR_CONTROLS = ["B1", "N1", "P1", "T1", "G1", "SC0"]


def _season_year(label: str) -> int:
    return int(str(label).split("/")[0])


def _prep_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["yellow_total"] = d["hy"] + d["ay"]
    d["fouls_total"] = d["hf"] + d["af"]
    d["cards_home"] = d["hy"] + 2.0 * d["hr"].fillna(0.0)
    d["cards_away"] = d["ay"] + 2.0 * d["ar"].fillna(0.0)
    d["home_card_diff"] = d["cards_home"] - d["cards_away"]
    d["home_fouls_diff"] = d["hf"] - d["af"]
    d["goals_total"] = d["fthg"] + d["ftag"]
    d["home_gd"] = d["fthg"] - d["ftag"]
    d["home_win"] = (d["ftr"] == "H").astype(float)
    d["home_shot_diff"] = d["hs"] - d["as_"]
    d["home_corner_diff"] = d["hc"] - d["ac"]
    return d


def _fe_did(y: np.ndarray, d: pd.DataFrame, term: str, cluster_col: str) -> tuple[pd.DataFrame, np.ndarray]:
    X = pd.concat([
        d[[term]].astype(float).reset_index(drop=True),
        pd.get_dummies(d["league_code"].astype(str), prefix="league", drop_first=True, dtype=float).reset_index(drop=True),
        pd.get_dummies(d["season_start_year"].astype(str), prefix="season", drop_first=True, dtype=float).reset_index(drop=True),
    ], axis=1)
    tab = ols_cluster(y, X, cluster=d[cluster_col].astype(str).to_numpy())
    return tab[tab["term"] == term].copy(), X.columns.to_numpy()


def _event_study(d: pd.DataFrame, outcome: str, terms: list[str]) -> pd.DataFrame:
    X = pd.concat([
        d[terms].astype(float).reset_index(drop=True),
        pd.get_dummies(d["league_code"].astype(str), prefix="league", drop_first=True, dtype=float).reset_index(drop=True),
        pd.get_dummies(d["season_start_year"].astype(str), prefix="season", drop_first=True, dtype=float).reset_index(drop=True),
    ], axis=1)
    tab = ols_cluster(d[outcome].to_numpy(dtype=float), X, cluster=d["league_code"].astype(str).to_numpy())
    return tab[tab["term"].isin(terms)].reset_index(drop=True)


def run(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    rcfg = cfg.research.get("rules", {})
    var_map_raw = rcfg.get("var_adoption", {"D1": "2017/18", "I1": "2017/18", "SP1": "2018/19", "F1": "2018/19", "E0": "2019/20"})
    var_map = {str(k): _season_year(v) for k, v in var_map_raw.items()}
    subs_year = _season_year(str(rcfg.get("five_subs_start", "2020/21")))
    rich = set(rcfg.get("rich_leagues", []))
    df = _prep_outcomes(regular_matches(cfg))
    log.info("study.rules.start", rows=len(df))

    # =====================================================================
    # VAR adoption
    # =====================================================================
    treated = sorted(var_map)
    controls = [c for c in VAR_CONTROLS if c not in var_map]
    v = df[(df["season_start_year"] >= 2012) & (df["league_code"].isin(treated + controls))].copy()
    v["treated_league"] = v["league_code"].isin(treated).astype(float)
    v["adopt_year"] = v["league_code"].map(var_map).astype(float)
    v["post"] = ((v["treated_league"] == 1.0) & (v["season_start_year"] >= v["adopt_year"])).astype(float)
    v["var_post"] = v["treated_league"] * v["post"]
    v["event_time"] = np.where(v["treated_league"] == 1.0, v["season_start_year"] - v["adopt_year"], np.nan)

    var_outcomes = ["yellow_total", "home_card_diff", "fouls_total", "home_fouls_diff", "goals_total", "home_gd", "home_win"]
    did_rows, event_frames = [], []
    for outcome in var_outcomes:
        d = v[v[outcome].notna()].copy().reset_index(drop=True)
        tab, _ = _fe_did(d[outcome].to_numpy(dtype=float), d, "var_post", "league_code")
        t = tab.iloc[0]
        did_rows.append({
            "study": "var_adoption", "outcome": outcome, "term": "var_post", "coef": float(t["coef"]), "std_err": float(t["std_err"]),
            "t": float(t["t"]), "p_value": float(t["p_value"]), "ci_low": float(t["ci_low"]), "ci_high": float(t["ci_high"]),
            "n_obs": int(t["n_obs"]), "n_leagues_treated": len(treated), "n_leagues_control": len(controls),
            "treated_leagues": ",".join(treated), "control_leagues": ",".join(controls),
            "cluster": "league_code", "pre_mean": float(d[d["var_post"] == 0][outcome].mean()),
            "post_mean_treated": float(d[(d["treated_league"] == 1) & (d["post"] == 1)][outcome].mean()),
        })
        # event study terms: <=-3, -2, (ref -1), 0, 1, 2, >=3
        bins = [
            ("ev_le_m3", -99, -3), ("ev_m2", -2, -2), ("ev_0", 0, 0), ("ev_p1", 1, 1), ("ev_p2", 2, 2), ("ev_ge_p3", 3, 99),
        ]
        for name, lo, hi in bins:
            d[name] = ((d["event_time"] >= lo) & (d["event_time"] <= hi)).astype(float)
        terms = [b[0] for b in bins]
        ev = _event_study(d, outcome, terms)
        ev.insert(0, "outcome", outcome)
        ev["study"] = "var_adoption"
        # map term -> readable label explicitly
        lab = {"ev_le_m3": "<=-3", "ev_m2": "-2", "ev_0": "0", "ev_p1": "+1", "ev_p2": "+2", "ev_ge_p3": ">=+3"}
        ev["event_label"] = ev["term"].map(lab)
        event_frames.append(ev)
    var_did = pd.DataFrame(did_rows)
    var_event = pd.concat(event_frames, ignore_index=True)
    write_parquet(var_did, lh.path("research", "var_adoption_did.parquet"))
    write_parquet(var_event, lh.path("research", "var_event_study.parquet"))

    # =====================================================================
    # Five-substitutions rule (2020/21 onward)
    # =====================================================================
    s = df[(df["season_start_year"] >= 2015) & (df["season_start_year"] <= 2025)].copy()
    s["rich_league"] = s["league_code"].isin(rich).astype(float)
    s["post"] = (s["season_start_year"] >= subs_year).astype(float)
    s["rich_post"] = s["rich_league"] * s["post"]
    s["event_time"] = s["season_start_year"] - subs_year
    subs_outcomes = ["goals_total", "home_gd", "home_win", "yellow_total", "fouls_total", "home_card_diff", "home_fouls_diff"]
    subs_rows, subs_events = [], []
    bins = [("ev_le_m3", -99, -3), ("ev_m2", -2, -2), ("ev_0", 0, 0), ("ev_p1", 1, 1), ("ev_p2", 2, 2), ("ev_ge_p3", 3, 99)]
    lab = {"ev_le_m3": "<=-3", "ev_m2": "-2", "ev_0": "0", "ev_p1": "+1", "ev_p2": "+2", "ev_ge_p3": ">=+3"}
    for outcome in subs_outcomes:
        do = s[s[outcome].notna()].copy()
        if len(do) == 0:
            subs_rows.append({
                "study": "five_substitutions", "outcome": outcome, "term": "rich_post",
                "coef": np.nan, "std_err": np.nan, "t": np.nan, "p_value": np.nan, "ci_low": np.nan, "ci_high": np.nan,
                "n_obs": 0, "n_leagues": 0, "n_rich_leagues": 0, "n_control_leagues": 0, "cluster": "league_code",
                "pre_mean": np.nan, "post_mean_rich": np.nan, "estimable": False,
                "reason": "outcome never recorded in the 2015-2025 sample",
                "comparator_leagues": ",",
            })
            continue
        cov = do.groupby(["league_code", "post"]).size().unstack(fill_value=0)
        for col in (0.0, 1.0):
            if col not in cov.columns:
                cov[col] = 0
        valid = cov[(cov[0.0] > 0) & (cov[1.0] > 0)].index
        d = do[do["league_code"].isin(valid)].copy().reset_index(drop=True)
        rich_leagues_present = int(d.loc[d["rich_league"] == 1, "league_code"].nunique())
        control_leagues_present = int(d.loc[d["rich_league"] == 0, "league_code"].nunique())
        comp = sorted(d.loc[d["rich_league"] == 0, "league_code"].unique().tolist())
        if rich_leagues_present == 0 or control_leagues_present == 0:
            reason = ("no non-rich comparator league has observed " + outcome + " in both pre- and post-2020/21 periods"
                      if control_leagues_present == 0 else "no rich league has observed outcome in both periods")
            subs_rows.append({
                "study": "five_substitutions", "outcome": outcome, "term": "rich_post",
                "coef": np.nan, "std_err": np.nan, "t": np.nan, "p_value": np.nan, "ci_low": np.nan, "ci_high": np.nan,
                "n_obs": int(len(d)), "n_leagues": int(d["league_code"].nunique()), "n_rich_leagues": rich_leagues_present,
                "n_control_leagues": control_leagues_present, "cluster": "league_code",
                "pre_mean": float(d[d["post"] == 0][outcome].mean()) if (d["post"] == 0).any() else np.nan,
                "post_mean_rich": float(d[(d["rich_league"] == 1) & (d["post"] == 1)][outcome].mean()) if ((d["rich_league"] == 1) & (d["post"] == 1)).any() else np.nan,
                "estimable": False, "reason": reason, "comparator_leagues": ",".join(comp),
            })
            continue
        tab, _ = _fe_did(d[outcome].to_numpy(dtype=float), d, "rich_post", "league_code")
        t = tab.iloc[0]
        subs_rows.append({
            "study": "five_substitutions", "outcome": outcome, "term": "rich_post", "coef": float(t["coef"]), "std_err": float(t["std_err"]),
            "t": float(t["t"]), "p_value": float(t["p_value"]), "ci_low": float(t["ci_low"]), "ci_high": float(t["ci_high"]),
            "n_obs": int(t["n_obs"]), "n_leagues": int(d["league_code"].nunique()), "n_rich_leagues": rich_leagues_present,
            "n_control_leagues": control_leagues_present,
            "cluster": "league_code", "pre_mean": float(d[d["post"] == 0][outcome].mean()),
            "post_mean_rich": float(d[(d["rich_league"] == 1) & (d["post"] == 1)][outcome].mean()),
            "estimable": True, "reason": "ok", "comparator_leagues": ",".join(comp),
        })
        for name, lo, hi in bins:
            d[name] = ((d["event_time"] >= lo) & (d["event_time"] <= hi)).astype(float) * d["rich_league"]
        ev = _event_study(d, outcome, [b[0] for b in bins])
        ev = ev[np.isfinite(ev["std_err"].to_numpy(dtype=float))].reset_index(drop=True)
        ev.insert(0, "outcome", outcome)
        ev["study"] = "five_substitutions"
        ev["event_label"] = ev["term"].map(lab)
        subs_events.append(ev)
    subs_did = pd.DataFrame(subs_rows)
    subs_event = pd.concat(subs_events, ignore_index=True) if subs_events else pd.DataFrame()
    write_parquet(subs_did, lh.path("research", "five_subs_did.parquet"))
    write_parquet(subs_event, lh.path("research", "five_subs_event_study.parquet"))

    def _row(tab: pd.DataFrame, outcome: str) -> dict:
        r = tab[tab["outcome"] == outcome].iloc[0]
        return {"coef": float(r["coef"]) if pd.notna(r["coef"]) else None,
                "std_err": float(r["std_err"]) if pd.notna(r["std_err"]) else None,
                "p_value": float(r["p_value"]) if pd.notna(r["p_value"]) else None,
                "ci_low": float(r["ci_low"]) if pd.notna(r["ci_low"]) else None,
                "ci_high": float(r["ci_high"]) if pd.notna(r["ci_high"]) else None,
                "n_obs": int(r["n_obs"]), "estimable": bool(r.get("estimable", True)),
                "reason": str(r.get("reason", "ok"))}

    summary = {
        "generated_at": utc_now(),
        "study": "VAR adoption and five-substitutions shock",
        "var_adoption_years": {k: f"{v}/{str(v + 1)[-2:]}" for k, v in var_map.items()},
        "var_controls": controls,
        "var_sample_seasons": [int(v["season_start_year"].min()), int(v["season_start_year"].max())],
        "var_sample_matches": int(len(v)),
        "var_results": {o: _row(var_did, o) for o in var_outcomes},
        "var_event_note": "Event-time dummies relative to adoption season - 1 (reference); coefficients are in outcome units relative to control leagues and the omitted pre-year.",
        "five_subs_start": f"{subs_year}/{str(subs_year + 1)[-2:]}",
        "five_subs_sample_seasons": [int(s["season_start_year"].min()), int(s["season_start_year"].max())],
        "five_subs_sample_matches": int(len(s)),
        "five_subs_rich_leagues": sorted(rich),
        "five_subs_results": {o: _row(subs_did, o) for o in subs_outcomes},
        "five_subs_n_estimable_outcomes": int(subs_did["estimable"].sum()),
        "five_subs_not_estimable": subs_did.loc[~subs_did["estimable"], ["outcome", "reason", "n_obs"]].to_dict(orient="records"),
        "five_subs_event_note": "Rich-league event-time dummies relative to 2019/20 (reference); non-rich leagues enter through league and season fixed effects. Event studies are estimated only for outcomes with at least one non-rich comparator league observed in both pre- and post-2020/21 periods.",
        "caveats": (
            "VAR adoption is staggered and non-random across leagues; comparison leagues may have adopted VAR later or used different "
            "disciplinary reporting standards, and cards/fouls are only recorded for a subset of leagues in the source data. "
            "The five-substitutions change was adopted universally in 2020/21 and coincided with COVID-19 fixture congestion, so the "
            "rich-vs-other contrast is an associational DiD, not a clean causal effect. For cards, EC (National League) is the only "
            "non-rich league with recorded cards in both periods, so that contrast is fragile; fouls are not recorded by non-rich "
            "leagues after 2020/21 and are therefore not estimable as a DiD. Standard errors cluster on league and with few clusters "
            "p-values are approximate."
        ),
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {
            "var_adoption_did.parquet": sha256_file(lh.path("research", "var_adoption_did.parquet")),
            "five_subs_did.parquet": sha256_file(lh.path("research", "five_subs_did.parquet")),
            "five_subs_event_study.parquet": sha256_file(lh.path("research", "five_subs_event_study.parquet")),
        },
    }
    save_json(summary, lh.path("research", "rules_summary.json"))
    log.info("study.rules.done", seconds=summary["runtime_seconds"],
             var_cards=round(summary["var_results"]["yellow_total"]["coef"], 3),
             subs_goals=round(summary["five_subs_results"]["goals_total"]["coef"], 3),
             subs_estimable=summary["five_subs_n_estimable_outcomes"])
    return summary
