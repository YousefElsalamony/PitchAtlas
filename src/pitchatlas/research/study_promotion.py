"""Study 5 - Promotion shock across six national pyramids.

Promotion events are identified from the Silver lineage table (``is_newly_promoted``) for
the English, Scottish, German, Italian, Spanish and French pyramids.  For each promoted
club we follow its points per match (PPG), goal difference per match and league-relative
performance from the season before promotion (event time -1, lower tier) through the
first four seasons in the higher tier (event times 0..3 where observed).

Outputs: event-level records, event-time aggregate panel, regression coefficients and a
summary JSON with drop at promotion, survival and relegation/promotion bounce rates.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as st

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.ingest.entity_resolution import attach_team_ids
from pitchatlas.ingest.lakehouse import Lakehouse
from pitchatlas.logging import get_logger
from pitchatlas.research.stats_utils import ols_cluster
from pitchatlas.utils import save_json, sha256_file, utc_now, write_parquet

log = get_logger("pitchatlas.research.promotion")


def run(cfg: PipelineConfig | None = None) -> dict[str, Any]:
    cfg = cfg or get_config()
    t0 = time.time()
    lh = Lakehouse(cfg)
    rcfg = cfg.research.get("promotion", {})
    pyramids = list(rcfg.get("pyramids", ["england", "scotland", "germany", "italy", "spain", "france"]))
    bounce_window = int(rcfg.get("bounce_window", 4))

    cols = ["match_id", "league_code", "season_label", "season_start_year", "date", "country", "home_team", "away_team",
            "fthg", "ftag", "ftr", "is_playoff_match", "is_partial_season"]
    silver = pd.read_parquet(cfg.artifact("silver", "matches.parquet"), columns=cols)
    silver = attach_team_ids(silver)
    reg = silver[~silver["is_partial_season"] & ~silver["is_playoff_match"]].copy()
    reg["home_pts"] = np.where(reg["ftr"] == "H", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))
    reg["away_pts"] = np.where(reg["ftr"] == "A", 3.0, np.where(reg["ftr"] == "D", 1.0, 0.0))

    home = pd.DataFrame({
        "team_id": reg["home_team_id"], "team_name": reg["home_team"], "league_code": reg["league_code"],
        "season_label": reg["season_label"], "season_start_year": reg["season_start_year"],
        "gf": reg["fthg"], "ga": reg["ftag"], "pts": reg["home_pts"],
    })
    away = pd.DataFrame({
        "team_id": reg["away_team_id"], "team_name": reg["away_team"], "league_code": reg["league_code"],
        "season_label": reg["season_label"], "season_start_year": reg["season_start_year"],
        "gf": reg["ftag"], "ga": reg["fthg"], "pts": reg["away_pts"],
    })
    long = pd.concat([home, away], ignore_index=True)
    ts = long.groupby(["team_id", "team_name", "league_code", "season_label", "season_start_year"], as_index=False).agg(
        n_matches=("gf", "size"), pts=("pts", "sum"), gf=("gf", "sum"), ga=("ga", "sum"))
    ts["ppg"] = ts["pts"] / ts["n_matches"]
    ts["gd_pg"] = (ts["gf"] - ts["ga"]) / ts["n_matches"]
    ls = ts.groupby(["league_code", "season_start_year"], as_index=False).agg(
        league_ppg=("ppg", "mean"), league_gd_pg=("gd_pg", "mean"), league_teams=("team_id", "nunique"))
    ts = ts.merge(ls, on=["league_code", "season_start_year"], how="left")
    ts["ppg_vs_league"] = ts["ppg"] - ts["league_ppg"]
    ts["gd_vs_league"] = ts["gd_pg"] - ts["league_gd_pg"]
    ts_by_team = {tid: g.set_index("season_start_year") for tid, g in ts.groupby("team_id")}

    lin = pd.read_parquet(cfg.artifact("silver", "team_season_lineage.parquet"))
    lin = lin[lin["pyramid"].isin(pyramids)].copy()
    events = lin[lin["is_newly_promoted"] == True].reset_index(drop=True)  # noqa: E712
    events["event_id"] = np.arange(len(events))
    log.info("study.promotion.start", n_events=len(events))

    records = []
    for ev in events.itertuples(index=False):
        s0 = int(ev.season_start_year)
        team_ts = ts_by_team.get(ev.team_id)
        if team_ts is None:
            continue
        for sy in range(s0 - 1, s0 + bounce_window):
            if sy not in team_ts.index:
                continue
            row = team_ts.loc[sy]
            if isinstance(row, pd.DataFrame):
                row = row.iloc[0]
            records.append({
                "event_id": int(ev.event_id), "team_id": ev.team_id, "team_name": ev.team_name, "pyramid": ev.pyramid,
                "promoted_league_code": ev.league_code, "promoted_tier": int(ev.tier), "origin_league_code": ev.prev_league,
                "origin_tier": ev.prev_tier, "promoted_season_label": ev.season_label, "promoted_season_start_year": s0,
                "event_time": int(sy - s0), "season_start_year": int(sy), "season_label": row["season_label"],
                "league_code": row["league_code"], "tier": int(cfg.leagues.get(row["league_code"], {}).get("tier", -1)),
                "n_matches": int(row["n_matches"]), "ppg": float(row["ppg"]), "gd_pg": float(row["gd_pg"]),
                "league_ppg": float(row["league_ppg"]), "league_gd_pg": float(row["league_gd_pg"]),
                "ppg_vs_league": float(row["ppg_vs_league"]), "gd_vs_league": float(row["gd_vs_league"]),
                "same_as_promoted_league": bool(row["league_code"] == ev.league_code),
            })
    ev_df = pd.DataFrame(records)
    write_parquet(ev_df, lh.path("research", "promotion_event_records.parquet"))

    es = ev_df.groupby("event_time", as_index=False).agg(
        n_events=("event_id", "nunique"), n_team_seasons=("event_id", "size"),
        mean_ppg=("ppg", "mean"), mean_gd_pg=("gd_pg", "mean"),
        mean_ppg_vs_league=("ppg_vs_league", "mean"), mean_gd_vs_league=("gd_vs_league", "mean"),
        sd_ppg_vs_league=("ppg_vs_league", "std"), share_same_league=("same_as_promoted_league", "mean"),
    )
    es["se_ppg_vs_league"] = es["sd_ppg_vs_league"] / np.sqrt(es["n_events"])
    fine = ev_df.groupby(["event_time", "promoted_tier"], as_index=False).agg(
        n_events=("event_id", "nunique"), mean_ppg=("ppg", "mean"),
        mean_ppg_vs_league=("ppg_vs_league", "mean"), share_same_league=("same_as_promoted_league", "mean"))
    write_parquet(es, lh.path("research", "promotion_event_study.parquet"))
    write_parquet(fine, lh.path("research", "promotion_event_study_by_tier.parquet"))

    # ---------------- paired drop from pre-promotion season to first top-tier season ----------------
    pre = ev_df[ev_df["event_time"] == -1].set_index("event_id")
    first = ev_df[ev_df["event_time"] == 0].set_index("event_id")
    paired = pre.join(first, lsuffix="_pre", rsuffix="_first", how="inner")
    paired = paired.dropna(subset=["ppg_pre", "ppg_first"])
    diff_raw = paired["ppg_first"] - paired["ppg_pre"]
    diff_rel = paired["ppg_vs_league_first"] - paired["ppg_vs_league_pre"]
    n_pair = int(len(paired))
    if n_pair > 1:
        t_raw, p_raw = st.ttest_1samp(diff_raw, 0.0)
        t_rel, p_rel = st.ttest_1samp(diff_rel, 0.0)
    else:
        t_raw = p_raw = t_rel = p_rel = float("nan")

    # ---------------- survival / bounce rates ----------------
    e1 = ev_df[ev_df["event_time"] == 1][["event_id", "same_as_promoted_league", "tier"]]
    first_meta = ev_df[ev_df["event_time"] == 0][["event_id", "promoted_tier", "promoted_league_code"]].set_index("event_id")
    e1m = e1.set_index("event_id").join(first_meta, how="inner")
    # restrict to events with a record at +1 (i.e. season s0+1 observed)
    n_obs_1 = int(len(e1m))
    survived_1 = float(e1m["same_as_promoted_league"].mean()) if n_obs_1 else float("nan")
    dropped_1 = e1m[e1m["same_as_promoted_league"] == False]  # noqa: E712
    share_left_1 = float(len(dropped_1) / n_obs_1) if n_obs_1 else float("nan")
    relegated_back_1 = float((dropped_1["tier"] > dropped_1["promoted_tier"]).mean()) if len(dropped_1) else float("nan")

    late = ev_df[ev_df["event_time"].isin([1, 2, 3])].copy()
    late = late.merge(first_meta, on="event_id", how="left")
    grp = late.groupby("event_id").agg(min_tier=("tier", "min"), max_tier=("tier", "max"))
    grp = grp.join(first_meta[["promoted_tier"]], how="inner")
    n_obs_late = int(len(grp))
    relegated_within = float((grp["max_tier"] > grp["promoted_tier"]).mean()) if n_obs_late else float("nan")
    higher_mask = grp["promoted_tier"] > 1
    promoted_again = float((grp.loc[higher_mask, "min_tier"] < grp.loc[higher_mask, "promoted_tier"]).mean()) if higher_mask.any() else float("nan")

    # ---------------- event-time regressions ----------------
    reg_rows = []
    # model A: event times 0..3 relative to event 0 (within higher tier adaptation)
    d0 = ev_df[ev_df["event_time"].between(0, 3)].copy()
    X = pd.DataFrame({f"event_{t}": (d0["event_time"] == t).astype(float) for t in [1, 2, 3]})
    tab = ols_cluster(d0["ppg_vs_league"].to_numpy(dtype=float), X, cluster=d0["team_id"].astype(str).to_numpy())
    tab = tab[tab["term"] != "const"].copy()
    tab["model"] = "event_0_to_3_ref_event0"
    tab["outcome"] = "ppg_vs_league"
    reg_rows.append(tab)
    # model B: event times -1..3 relative to event -1 (promotion shock)
    d1 = ev_df[ev_df["event_time"].between(-1, 3)].copy()
    X = pd.DataFrame({f"event_{t}": (d1["event_time"] == t).astype(float) for t in [0, 1, 2, 3]})
    tab = ols_cluster(d1["ppg_vs_league"].to_numpy(dtype=float), X, cluster=d1["team_id"].astype(str).to_numpy())
    tab = tab[tab["term"] != "const"].copy()
    tab["model"] = "event_m1_to_3_ref_event_m1"
    tab["outcome"] = "ppg_vs_league"
    reg_rows.append(tab)
    reg_coef = pd.concat(reg_rows, ignore_index=True)
    write_parquet(reg_coef, lh.path("research", "promotion_event_coefficients.parquet"))

    by_league = ev_df[ev_df["event_time"] == 0].groupby(["promoted_league_code", "promoted_tier"]).agg(
        n_promotions=("event_id", "nunique"), mean_ppg=("ppg", "mean"),
        mean_ppg_vs_league=("ppg_vs_league", "mean"), share_same_league=("same_as_promoted_league", "mean")).reset_index()
    write_parquet(by_league, lh.path("research", "promotion_by_target_league.parquet"))

    summary = {
        "generated_at": utc_now(),
        "study": "Promotion shock across six national pyramids",
        "pyramids": pyramids,
        "bounce_window_seasons": bounce_window,
        "n_promotion_events": int(events["event_id"].nunique()),
        "n_events_with_data": int(ev_df["event_id"].nunique()),
        "n_by_pyramid": {str(k): int(v) for k, v in events["pyramid"].value_counts().to_dict().items()},
        "event_study": es.to_dict(orient="records"),
        "pre_to_first_paired": {
            "n_pairs": n_pair, "mean_ppg_pre": float(paired["ppg_pre"].mean()), "mean_ppg_first": float(paired["ppg_first"].mean()),
            "mean_ppg_drop": float(diff_raw.mean()), "se_ppg_drop": float(diff_raw.std(ddof=1) / np.sqrt(n_pair)) if n_pair > 1 else None,
            "t_ppg_drop": float(t_raw), "p_ppg_drop": float(p_raw),
            "mean_ppg_vs_league_pre": float(paired["ppg_vs_league_pre"].mean()),
            "mean_ppg_vs_league_first": float(paired["ppg_vs_league_first"].mean()),
            "mean_rel_drop": float(diff_rel.mean()), "t_rel_drop": float(t_rel), "p_rel_drop": float(p_rel),
        },
        "survival": {
            "n_events_observed_at_plus1": n_obs_1, "share_still_in_promoted_league_year1": survived_1,
            "share_left_promoted_league_year1": share_left_1,
            "share_of_leavers_dropping_down_a_tier": relegated_back_1,
            "n_events_observed_late_window": n_obs_late, "share_relegated_within_3_seasons": relegated_within,
            "share_promoted_again_within_3_seasons_tier_gt1": promoted_again,
        },
        "event_regression": reg_coef[["model", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs"]].to_dict(orient="records"),
        "by_target_league": by_league.to_dict(orient="records"),
        "caveats": "Event-time comparisons against a different tier at -1 partly reflect tier difficulty rather than a pure causal shock; later event times condition on staying in the data and in the division (survivorship). Promoted clubs are not randomly assigned and squad investment is unobserved.",
        "runtime_seconds": round(time.time() - t0, 1),
        "sha256": {
            "promotion_event_records.parquet": sha256_file(lh.path("research", "promotion_event_records.parquet")),
            "promotion_event_study.parquet": sha256_file(lh.path("research", "promotion_event_study.parquet")),
        },
    }
    save_json(summary, lh.path("research", "promotion_summary.json"))
    log.info("study.promotion.done", events=summary["n_promotion_events"], n_pair=n_pair,
             drop=round(summary["pre_to_first_paired"]["mean_ppg_drop"], 3), seconds=summary["runtime_seconds"])
    return summary
