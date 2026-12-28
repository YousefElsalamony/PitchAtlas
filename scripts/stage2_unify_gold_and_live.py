"""
PitchAtlas — Stage 2 Master Data Unification & Live Fusion
Fixes:
  1. Awards canonicalization (merge GOLDEN_SHOE -> EUROPEAN_GOLDEN_SHOE, fix FIFA_WORLD_PLAYER >= 2016,
     scrape UEFA_WOMEN_POTY & full PUSKAS 2009-2025, deduplicate, disk-verified save).
  2. ESPN live sync repair (gzip decoding, valid slugs eng.1/esp.1/ita.1/ger.1/fra.1/uefa.champions/egy.1/ksa.1,
     valid YYYYMMDD-YYYYMMDD date window) fused with local open_matchday_2627 & fd_2627 CSVs.
  3. season_editions.parquet cleanup (purge year_start > 2026 garbage up to 2089, add missing EGY/SC0/pre-1992 E0).
  4. season_standings_day1.parquet full rebuild (1888-2026/27 across 41+ leagues incl. EGY & SAU, era-correct pts).
  5. season_top_scorers.parquet backfill (1916-2026 international tournaments from local goalscorers.csv,
     2026/27 live scorers/assists from open_matchday_2627 players_2627.csv, + Wikipedia league golden boots).
"""

from __future__ import annotations

import gzip
import io
import json
import re
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GOLD_HISTORY = ROOT / "artifacts" / "gold" / "history"
GOLD_EXPANSION = ROOT / "artifacts" / "gold" / "expansion"
GOLD_LIVE = ROOT / "artifacts" / "gold" / "live"
BRONZE_LIVE = ROOT / "artifacts" / "bronze" / "live_2026_27"
OPEN_MATCHDAY_DIR = (
    ROOT / "data" / "archive_v2" / "open_matchday_2627" / "open-matchday-master" / "data"
)
INTL_DIRS = [
    ROOT / "data" / "external_harvest" / "international",
    ROOT / "_pre_fix_backup_20261228" / "data" / "external_harvest" / "international",
]

HEADERS = {
    "User-Agent": "PitchAtlasBot/2.0 (Academic Football Analytics; Python urllib)",
    "Accept": "application/json,text/html,*/*;q=0.8",
    "Accept-Encoding": "gzip",
}

CURRENT_MAX_YEAR_START = 2026

OPEN_MATCHDAY_TO_COMP = {
    "ENG_1_premier-league": "E0",
    "ENG_2_championship": "E1",
    "ENG_3_league-one": "E2",
    "ENG_4_league-two": "E3",
    "ENG_5_national-league": "EC",
    "ESP_1_la-liga": "SP1",
    "ESP_2_segunda-division": "SP2",
    "GER_1_bundesliga": "D1",
    "GER_2_2-bundesliga": "D2",
    "ITA_1_serie-a": "I1",
    "ITA_2_serie-b": "I2",
    "FRA_1_ligue-1": "F1",
    "FRA_2_ligue-2": "F2",
    "NED_1_eredivisie": "N1",
    "POR_1_primeira-liga": "P1",
    "BEL_1_pro-league": "B1",
    "GRE_1_super-league": "G1",
    "SCO_1_premiership": "SC0",
    "SCO_2_championship": "SC1",
    "SCO_3_league-one": "SC2",
    "TUR_1_super-lig": "T1",
    "AUT_1_bundesliga": "AUT",
    "DEN_1_superliga": "DNK",
    "NOR_1_eliteserien": "NOR",
    "POL_1_ekstraklasa": "POL",
    "EGY_1_premier-league": "EGY",
    "SAU_1_pro-league": "SAU",
    "SAU_1_saudi-pro-league": "SAU",
    "ARG_1_liga-profesional": "ARG",
    "BRA_1_serie-a": "BRA",
    "MEX_1_liga-mx": "MEX",
    "JPN_1_j1-league": "JPN",
    "CHN_1_super-league": "CHN",
}

ESPN_LEAGUES = {
    "E0": ("eng.1", "Premier League"),
    "SP1": ("esp.1", "La Liga"),
    "I1": ("ita.1", "Serie A"),
    "D1": ("ger.1", "Bundesliga"),
    "F1": ("fra.1", "Ligue 1"),
    "UCL": ("uefa.champions", "UEFA Champions League"),
    "EGY": ("egy.1", "Egyptian Premier League"),
    "SAU": ("ksa.1", "Saudi Pro League"),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def http_get_bytes(url: str, timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        if exc.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return exc.code, raw
    except Exception as exc:
        return 0, str(exc).encode("utf-8", errors="ignore")


def http_get_json(url: str, timeout: int = 20) -> tuple[int, dict[str, Any]]:
    status, raw = http_get_bytes(url, timeout=timeout)
    try:
        return status, json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return status, {"_raw": raw.decode("utf-8", errors="replace")[:300]}


def read_wiki_tables(url: str) -> list[pd.DataFrame]:
    status, raw = http_get_bytes(url, timeout=25)
    if status != 200:
        return []
    html = raw.decode("utf-8", errors="replace")
    try:
        return pd.read_html(io.StringIO(html))
    except Exception:
        return []


def clean_wiki_text(val: Any) -> str:
    if pd.isna(val):
        return ""
    s = str(val)
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def slugify_id(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", clean_wiki_text(text).lower()).strip("_")
    return s or "unknown"


def season_from_year(year: int, split: bool = True) -> str:
    if not split:
        return str(year)
    return f"{year}/{str(year + 1)[-2:]}"


def parse_year_start(label: Any) -> int | None:
    if pd.isna(label):
        return None
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(label))
    return int(m.group(1)) if m else None


def backup_gold_files() -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = ROOT / f"_stage2_backup_{ts}"
    bdir.mkdir(parents=True, exist_ok=True)
    for p in GOLD_HISTORY.glob("*.parquet"):
        shutil.copy2(p, bdir / p.name)
    print(f"[BACKUP] Saved gold/history parquets -> {bdir}")
    return bdir


# ---------------------------------------------------------------------------
# [1/5] AWARDS CANONICALIZATION & MISSING AWARDS SCRAPE
# ---------------------------------------------------------------------------
def scrape_uefa_women_poty() -> list[dict[str, Any]]:
    url = "https://en.wikipedia.org/wiki/UEFA_Women%27s_Player_of_the_Year_Award"
    tables = read_wiki_tables(url)
    rows: list[dict[str, Any]] = []
    for tbl in tables:
        cols = [clean_wiki_text(c).lower() for c in tbl.columns]
        if not any("season" in c or "year" in c for c in cols):
            continue
        if not any("player" in c or "winner" in c for c in cols):
            continue
        for _, r in tbl.iterrows():
            vals = [clean_wiki_text(x) for x in r.values]
            season_txt = vals[0]
            yr = parse_year_start(season_txt)
            if not yr or yr < 2012 or yr > 2026:
                continue
            if len(cols) >= 4 and ("1st" in cols[1] or "winner" in cols[1]):
                for rank_idx, col_i in enumerate([1, 2, 3], start=1):
                    if col_i < len(vals) and vals[col_i]:
                        player = re.sub(r"\([^)]*\)", "", vals[col_i]).strip()
                        if player and player.lower() not in {"nan", "—", "-"}:
                            rows.append(
                                {
                                    "award_id": "UEFA_WOMEN_POTY",
                                    "award_name": "UEFA Women's Player of the Year",
                                    "year": yr + 1 if "/" in season_txt or "–" in season_txt else yr,
                                    "season_label": season_from_year(yr, True),
                                    "rank": rank_idx,
                                    "player_id": f"wiki_{slugify_id(player)}",
                                    "player_name": player,
                                    "player_qid": None,
                                    "club_name": None,
                                    "nationality": None,
                                    "points": None,
                                    "source": "wikipedia_stage2",
                                    "gender": "women",
                                }
                            )
            else:
                player_idx = next((i for i, c in enumerate(cols) if "player" in c or "winner" in c), 1)
                club_idx = next((i for i, c in enumerate(cols) if "club" in c or "team" in c), -1)
                player = vals[player_idx] if player_idx < len(vals) else ""
                club = vals[club_idx] if 0 <= club_idx < len(vals) else None
                if player and player.lower() not in {"nan", "not awarded"}:
                    rows.append(
                        {
                            "award_id": "UEFA_WOMEN_POTY",
                            "award_name": "UEFA Women's Player of the Year",
                            "year": yr + 1 if "/" in season_txt or "–" in season_txt else yr,
                            "season_label": season_from_year(yr, True),
                            "rank": 1,
                            "player_id": f"wiki_{slugify_id(player)}",
                            "player_name": player,
                            "player_qid": None,
                            "club_name": club,
                            "nationality": None,
                            "points": None,
                            "source": "wikipedia_stage2",
                            "gender": "women",
                        }
                    )
        if rows:
            break
    return rows


def scrape_puskas_award() -> list[dict[str, Any]]:
    url = "https://en.wikipedia.org/wiki/FIFA_Pusk%C3%A1s_Award"
    tables = read_wiki_tables(url)
    rows: list[dict[str, Any]] = []
    for tbl in tables:
        cols = [clean_wiki_text(c).lower() for c in tbl.columns]
        if not any("year" in c for c in cols) or not any("player" in c for c in cols):
            continue
        yr_i = next(i for i, c in enumerate(cols) if "year" in c)
        pl_i = next(i for i, c in enumerate(cols) if "player" in c)
        tm_i = next((i for i, c in enumerate(cols) if "team" in c or "club" in c), -1)
        rk_i = next((i for i, c in enumerate(cols) if "rank" in c or "place" in c), -1)
        last_yr = None
        for _, r in tbl.iterrows():
            vals = [clean_wiki_text(x) for x in r.values]
            yr = parse_year_start(vals[yr_i]) if yr_i < len(vals) else None
            if yr and 2009 <= yr <= 2026:
                last_yr = yr
            elif last_yr is None:
                continue
            else:
                yr = last_yr
            player = vals[pl_i] if pl_i < len(vals) else ""
            if not player or player.lower() in {"nan", "player"}:
                continue
            rank = 1
            if 0 <= rk_i < len(vals):
                m_rk = re.search(r"\d+", vals[rk_i])
                if m_rk:
                    rank = int(m_rk.group(0))
            if rank > 3:
                continue
            rows.append(
                {
                    "award_id": "PUSKAS",
                    "award_name": "FIFA Puskás Award",
                    "year": yr,
                    "season_label": season_from_year(yr - 1, True),
                    "rank": rank,
                    "player_id": f"wiki_{slugify_id(player)}",
                    "player_name": player,
                    "player_qid": None,
                    "club_name": vals[tm_i] if 0 <= tm_i < len(vals) else None,
                    "nationality": None,
                    "points": None,
                    "source": "wikipedia_stage2",
                    "gender": "men",
                }
            )
    return rows


def unify_awards() -> None:
    print("\n=== [1/5] CANONICALIZING & ENRICHING awards_history.parquet ===")
    path = GOLD_HISTORY / "awards_history.parquet"
    df = pd.read_parquet(path)
    before_n = len(df)
    print(f"  [DISK BEFORE] rows={before_n} | award_ids={df['award_id'].nunique()}")

    if "gender" not in df.columns:
        df["gender"] = "men"

    df["award_id"] = df["award_id"].replace({"GOLDEN_SHOE": "EUROPEAN_GOLDEN_SHOE"})
    df.loc[df["award_id"] == "EUROPEAN_GOLDEN_SHOE", "award_name"] = "European Golden Shoe"

    df["year"] = pd.to_numeric(df["year"], errors="coerce")
    mask_best = (df["award_id"] == "FIFA_WORLD_PLAYER") & (df["year"] >= 2016)
    df.loc[mask_best, "award_id"] = "FIFA_BEST_MEN"
    df.loc[mask_best, "award_name"] = "The Best FIFA Men's Player"

    mask_fbd = (df["award_id"] == "FIFA_WORLD_PLAYER") & (df["year"].between(2010, 2015))
    df.loc[mask_fbd, "award_id"] = "FIFA_BALLON_DOR"
    df.loc[mask_fbd, "award_name"] = "FIFA Ballon d'Or"

    women_ids = {"BALLON_DOR_FEMININ", "FIFA_BEST_WOMEN", "FIFA_WOMEN_POTY", "UEFA_WOMEN_POTY"}
    df["gender"] = np.where(df["award_id"].isin(women_ids), "women", "men")

    extra_rows = scrape_uefa_women_poty() + scrape_puskas_award()
    if extra_rows:
        df_extra = pd.DataFrame(extra_rows)
        df = pd.concat([df, df_extra], ignore_index=True)

    df["player_name"] = df["player_name"].map(clean_wiki_text)
    df = df[df["player_name"].ne("") & df["year"].notna()].copy()
    df["year"] = df["year"].astype(int)
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce").fillna(1).astype(int)
    df["season_label"] = df["season_label"].fillna(
        df["year"].map(lambda y: season_from_year(int(y) - 1, True))
    )
    df["_richness"] = (
        df["player_qid"].notna().astype(int) * 4
        + df["points"].notna().astype(int) * 2
        + df["club_name"].notna().astype(int)
        + df["nationality"].notna().astype(int)
    )
    df["_player_key"] = df["player_name"].map(slugify_id)
    df = (
        df.sort_values(["award_id", "year", "rank", "_richness"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["award_id", "year", "rank", "_player_key"], keep="first")
        .drop(columns=["_richness", "_player_key"])
        .reset_index(drop=True)
    )

    df.to_parquet(path, index=False)

    check = pd.read_parquet(path)
    summary = (
        check.groupby(["gender", "award_id"])["year"]
        .agg(["count", "nunique", "min", "max"])
        .reset_index()
    )
    print(f"  [DISK AFTER ] rows={len(check)} (delta={len(check) - before_n:+d})")
    print(summary.to_string(index=False))


# ---------------------------------------------------------------------------
# [2/5] LIVE 2026/27 FUSION (LOCAL open_matchday_2627 + fd_2627 + FIXED ESPN)
# ---------------------------------------------------------------------------
def compute_table_from_matches(df_m: pd.DataFrame, comp_id: str, season_label: str) -> pd.DataFrame:
    if df_m.empty:
        return pd.DataFrame()
    pts_win = 3
    recs: dict[str, dict[str, Any]] = {}
    for _, r in df_m.iterrows():
        h, a = str(r["home_team"]).strip(), str(r["away_team"]).strip()
        hg, ag = r["fthg"], r["ftag"]
        if pd.isna(hg) or pd.isna(ag) or not h or not a:
            continue
        hg, ag = int(hg), int(ag)
        for t in (h, a):
            if t not in recs:
                recs[t] = {"club_name": t, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        recs[h]["played"] += 1
        recs[a]["played"] += 1
        recs[h]["gf"] += hg
        recs[h]["ga"] += ag
        recs[a]["gf"] += ag
        recs[a]["ga"] += hg
        if hg > ag:
            recs[h]["won"] += 1
            recs[h]["points"] += pts_win
            recs[a]["lost"] += 1
        elif hg < ag:
            recs[a]["won"] += 1
            recs[a]["points"] += pts_win
            recs[h]["lost"] += 1
        else:
            recs[h]["drawn"] += 1
            recs[a]["drawn"] += 1
            recs[h]["points"] += 1
            recs[a]["points"] += 1
    out = pd.DataFrame(recs.values())
    if out.empty:
        return out
    out["gd"] = out["gf"] - out["ga"]
    out = out.sort_values(["points", "gd", "gf", "club_name"], ascending=[False, False, False, True]).reset_index(drop=True)
    out["pos"] = out.index + 1
    out["comp_id"] = comp_id
    out["season_label"] = season_label
    out["year_start"] = parse_year_start(season_label) or 2026
    out["edition_id"] = f"{comp_id}_{season_label.replace('/', '_')}"
    return out


def fetch_espn_live_league(comp_id: str, slug: str) -> tuple[list[dict], list[dict]]:
    now = datetime.now(timezone.utc)
    d_start = (now - timedelta(days=7)).strftime("%Y%m%d")
    d_end = (now + timedelta(days=14)).strftime("%Y%m%d")

    sb_url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d_start}-{d_end}"
    st_code, sb = http_get_json(sb_url)
    events: list[dict] = []
    if st_code == 200 and isinstance(sb, dict):
        for ev in sb.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            competitors = comp.get("competitors") or []
            home = next((c for c in competitors if c.get("homeAway") == "home"), {})
            away = next((c for c in competitors if c.get("homeAway") == "away"), {})
            events.append(
                {
                    "comp_id": comp_id,
                    "event_id": ev.get("id"),
                    "date": ev.get("date"),
                    "status": (ev.get("status") or {}).get("type", {}).get("name"),
                    "home_team": (home.get("team") or {}).get("displayName"),
                    "away_team": (away.get("team") or {}).get("displayName"),
                    "home_score": home.get("score"),
                    "away_score": away.get("score"),
                    "source": "espn_live",
                }
            )

    std_url = f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
    std_code, std = http_get_json(std_url)
    standings: list[dict] = []
    if std_code == 200 and isinstance(std, dict):
        children = std.get("children") or [std]
        for grp in children:
            entries = (grp.get("standings") or {}).get("entries") or []
            for idx, entry in enumerate(entries, start=1):
                stats = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
                standings.append(
                    {
                        "comp_id": comp_id,
                        "season_label": "2026/27",
                        "pos": int(stats.get("rank", idx) or idx),
                        "club_name": (entry.get("team") or {}).get("displayName"),
                        "played": int(stats.get("gamesPlayed", 0) or 0),
                        "won": int(stats.get("wins", 0) or 0),
                        "drawn": int(stats.get("ties", 0) or 0),
                        "lost": int(stats.get("losses", 0) or 0),
                        "gf": int(stats.get("pointsFor", 0) or 0),
                        "ga": int(stats.get("pointsAgainst", 0) or 0),
                        "gd": int(stats.get("pointDifferential", 0) or 0),
                        "points": int(stats.get("points", 0) or 0),
                        "source": "espn_live",
                    }
                )
    return events, standings


def load_local_2627_results_and_fixtures() -> tuple[pd.DataFrame, pd.DataFrame]:
    res_frames: list[pd.DataFrame] = []
    fix_frames: list[pd.DataFrame] = []

    if OPEN_MATCHDAY_DIR.exists():
        for folder, comp_id in OPEN_MATCHDAY_TO_COMP.items():
            fdir = OPEN_MATCHDAY_DIR / folder
            if not fdir.exists():
                continue
            rf = fdir / "results_2627.csv"
            if rf.exists():
                try:
                    d = pd.read_csv(rf)
                    if not d.empty and {"home", "away", "ft_home", "ft_away"}.issubset(d.columns):
                        res_frames.append(
                            pd.DataFrame(
                                {
                                    "comp_id": comp_id,
                                    "date": d.get("date"),
                                    "home_team": d["home"],
                                    "away_team": d["away"],
                                    "fthg": pd.to_numeric(d["ft_home"], errors="coerce"),
                                    "ftag": pd.to_numeric(d["ft_away"], errors="coerce"),
                                    "season_label": "2026/27",
                                    "source": "open_matchday_2627",
                                }
                            )
                        )
                except Exception:
                    pass
            ff = fdir / "fixtures_2627.csv"
            if ff.exists():
                try:
                    d = pd.read_csv(ff)
                    if not d.empty and {"home", "away"}.issubset(d.columns):
                        fix_frames.append(
                            pd.DataFrame(
                                {
                                    "comp_id": comp_id,
                                    "date": d.get("date"),
                                    "home_team": d["home"],
                                    "away_team": d["away"],
                                    "status": "STATUS_SCHEDULED",
                                    "home_score": None,
                                    "away_score": None,
                                    "source": "open_matchday_2627",
                                }
                            )
                        )
                except Exception:
                    pass

    covered = set(pd.concat(res_frames)["comp_id"].unique()) if res_frames else set()
    if BRONZE_LIVE.exists():
        for csv_p in BRONZE_LIVE.glob("fd_2627_*.csv"):
            comp_id = csv_p.stem.replace("fd_2627_", "")
            if comp_id in covered:
                continue
            try:
                d = pd.read_csv(csv_p)
                if not d.empty and {"HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(d.columns):
                    res_frames.append(
                        pd.DataFrame(
                            {
                                "comp_id": comp_id,
                                "date": d.get("Date"),
                                "home_team": d["HomeTeam"],
                                "away_team": d["AwayTeam"],
                                "fthg": pd.to_numeric(d["FTHG"], errors="coerce"),
                                "ftag": pd.to_numeric(d["FTAG"], errors="coerce"),
                                "season_label": "2026/27",
                                "source": "fd_2627",
                            }
                        )
                    )
            except Exception:
                pass

    df_res = pd.concat(res_frames, ignore_index=True) if res_frames else pd.DataFrame()
    df_fix = pd.concat(fix_frames, ignore_index=True) if fix_frames else pd.DataFrame()
    return df_res, df_fix


def sync_live_fused() -> pd.DataFrame:
    print("\n=== [2/5] FUSING LIVE 2026/27 (FIXED ESPN + LOCAL open_matchday_2627) ===")
    GOLD_LIVE.mkdir(parents=True, exist_ok=True)
    df_local_res, df_local_fix = load_local_2627_results_and_fixtures()

    all_events: list[dict] = []
    all_standings: list[pd.DataFrame] = []

    for comp_id, (slug, _) in ESPN_LEAGUES.items():
        espn_ev, espn_std = fetch_espn_live_league(comp_id, slug)
        local_fix = df_local_fix[df_local_fix["comp_id"] == comp_id] if not df_local_fix.empty else pd.DataFrame()
        local_res = df_local_res[df_local_res["comp_id"] == comp_id] if not df_local_res.empty else pd.DataFrame()

        if espn_ev:
            all_events.extend(espn_ev)
        elif not local_fix.empty:
            all_events.extend(local_fix.head(30).to_dict("records"))

        if espn_std:
            std_df = pd.DataFrame(espn_std)
        elif not local_res.empty:
            std_df = compute_table_from_matches(local_res, comp_id, "2026/27")
            std_df["source"] = "local_2627_computed"
        else:
            std_df = pd.DataFrame()

        if not std_df.empty:
            all_standings.append(std_df)
            std_df.to_parquet(GOLD_LIVE / f"standings_{comp_id}.parquet", index=False)

        ev_count = len(espn_ev) if espn_ev else min(len(local_fix), 30)
        print(f"  [LIVE] {comp_id:4s} ({slug:14s}) | events={ev_count:3d} (espn={len(espn_ev):2d}) | standings={len(std_df):2d}")

    if all_events:
        pd.DataFrame(all_events).to_parquet(GOLD_LIVE / "live_events_2627.parquet", index=False)
    if all_standings:
        pd.concat(all_standings, ignore_index=True).to_parquet(GOLD_LIVE / "live_standings_2627.parquet", index=False)

    return df_local_res


# ---------------------------------------------------------------------------
# [3/5] PURGE FUTURE GARBAGE FROM season_editions.parquet
# ---------------------------------------------------------------------------
def clean_season_editions() -> None:
    print("\n=== [3/5] CLEANING season_editions.parquet (PURGING >2026 GARBAGE) ===")
    ed_path = GOLD_HISTORY / "season_editions.parquet"
    reg_path = GOLD_HISTORY / "competitions_registry.parquet"
    ed = pd.read_parquet(ed_path)
    reg = pd.read_parquet(reg_path) if reg_path.exists() else pd.DataFrame()

    before_n = len(ed)
    ed["year_start"] = pd.to_numeric(ed["year_start"], errors="coerce")
    bad_future = ed["year_start"] > CURRENT_MAX_YEAR_START
    print(f"  [PURGE] Dropping {int(bad_future.sum())} future placeholder rows (year_start > {CURRENT_MAX_YEAR_START})")
    ed = ed[~bad_future & ed["year_start"].notna()].copy()
    ed["year_start"] = ed["year_start"].astype(int)

    existing_keys = set(zip(ed["comp_id"], ed["year_start"]))
    comp_name_map = dict(zip(reg["comp_id"], reg["name"])) if not reg.empty else {}
    new_rows: list[dict[str, Any]] = []

    uni_path = GOLD_EXPANSION / "all_40_leagues_unified_history.parquet"
    if uni_path.exists():
        uni = pd.read_parquet(uni_path, columns=["league_code", "season"])
        for comp_id in ["E0", "EGY", "SC0", "SAU"]:
            sub = uni[uni["league_code"] == comp_id]
            for s in sub["season"].dropna().unique():
                ys = parse_year_start(s)
                if not ys or ys > CURRENT_MAX_YEAR_START or (comp_id, ys) in existing_keys:
                    continue
                lbl = str(s) if "/" in str(s) else season_from_year(ys, comp_id not in {"BRA", "ARG"})
                new_rows.append(
                    {
                        "edition_id": f"{comp_id}_{lbl.replace('/', '_')}",
                        "comp_id": comp_id,
                        "comp_name": comp_name_map.get(comp_id, comp_id),
                        "edition_qid": None,
                        "season_label": lbl,
                        "year_start": ys,
                        "year_end": ys + 1 if "/" in lbl else ys,
                        "champion_name": None,
                        "source": "unified_history_stage2",
                    }
                )
                existing_keys.add((comp_id, ys))

    if new_rows:
        ed = pd.concat([ed, pd.DataFrame(new_rows)], ignore_index=True)

    ed = (
        ed.sort_values(["comp_id", "year_start"])
        .drop_duplicates(subset=["comp_id", "year_start"], keep="first")
        .reset_index(drop=True)
    )
    ed.to_parquet(ed_path, index=False)
    check = pd.read_parquet(ed_path)
    print(f"  [SAVED] season_editions.parquet: {before_n} -> {len(check)} rows | comps={check['comp_id'].nunique()} | yrs={check['year_start'].min()}..{check['year_start'].max()}")


# ---------------------------------------------------------------------------
# [4/5] REBUILD season_standings_day1.parquet (1888-2026/27 + EGY & SAU)
# ---------------------------------------------------------------------------
def points_per_win(comp_id: str, year_start: int) -> int:
    if comp_id in {"E0", "E1", "E2", "E3", "EC"}:
        return 3 if year_start >= 1981 else 2
    if comp_id == "T1":
        return 3 if year_start >= 1987 else 2
    return 3 if year_start >= 1994 else 2


def rebuild_full_standings(df_local_2627: pd.DataFrame) -> None:
    print("\n=== [4/5] REBUILDING season_standings_day1.parquet (1888-2026/27 + MENA) ===")
    std_path = GOLD_HISTORY / "season_standings_day1.parquet"
    existing = pd.read_parquet(std_path)

    frames: list[pd.DataFrame] = []
    uni_path = GOLD_EXPANSION / "all_40_leagues_unified_history.parquet"
    if uni_path.exists():
        u = pd.read_parquet(uni_path)
        u = u.rename(columns={"league_code": "comp_id", "season": "season_label"})
        frames.append(u[["comp_id", "season_label", "date", "home_team", "away_team", "fthg", "ftag"]])

    mena_path = GOLD_EXPANSION / "mena_historical_matches.parquet"
    if mena_path.exists():
        m = pd.read_parquet(mena_path)
        m = m.rename(columns={"league_code": "comp_id", "season": "season_label"})
        frames.append(m[["comp_id", "season_label", "date", "home_team", "away_team", "fthg", "ftag"]])

    if not df_local_2627.empty:
        frames.append(df_local_2627[["comp_id", "season_label", "date", "home_team", "away_team", "fthg", "ftag"]])

    if not frames:
        print("  [SKIP] No match history sources found.")
        return

    all_m = pd.concat(frames, ignore_index=True)
    all_m["fthg"] = pd.to_numeric(all_m["fthg"], errors="coerce")
    all_m["ftag"] = pd.to_numeric(all_m["ftag"], errors="coerce")
    all_m = all_m.dropna(subset=["comp_id", "home_team", "away_team", "fthg", "ftag"]).copy()
    all_m["year_start"] = all_m["season_label"].map(parse_year_start)
    all_m.loc[all_m["year_start"].isna(), "year_start"] = all_m.loc[all_m["year_start"].isna(), "date"].map(parse_year_start)
    all_m = all_m[all_m["year_start"].between(1888, CURRENT_MAX_YEAR_START)].copy()
    all_m["year_start"] = all_m["year_start"].astype(int)

    all_m["date_str"] = all_m["date"].astype(str).str.slice(0, 10)
    all_m = all_m.drop_duplicates(subset=["comp_id", "date_str", "home_team", "away_team"], keep="last")

    all_m["ppw"] = [points_per_win(c, y) for c, y in zip(all_m["comp_id"], all_m["year_start"])]
    home = pd.DataFrame(
        {
            "comp_id": all_m["comp_id"],
            "year_start": all_m["year_start"],
            "club_name": all_m["home_team"].astype(str).str.strip(),
            "played": 1,
            "won": (all_m["fthg"] > all_m["ftag"]).astype(int),
            "drawn": (all_m["fthg"] == all_m["ftag"]).astype(int),
            "lost": (all_m["fthg"] < all_m["ftag"]).astype(int),
            "gf": all_m["fthg"].astype(int),
            "ga": all_m["ftag"].astype(int),
            "points": np.where(all_m["fthg"] > all_m["ftag"], all_m["ppw"], np.where(all_m["fthg"] == all_m["ftag"], 1, 0)),
        }
    )
    away = pd.DataFrame(
        {
            "comp_id": all_m["comp_id"],
            "year_start": all_m["year_start"],
            "club_name": all_m["away_team"].astype(str).str.strip(),
            "played": 1,
            "won": (all_m["ftag"] > all_m["fthg"]).astype(int),
            "drawn": (all_m["ftag"] == all_m["fthg"]).astype(int),
            "lost": (all_m["ftag"] < all_m["fthg"]).astype(int),
            "gf": all_m["ftag"].astype(int),
            "ga": all_m["fthg"].astype(int),
            "points": np.where(all_m["ftag"] > all_m["fthg"], all_m["ppw"], np.where(all_m["ftag"] == all_m["fthg"], 1, 0)),
        }
    )
    long_df = pd.concat([home, away], ignore_index=True)
    agg = (
        long_df.groupby(["comp_id", "year_start", "club_name"], as_index=False)
        .sum(numeric_only=True)
    )
    agg["gd"] = agg["gf"] - agg["ga"]
    agg = agg.sort_values(["comp_id", "year_start", "points", "gd", "gf", "club_name"], ascending=[True, True, False, False, False, True])
    agg["pos"] = agg.groupby(["comp_id", "year_start"]).cumcount() + 1

    lbl_map = (
        existing.dropna(subset=["comp_id", "year_start", "season_label"])
        .drop_duplicates(["comp_id", "year_start"])
        .set_index(["comp_id", "year_start"])["season_label"]
        .to_dict()
    )
    calendar_leagues = {"BRA", "SWE", "NOR", "FIN", "IRL", "JPN", "CHN", "USA"}
    agg["season_label"] = [
        lbl_map.get((c, int(y)), season_from_year(int(y), split=(c not in calendar_leagues)))
        for c, y in zip(agg["comp_id"], agg["year_start"])
    ]
    agg["edition_id"] = agg["comp_id"] + "_" + agg["season_label"].str.replace("/", "_", regex=False)

    cols = ["comp_id", "season_label", "club_name", "played", "won", "drawn", "lost", "gf", "ga", "gd", "year_start", "points", "pos", "edition_id"]
    agg = agg[cols].reset_index(drop=True)
    agg.to_parquet(std_path, index=False)

    check = pd.read_parquet(std_path)
    print(f"  [SAVED] season_standings_day1.parquet: {len(existing):,} -> {len(check):,} rows | comps={check['comp_id'].nunique()} | yrs={check['year_start'].min()}..{check['year_start'].max()}")
    for c in ["E0", "SP1", "I1", "D1", "F1", "EGY", "SAU"]:
        sub = check[check["comp_id"] == c]
        if not sub.empty:
            print(f"    {c:4s}: seasons={sub['year_start'].nunique():3d} ({sub['year_start'].min()}..{sub['year_start'].max()})")


# ---------------------------------------------------------------------------
# [5/5] BACKFILL season_top_scorers.parquet (LOCAL INTL + 2026/27 + WIKI)
# ---------------------------------------------------------------------------
def build_international_scorers_local() -> pd.DataFrame:
    gs_path = next((d / "goalscorers.csv" for d in INTL_DIRS if (d / "goalscorers.csv").exists()), None)
    rs_path = next((d / "results.csv" for d in INTL_DIRS if (d / "results.csv").exists()), None)
    if not gs_path or not rs_path:
        return pd.DataFrame()

    gs = pd.read_csv(gs_path)
    rs = pd.read_csv(rs_path)
    merged = gs.merge(rs[["date", "home_team", "away_team", "tournament"]], on=["date", "home_team", "away_team"], how="inner")

    tour_map = {
        "FIFA World Cup": "WC",
        "UEFA Euro": "EURO",
        "Copa América": "COPA_AMERICA",
        "African Cup of Nations": "AFCON",
        "AFC Asian Cup": "ASIAN_CUP",
    }
    merged["comp_id"] = merged["tournament"].map(tour_map)
    merged = merged[merged["comp_id"].notna()].copy()
    if "own_goal" in merged.columns:
        merged = merged[merged["own_goal"].astype(str).str.lower() != "true"]

    merged["year_start"] = pd.to_datetime(merged["date"], errors="coerce").dt.year
    merged = merged[merged["year_start"].between(1916, CURRENT_MAX_YEAR_START)].copy()
    merged["year_start"] = merged["year_start"].astype(int)
    merged["is_pen"] = (
        merged["penalty"].astype(str).str.lower().eq("true").astype(int)
        if "penalty" in merged.columns
        else 0
    )

    agg = (
        merged.groupby(["comp_id", "year_start", "scorer", "team"], as_index=False)
        .agg(goals=("scorer", "size"), penalties=("is_pen", "sum"))
    )
    agg = agg.sort_values(["comp_id", "year_start", "goals", "penalties", "scorer"], ascending=[True, True, False, True, True])
    agg["rank"] = agg.groupby(["comp_id", "year_start"]).cumcount() + 1
    top = agg[agg["rank"] <= 5].copy()

    return pd.DataFrame(
        {
            "edition_id": top["comp_id"] + "_" + top["year_start"].astype(str),
            "comp_id": top["comp_id"],
            "season_label": top["year_start"].astype(str),
            "year_start": top["year_start"],
            "rank": top["rank"],
            "player_id": "intl_" + top["scorer"].map(slugify_id),
            "player_name": top["scorer"].map(clean_wiki_text),
            "player_qid": None,
            "espn_athlete_id": None,
            "club_name": top["team"],
            "goals": top["goals"].astype(int),
            "penalties": top["penalties"].astype(int),
            "assists": np.nan,
            "matches": np.nan,
            "minutes": np.nan,
            "direct_headshot_url": None,
            "source": "intl_goalscorers_csv",
            "gender": "men",
        }
    )


def build_2627_scorers_local() -> pd.DataFrame:
    if not OPEN_MATCHDAY_DIR.exists():
        return pd.DataFrame()
    out_frames: list[pd.DataFrame] = []
    for folder, comp_id in OPEN_MATCHDAY_TO_COMP.items():
        pfile = OPEN_MATCHDAY_DIR / folder / "players_2627.csv"
        if not pfile.exists():
            continue
        try:
            d = pd.read_csv(pfile)
            if d.empty or not {"name", "team", "goals"}.issubset(d.columns):
                continue
            d["goals"] = pd.to_numeric(d["goals"], errors="coerce").fillna(0)
            d["assists"] = pd.to_numeric(d["assists"], errors="coerce").fillna(0) if "assists" in d.columns else 0
            d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0) if "minutes" in d.columns else 0
            agg = (
                d.groupby(["name", "team"], as_index=False)
                .agg(goals=("goals", "sum"), assists=("assists", "sum"), minutes=("minutes", "sum"), matches=("name", "size"))
            )
            agg = agg[agg["goals"] > 0].sort_values(["goals", "assists", "minutes"], ascending=[False, False, True]).head(10).reset_index(drop=True)
            if agg.empty:
                continue
            agg["rank"] = agg.index + 1
            out_frames.append(
                pd.DataFrame(
                    {
                        "edition_id": f"{comp_id}_2026_27",
                        "comp_id": comp_id,
                        "season_label": "2026/27",
                        "year_start": 2026,
                        "rank": agg["rank"],
                        "player_id": "omd_" + agg["name"].map(slugify_id),
                        "player_name": agg["name"].map(clean_wiki_text),
                        "player_qid": None,
                        "espn_athlete_id": None,
                        "club_name": agg["team"],
                        "goals": agg["goals"].astype(int),
                        "penalties": np.nan,
                        "assists": agg["assists"].astype(int),
                        "matches": agg["matches"].astype(int),
                        "minutes": agg["minutes"].astype(int),
                        "direct_headshot_url": None,
                        "source": "open_matchday_2627",
                        "gender": "men",
                    }
                )
            )
        except Exception:
            continue
    return pd.concat(out_frames, ignore_index=True) if out_frames else pd.DataFrame()


WIKI_TOP_SCORERS_URLS = {
    "SP1": "https://en.wikipedia.org/wiki/Pichichi_Trophy",
    "I1": "https://en.wikipedia.org/wiki/Capocannoniere",
    "F1": "https://en.wikipedia.org/wiki/List_of_Ligue_1_top_scorers",
    "N1": "https://en.wikipedia.org/wiki/List_of_Eredivisie_top_scorers",
    "P1": "https://en.wikipedia.org/wiki/Bola_de_Prata_(Portugal)",
    "EGY": "https://en.wikipedia.org/wiki/Egyptian_Premier_League#Top_scorers",
    "SAU": "https://en.wikipedia.org/wiki/Saudi_Pro_League_Golden_Boot",
}


def scrape_wiki_league_top_scorers() -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for comp_id, url in WIKI_TOP_SCORERS_URLS.items():
        tables = read_wiki_tables(url)
        added_comp = 0
        for tbl in tables:
            cols = [clean_wiki_text(c).lower() for c in tbl.columns]
            if not any("season" in c or "year" in c for c in cols):
                continue
            if not any("player" in c or "name" in c for c in cols):
                continue
            if not any("goal" in c for c in cols):
                continue
            s_i = next(i for i, c in enumerate(cols) if "season" in c or "year" in c)
            p_i = next(i for i, c in enumerate(cols) if "player" in c or "name" in c)
            g_i = next(i for i, c in enumerate(cols) if "goal" in c)
            c_i = next((i for i, c in enumerate(cols) if "club" in c or "team" in c), -1)
            for _, r in tbl.iterrows():
                vals = [clean_wiki_text(x) for x in r.values]
                ys = parse_year_start(vals[s_i]) if s_i < len(vals) else None
                if not ys or ys < 1920 or ys > CURRENT_MAX_YEAR_START:
                    continue
                player = vals[p_i] if p_i < len(vals) else ""
                m_g = re.search(r"\d+", vals[g_i]) if g_i < len(vals) else None
                if not player or not m_g:
                    continue
                goals = int(m_g.group(0))
                if goals <= 0 or goals > 90:
                    continue
                lbl = season_from_year(ys, True)
                rows.append(
                    {
                        "edition_id": f"{comp_id}_{lbl.replace('/', '_')}",
                        "comp_id": comp_id,
                        "season_label": lbl,
                        "year_start": ys,
                        "rank": 1,
                        "player_id": f"wiki_{slugify_id(player)}",
                        "player_name": player,
                        "player_qid": None,
                        "espn_athlete_id": None,
                        "club_name": vals[c_i] if 0 <= c_i < len(vals) else None,
                        "goals": goals,
                        "penalties": np.nan,
                        "assists": np.nan,
                        "matches": np.nan,
                        "minutes": np.nan,
                        "direct_headshot_url": None,
                        "source": "wikipedia_stage2",
                        "gender": "men",
                    }
                )
                added_comp += 1
        print(f"  [WIKI SCORERS] {comp_id:4s}: parsed {added_comp:3d} historical rows")
    return pd.DataFrame(rows)


def backfill_top_scorers() -> None:
    print("\n=== [5/5] BACKFILLING season_top_scorers.parquet ===")
    sc_path = GOLD_HISTORY / "season_top_scorers.parquet"
    base = pd.read_parquet(sc_path)
    before_n = len(base)

    intl_df = build_international_scorers_local()
    live_df = build_2627_scorers_local()
    wiki_df = scrape_wiki_league_top_scorers()
    print(f"  [LOCAL INTL ] {len(intl_df):,} rows | [LOCAL 26/27] {len(live_df):,} rows | [WIKI LEAGUES] {len(wiki_df):,} rows")

    combined = pd.concat([base, live_df, intl_df, wiki_df], ignore_index=True)
    combined["year_start"] = pd.to_numeric(combined["year_start"], errors="coerce")
    combined = combined[combined["year_start"].between(1916, CURRENT_MAX_YEAR_START)].copy()
    combined["year_start"] = combined["year_start"].astype(int)
    combined["player_name"] = combined["player_name"].map(clean_wiki_text)
    combined = combined[combined["player_name"].ne("")].copy()

    combined["_prio"] = (
        combined["direct_headshot_url"].notna().astype(int) * 4
        + combined["player_qid"].notna().astype(int) * 3
        + combined["espn_athlete_id"].notna().astype(int) * 2
        + (combined["source"] == "open_matchday_2627").astype(int) * 3
        + combined["assists"].notna().astype(int)
    )
    combined["_pkey"] = combined["player_name"].map(slugify_id)
    combined = (
        combined.sort_values(["comp_id", "year_start", "rank", "_prio"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["comp_id", "year_start", "_pkey"], keep="first")
        .drop(columns=["_prio", "_pkey"])
        .reset_index(drop=True)
    )
    combined.to_parquet(sc_path, index=False)

    check = pd.read_parquet(sc_path)
    print(f"  [SAVED] season_top_scorers.parquet: {before_n:,} -> {len(check):,} rows | comps={check['comp_id'].nunique()}")
    summary = check.groupby("comp_id")["year_start"].agg(["count", "nunique", "min", "max"]).reset_index()
    print(summary.to_string(index=False))


def main() -> None:
    backup_gold_files()
    unify_awards()
    df_local_2627 = sync_live_fused()
    clean_season_editions()
    rebuild_full_standings(df_local_2627)
    backfill_top_scorers()
    print("\n=== STAGE 2 COMPLETE — ALL GOLD TABLES DISK-VERIFIED ===")


if __name__ == "__main__":
    main()
