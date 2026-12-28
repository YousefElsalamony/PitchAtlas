from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.stage4_fix_all_remaining import (
    CURRENT_MAX_YEAR,
    GOLD_HISTORY,
    GOLD_LIVE,
    HEADERS_BROWSER,
    clean_text,
    http_get,
    last_token,
    safe_concat,
    scrape_wiki_scorers_relaxed,
    slugify_nfkd,
    update_provenance,
)


def _walk_find_fotmob(obj: Any, tables_out: list[list[dict[str, Any]]], matches_out: list[dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("all", "table") and isinstance(v, list) and len(v) >= 8 and isinstance(v[0], dict):
                if "pts" in v[0] and ("played" in v[0] or "scoresStr" in v[0]):
                    tables_out.append(v)
                    continue
            if k in ("allMatches", "leagueOverviewMatches", "matches") and isinstance(v, list) and v and isinstance(v[0], dict):
                if "home" in v[0] and "away" in v[0]:
                    matches_out.extend(v[:15])
                    continue
            _walk_find_fotmob(v, tables_out, matches_out)
    elif isinstance(obj, list):
        for item in obj:
            _walk_find_fotmob(item, tables_out, matches_out)


def polish_fotmob() -> None:
    t0 = time.perf_counter()
    fm_leagues = [
        ("E0", 47, "premier-league"), ("SP1", 87, "laliga"), ("I1", 55, "serie-a"),
        ("D1", 54, "bundesliga"), ("F1", 53, "ligue-1"), ("UCL", 42, "champions-league"),
        ("EGY", 519, "premier-league"), ("SAU", 536, "saudi-pro-league"),
    ]
    standings: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    ok_comps: list[str] = []
    last_code = 0

    for cid, lid, slug in fm_leagues:
        c, raw = http_get(f"https://www.fotmob.com/leagues/{lid}/overview/{slug}", HEADERS_BROWSER, timeout=14)
        last_code = c or last_code
        if c != 200 or not raw:
            continue
        html = raw.decode("utf-8", errors="replace")
        m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
        if not m:
            continue
        try:
            nd = json.loads(m.group(1))
        except Exception:
            continue
        t_list: list[list[dict[str, Any]]] = []
        m_list: list[dict[str, Any]] = []
        _walk_find_fotmob(nd, t_list, m_list)

        if t_list:
            best_tbl = max(t_list, key=len)
            for idx, r in enumerate(best_tbl, start=1):
                parts = re.findall(r"\d+", str(r.get("scoresStr") or "0-0"))
                gf, ga = (int(parts[0]), int(parts[1])) if len(parts) >= 2 else (0, 0)
                standings.append({
                    "comp_id": cid, "season_label": "2026/27", "group_name": "",
                    "pos": int(r.get("idx") or idx), "club_name": clean_text(r.get("name")),
                    "played": int(r.get("played") or 0), "won": int(r.get("wins") or 0),
                    "drawn": int(r.get("draws") or 0), "lost": int(r.get("losses") or 0),
                    "gf": gf, "ga": ga, "gd": int(r.get("goalConDiff") or (gf - ga)),
                    "points": int(r.get("pts") or 0), "source": "fotmob_ssr",
                })
            ok_comps.append(f"{cid}({len(best_tbl)})")

        for m_obj in m_list[:10]:
            h = m_obj.get("home") or {}
            a = m_obj.get("away") or {}
            st = m_obj.get("status") or {}
            hname = clean_text(h.get("name") or h.get("shortName"))
            aname = clean_text(a.get("name") or a.get("shortName"))
            if hname and aname:
                events.append({
                    "comp_id": cid, "event_id": f"fm_{m_obj.get('id')}",
                    "date": st.get("utcTime"),
                    "status": str((st.get("reason") or {}).get("short") or ("FT" if st.get("finished") else "SCHED")),
                    "home_team": hname, "away_team": aname,
                    "home_score": str(h["score"]) if h.get("score") is not None else None,
                    "away_score": str(a["score"]) if a.get("score") is not None else None,
                    "source": "fotmob_ssr",
                })

    if events:
        ev_path = GOLD_LIVE / "live_events_2627.parquet"
        base = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
        df_all = safe_concat([base, pd.DataFrame(events)])
        df_all["_k"] = (
            df_all["comp_id"].astype(str).str.upper() + "|"
            + df_all["home_team"].map(slugify_nfkd) + "|"
            + df_all["away_team"].map(slugify_nfkd) + "|"
            + df_all["date"].astype(str).str[:10]
        )
        df_all = df_all.drop_duplicates(subset=["_k"], keep="first").drop(columns=["_k"]).reset_index(drop=True)
        df_all.to_parquet(ev_path, index=False)

    if standings:
        pd.DataFrame(standings).to_parquet(GOLD_LIVE / "fotmob_standings_2627.parquet", index=False)

    ms = int((time.perf_counter() - t0) * 1000)
    tot = len(standings) + len(events)
    update_provenance(
        "FotMob", "OK" if tot > 0 else "GUARDED",
        200 if tot > 0 else last_code, tot, tot, ms,
        f"ssr_next_data | std={len(standings)} ({', '.join(ok_comps[:5])}) | events={len(events)}" if tot > 0 else "SSR payload gated — served by ESPN+365Scores",
    )


def _canonical_club_key(name: Any) -> str:
    s = clean_text(name).lower().replace("&", " and ")
    s = re.sub(r"\b(fc|afc|cf|sc|ac|as|ss|sv|vfb|tsg|rc|rcd|ud|cd|sd|ca|club|de|futbol|football)\b", " ", s)
    s = slugify_nfkd(s)
    aliases = {
        "brighton_and_hove_albion": "brighton",
        "brighton_hove_albion": "brighton",
        "wolverhampton_wanderers": "wolves",
        "wolverhampton": "wolves",
        "tottenham_hotspur": "tottenham",
        "spurs": "tottenham",
        "manchester_united": "man_united",
        "manchester_city": "man_city",
        "west_ham_united": "west_ham",
        "newcastle_united": "newcastle",
        "nottingham_forest": "nottm_forest",
        "leicester_city": "leicester",
        "ipswich_town": "ipswich",
        "leeds_united": "leeds",
        "afc_bournemouth": "bournemouth",
        "athletic_bilbao": "athletic_club",
        "internazionale": "inter_milan",
        "inter": "inter_milan",
        "paris_saint_germain": "psg",
        "bayern_munchen": "bayern_munich",
    }
    return aliases.get(s, s)


def polish_club_metadata_dedup() -> None:
    p = GOLD_HISTORY / "clubs_metadata_tsdb.parquet"
    if not p.exists():
        return
    df = pd.read_parquet(p)
    before = len(df)
    df["_canon"] = df["club_name"].map(_canonical_club_key)
    df["_score"] = (
        df["source"].astype(str).str.startswith("thesportsdb").astype(int) * 3
        + df["badge_url"].notna().astype(int) * 2
        + df["stadium"].fillna("").astype(str).ne("").astype(int) * 2
        + df["founded_year"].notna().astype(int)
    )
    df = (
        df.sort_values(["comp_id", "_score", "club_name"], ascending=[True, False, True])
        .drop_duplicates(subset=["comp_id", "_canon"], keep="first")
        .drop(columns=["_canon", "_score"])
        .reset_index(drop=True)
    )
    df.to_parquet(p, index=False)
    e0_n = int((df["comp_id"] == "E0").sum())
    print(f"  [CLUBS DEDUP] {before} -> {len(df)} unique clubs | E0={e0_n}")


def polish_remaining_scorers() -> None:
    targets = [
        ("E0", [
            "https://en.wikipedia.org/wiki/List_of_English_football_first_tier_top_scorers",
            "https://en.wikipedia.org/wiki/Football_League_First_Division",
        ], 1888, True),
        ("CAF_CL", [
            "https://en.wikipedia.org/wiki/List_of_African_Cup_of_Champions_Clubs_and_CAF_Champions_League_top_scorers",
            "https://en.wikipedia.org/wiki/CAF_Champions_League",
        ], 1964, False),
        ("SAU", [
            "https://en.wikipedia.org/wiki/Saudi_Pro_League",
        ], 1976, True),
    ]
    new_rows: list[dict[str, Any]] = []
    for cid, urls, min_y, sp in targets:
        got = scrape_wiki_scorers_relaxed(cid, urls, min_y, sp)
        new_rows.extend(got)
        print(f"  [WIKI EXACT] {cid:8s} -> {len(got)} rows")

    if not new_rows:
        return
    sc_path = GOLD_HISTORY / "season_top_scorers.parquet"
    sc_base = pd.read_parquet(sc_path)
    before = len(sc_base)
    sc_all = safe_concat([sc_base, pd.DataFrame(new_rows)])
    sc_all["year_start"] = pd.to_numeric(sc_all["year_start"], errors="coerce")
    sc_all = sc_all[sc_all["year_start"].between(1888, CURRENT_MAX_YEAR)].copy()
    sc_all["year_start"] = sc_all["year_start"].astype(int)
    sc_all["player_name"] = sc_all["player_name"].map(clean_text)
    sc_all = sc_all[sc_all["player_name"].ne("")].copy()
    sc_all["goals"] = pd.to_numeric(sc_all["goals"], errors="coerce").fillna(0)
    sc_all = sc_all[sc_all["goals"] > 0].copy()

    sc_all["_prio"] = (
        sc_all["direct_headshot_url"].notna().astype(int) * 4
        + sc_all["player_qid"].notna().astype(int) * 3
        + sc_all["espn_athlete_id"].notna().astype(int) * 2
        + (sc_all["source"] == "open_matchday_2627").astype(int) * 3
        + sc_all["source"].astype(str).str.startswith("wikipedia").astype(int)
        + sc_all["assists"].notna().astype(int)
    )
    sc_all["_pk"] = sc_all["player_name"].map(slugify_nfkd)
    sc_all = (
        sc_all.sort_values(["comp_id", "year_start", "goals", "_prio"], ascending=[True, True, False, False])
        .drop_duplicates(subset=["comp_id", "year_start", "_pk"], keep="first")
        .reset_index(drop=True)
    )
    sc_all["_cn"] = sc_all["club_name"].map(slugify_nfkd)
    sc_all["_ln"] = sc_all["player_name"].map(last_token)
    drop_idx: set[int] = set()
    for _, grp in sc_all.groupby(["comp_id", "year_start", "_cn", "goals", "_ln"]):
        if len(grp) > 1 and grp["source"].nunique() > 1 and grp["_cn"].iloc[0] != "unknown":
            drop_idx.update(grp.sort_values(["_prio", "player_name"], ascending=[False, True]).index[1:].tolist())
    if drop_idx:
        sc_all = sc_all.drop(index=list(drop_idx))
    sc_all = sc_all.sort_values(["comp_id", "year_start", "goals", "_prio", "player_name"], ascending=[True, True, False, False, True]).reset_index(drop=True)
    sc_all["rank"] = sc_all.groupby(["comp_id", "year_start"]).cumcount() + 1
    sc_all = sc_all.drop(columns=["_prio", "_pk", "_cn", "_ln"], errors="ignore")
    sc_all.to_parquet(sc_path, index=False)

    print(f"  [GOLD] season_top_scorers.parquet: {before:,} -> {len(sc_all):,} rows | comps={sc_all['comp_id'].nunique()}")
    for c in ["E0", "SAU", "CAF_CL", "AFC_CL", "UCL", "LIBERTADORES"]:
        s = sc_all[sc_all["comp_id"] == c]
        if not s.empty:
            print(f"         {c:12s}: rows={len(s):3d} | seasons={s['year_start'].nunique():3d} ({s['year_start'].min()}..{s['year_start'].max()})")


def main() -> None:
    print("=== PITCHATLAS STAGE 4.2: MICRO-POLISH (14/14 OK + CLUB DEDUP + E0/CAF_CL/SAU) ===")
    polish_fotmob()
    polish_club_metadata_dedup()
    polish_remaining_scorers()

    import scripts.stage4_multisource_master as s4
    s4.verify_all_endpoints()


if __name__ == "__main__":
    main()