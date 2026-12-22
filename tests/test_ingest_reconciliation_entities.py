"""Reconciliation, quarantines, deterministic entity resolution and tier lineage."""

from __future__ import annotations

import pandas as pd

from pitchatlas.config import get_canonical_map
from pitchatlas.ingest.entity_resolution import (
    EntityResolver,
    attach_team_ids,
    build_team_registry,
    normalize_referee,
)

EXPECTED_QUARANTINE_IDS = {"BRA_2016_1892", "F2_2025-26_11146", "G1_2014-15_5199", "G1_2018-19_6122"}
EXPECTED_PARTIAL = {
    "AUT": 96, "DNK": 102, "JPN": 199, "MEX": 167, "POL": 162, "ROU": 159, "RUS": 16, "SWZ": 107,
}
EXPECTED_RELEGATIONS = {"AUT": 2, "DNK": 2, "JPN": 3, "MEX": 3, "POL": 3, "ROU": 2, "RUS": 2, "SWZ": 2}


def test_silver_row_counts_and_quality_flags(silver):
    assert silver.shape == (296196, 33)
    assert silver["match_id"].is_unique
    assert not silver["fthg"].isna().any() and not silver["ftag"].isna().any()
    assert not silver["ftr"].isna().any() and set(silver["ftr"].unique()) == {"H", "D", "A"}
    assert not silver["date"].isna().any()
    assert silver["date"].min() == pd.Timestamp("1995-07-19")
    assert silver["date"].max() == pd.Timestamp("2026-12-21")
    assert silver["league_code"].nunique() == 38
    assert silver["continent"].nunique() == 4
    assert silver["season_label"].nunique() == 47
    assert int(silver["season_start_year"].min()) == 1995
    assert int(silver["season_start_year"].max()) == 2026
    assert silver["tier"].between(1, 5).all()
    assert int(silver["is_partial_season"].sum()) == 1008
    assert int(silver["is_playoff_match"].sum()) == 468
    assert int(silver["stat_repaired"].sum()) == 19
    assert silver["hs"].dropna().ge(0).all() and silver["as_"].dropna().ge(0).all()
    both_h = silver["hs"].notna() & silver["hst"].notna()
    both_a = silver["as_"].notna() & silver["ast"].notna()
    assert (silver.loc[both_h, "hs"] >= silver.loc[both_h, "hst"]).all()
    assert (silver.loc[both_a, "as_"] >= silver.loc[both_a, "ast"]).all()


def test_data_quality_and_forensic_reports(json_loader):
    dq = json_loader("silver/data_quality_report.json")
    fr = json_loader("audit/forensic_remediation_report.json")
    assert dq["rows"] == fr["rows"] == {
        "excel_rows_read": 308955,
        "blank_trailing_rows_dropped": 12755,
        "raw_match_rows": 296200,
        "quarantined": 4,
        "silver_clean_rows": 296196,
    }
    assert dq["n_files"] == fr["n_files"] == 47
    assert dq["n_sheets"] == fr["n_sheets"] == 672
    assert dq["n_empty_sheets_skipped"] == fr["n_empty_sheets_skipped"] == 8
    assert all(dq["checks"].values())
    assert dq["flags"]["partial_season_rows"] == 1008
    assert dq["flags"]["playoff_match_rows"] == 468
    assert dq["flags"]["partial_season_rows_by_league"] == EXPECTED_PARTIAL
    assert set(dq["flags"]["partial_season_leagues"]) == set(EXPECTED_PARTIAL)
    assert dq["repairs"]["stat_repaired_rows"] == 19
    assert fr["repairs"]["stat_repaired_rows"] == 19
    assert fr["repairs"]["htr_mismatches_recomputed"] == 1
    assert fr["repairs"]["ftr_mismatches_found"] == 0
    htr_fixtures = fr["repairs"]["htr_mismatch_fixtures"]
    assert len(htr_fixtures) == 1
    assert htr_fixtures[0]["match_id"] == "EC_2007-08_1240"
    assert htr_fixtures[0]["htr"] == "A" and htr_fixtures[0]["htr_recomputed"] == "D"
    assert dq["silver_sha256"] == fr["silver_sha256"]


def test_quarantined_matches_are_excluded_from_silver(quarantine, silver):
    assert len(quarantine) == 4
    assert set(quarantine["match_id"].astype(str)) == EXPECTED_QUARANTINE_IDS
    assert set(quarantine["quarantine_reason"].astype(str)) == {"missing_final_score_and_result"}
    assert quarantine["match_id"].is_unique
    assert not set(quarantine["match_id"].astype(str)) & set(silver["match_id"].astype(str))


def test_reconciliation_by_league_and_source(reconciliation, silver):
    assert reconciliation.shape == (38, 22)
    assert reconciliation["league_code"].is_unique
    assert set(reconciliation["league_code"]) == set(silver["league_code"].unique())
    totals = reconciliation.select_dtypes("number").sum()
    assert int(totals["excel_rows_read"]) == 308955
    assert int(totals["blank_rows_dropped"]) == 12755
    assert int(totals["raw_rows"]) == 296200
    assert int(totals["quarantined"]) == 4
    assert int(totals["clean_rows"]) == int(totals["raw_rows"] - totals["quarantined"]) == 296196
    assert int(totals["partial_season_rows"]) == 1008
    assert int(totals["playoff_rows"]) == 468
    assert int(totals["referee_rows"]) == 74932
    assert int(totals["full_stats_rows"]) == 128810
    assert totals["n_seasons"] == 903
    assert reconciliation["source"].value_counts().to_dict() == {"euro": 22, "extra": 16}
    assert reconciliation["raw_rows"].equals(reconciliation["clean_rows"] + reconciliation["quarantined"])
    grouped = silver.groupby("league_code").size()
    rec_clean = reconciliation.set_index("league_code")["clean_rows"].reindex(grouped.index)
    assert (grouped.astype(int) == rec_clean.astype(int)).all()


def test_partial_season_flags_match_by_league(silver):
    partial = silver[silver["is_partial_season"]]
    assert partial["season_label"].unique().tolist() == ["2026/27"]
    assert partial["league_code"].value_counts().to_dict() == EXPECTED_PARTIAL
    assert set(partial["league_code"].unique()) == set(EXPECTED_RELEGATIONS)


def test_canonical_map_merges_are_resolved(teams):
    cm = get_canonical_map()
    resolver = EntityResolver(cm)
    merge_total = sum(len(v) for v in cm.merge.values())
    assert merge_total == 23
    assert len(cm.merge) == 14
    assert len(cm.do_not_merge) == 26
    assert len(cm.encoding_fixes) == 3

    registry = teams.set_index("country")["team_name"].groupby(level=0).apply(set).to_dict()
    for country, aliases in cm.merge.items():
        for alias, target in aliases.items():
            assert resolver.clean_team(alias, country) == target
            assert resolver.team_id(country, alias) == resolver.team_id(country, target)
            assert resolver.make_team_id(country, target) == f"{country.lower().replace(' ', '-')}::{resolver_team_slug(target)}"
            assert target in registry[country]
            assert alias not in registry[country] or alias == target


def resolver_team_slug(name: str) -> str:
    from pitchatlas.ingest.entity_resolution import slugify

    return slugify(name)


def test_all_do_not_merge_pairs_remain_distinct(teams):
    cm = get_canonical_map()
    resolver = EntityResolver(cm)
    registry = {country: set(teams[teams["country"] == country]["team_name"]) for country in teams["country"].unique()}
    for pair in cm.do_not_merge:
        country, a, b = pair["country"], pair["a"], pair["b"]
        ca, cb = resolver.clean_team(a, country), resolver.clean_team(b, country)
        assert ca != cb
        ida, idb = resolver.team_id(country, a), resolver.team_id(country, b)
        assert ida != idb
        assert ca in registry[country] and cb in registry[country]
        assert ida in set(teams["team_id"]) and idb in set(teams["team_id"])


def test_silver_team_names_are_canonical_and_referees_are_idempotent(silver):
    cm = get_canonical_map()
    raw_names = set(silver["home_team"].dropna()) | set(silver["away_team"].dropna())
    for country, aliases in cm.merge.items():
        sub = silver[silver["country"] == country]
        present = set(sub["home_team"]) | set(sub["away_team"])
        assert not (present & set(aliases)), f"unmerged alias remains in {country}"
    for name in list(raw_names)[:500]:
        assert name == str(name).strip()
    refs = silver["referee"].dropna().unique()
    assert all(normalize_referee(r) == r for r in refs)
    assert normalize_referee("  Smith,   John  ") == "John Smith"
    assert normalize_referee("O'Brien, Pat") == "Pat O'Brien"
    assert normalize_referee(None) is None


def test_team_registry_rebuilds_deterministically(silver, teams):
    sub = silver[["match_id", "league_code", "country", "continent", "tier", "season_label",
                  "season_start_year", "date", "home_team", "away_team"]].copy()
    enriched = attach_team_ids(sub)
    assert enriched["home_team_id"].str.contains("::").all()
    assert enriched["away_team_id"].str.contains("::").all()
    rebuilt = build_team_registry(enriched)
    assert len(rebuilt) == len(teams) == 1290
    assert rebuilt["team_id"].tolist() == teams["team_id"].tolist()
    for col in ("team_name", "country", "continent", "leagues", "tier_min", "tier_max",
                "first_season", "last_season", "n_matches"):
        assert rebuilt[col].tolist() == teams[col].tolist(), col
    assert int(teams["n_matches"].sum()) == 2 * len(silver)
    assert teams["team_id"].is_unique
    assert teams["n_matches"].min() >= 1


def test_tier_lineage_transitions_and_flags(lineage, teams):
    assert len(lineage) == 16109
    assert lineage["team_id"].nunique() <= len(teams)
    counts = lineage["transition"].value_counts().to_dict()
    assert counts == {"stayed": 12443, "new": 2036, "promoted": 819, "relegated": 811}
    assert int(lineage["is_newly_promoted"].sum()) == 819
    assert int(lineage["is_newly_relegated"].sum()) == 811
    assert (lineage["is_new_to_league"] == (lineage["prev_league"] != lineage["league_code"])).all()
    assert (lineage["is_newly_promoted"] == (lineage["transition"] == "promoted")).all()
    assert (lineage["is_newly_relegated"] == (lineage["transition"] == "relegated")).all()
    new = lineage[lineage["transition"] == "new"]
    promoted = lineage[lineage["transition"] == "promoted"]
    relegated = lineage[lineage["transition"] == "relegated"]
    stayed = lineage[lineage["transition"] == "stayed"]
    assert new["prev_tier"].isna().all()
    assert (promoted["tier"] < promoted["prev_tier"]).all()
    assert (relegated["tier"] > relegated["prev_tier"]).all()
    assert (stayed["tier"] == stayed["prev_tier"]).all()
    assert (lineage["n_matches"] > 0).all()
    assert lineage.groupby(["country", "team_id", "season_start_year"]).size().max() == 1
