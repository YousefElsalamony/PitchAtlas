"""PitchAtlas — Stage 3 Master Finalizer (Data + Live + Frontend + Full Verification)."""
from __future__ import annotations

import gzip
import io
import json
import math
import re
import shutil
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
GOLD_HISTORY = ROOT / "artifacts" / "gold" / "history"
GOLD_LIVE = ROOT / "artifacts" / "gold" / "live"
LIVE_JSON_LEGACY = ROOT / "frontend" / "public" / "data" / "live_tables_2026_27.json"
ARCHIVE_TSX = ROOT / "frontend" / "src" / "app" / "archive" / "page.tsx"

CURRENT_MAX_YEAR = 2026

HEADERS_ESPN = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Encoding": "gzip",
}
HEADERS_WIKI = {
    "User-Agent": "PitchAtlasAcademic/3.0 (ZewailCity Research; Python urllib)",
    "Accept": "text/html,application/json,*/*;q=0.8",
    "Accept-Encoding": "gzip",
}

CANONICAL_AWARD_META: dict[str, tuple[str, str]] = {
    "BALLON_DOR": ("Ballon d'Or", "men"),
    "EUROPEAN_GOLDEN_SHOE": ("European Golden Shoe", "men"),
    "FIFA_BEST_MEN": ("The Best FIFA Men's Player", "men"),
    "FIFA_BALLON_DOR": ("FIFA Ballon d'Or", "men"),
    "FIFA_WORLD_PLAYER": ("FIFA World Player of the Year", "men"),
    "UEFA_MEN_POTY": ("UEFA Men's Player of the Year", "men"),
    "PUSKAS": ("FIFA Puskás Award", "men"),
    "CAF_POTY": ("African Footballer of the Year", "men"),
    "AFC_POTY": ("Asian Footballer of the Year", "men"),
    "KOPA": ("Kopa Trophy", "men"),
    "YASHIN": ("Yashin Trophy", "men"),
    "BALLON_DOR_FEMININ": ("Ballon d'Or Féminin", "women"),
    "FIFA_BEST_WOMEN": ("The Best FIFA Women's Player", "women"),
    "FIFA_WOMEN_POTY": ("FIFA Women's World Player of the Year", "women"),
    "UEFA_WOMEN_POTY": ("UEFA Women's Player of the Year", "women"),
}

ESPN_LEAGUES = {
    "E0": "eng.1",
    "SP1": "esp.1",
    "I1": "ita.1",
    "D1": "ger.1",
    "F1": "fra.1",
    "UCL": "uefa.champions",
    "EGY": "egy.1",
    "SAU": "ksa.1",
}


def http_get(url: str, headers: dict[str, str], timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers)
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


def safe_concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    valid = [f.dropna(axis=1, how="all") for f in frames if f is not None and not f.empty]
    if not valid:
        return pd.DataFrame()
    return pd.concat(valid, ignore_index=True)


def clean_text(val: Any) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return ""
    s = str(val)
    if s.lower() == "nan":
        return ""
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s*\(\d+\)\s*", " ", s)
    s = re.sub(r"[†‡*#]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def flat_col(c: Any) -> str:
    if isinstance(c, tuple):
        s = " ".join(str(x) for x in c if "unnamed" not in str(x).lower())
    else:
        s = str(c)
    s = re.sub(r"\[[^\]]*\]", "", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def slugify_nfkd(text: Any) -> str:
    s = clean_text(text)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "unknown"


def last_token(text: Any) -> str:
    toks = [t for t in slugify_nfkd(text).split("_") if t]
    return toks[-1] if toks else ""


def parse_year(label: Any) -> int | None:
    if label is None or (isinstance(label, float) and math.isnan(label)):
        return None
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(label))
    return int(m.group(1)) if m else None


def wiki_search_urls(query: str, limit: int = 3) -> list[str]:
    q = urllib.parse.quote(query)
    url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={q}&limit={limit}&namespace=0&format=json"
    code, raw = http_get(url, HEADERS_WIKI, timeout=15)
    if code != 200:
        return []
    try:
        arr = json.loads(raw.decode("utf-8", errors="replace"))
        return [u for u in (arr[3] if len(arr) > 3 else []) if isinstance(u, str)]
    except Exception:
        return []


def read_wiki_tables(url: str) -> list[pd.DataFrame]:
    code, raw = http_get(url, HEADERS_WIKI, timeout=22)
    if code != 200:
        return []
    try:
        return pd.read_html(io.StringIO(raw.decode("utf-8", errors="replace")))
    except Exception:
        return []


def backup_gold() -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = ROOT / f"_stage3_gold_backup_{ts}"
    bdir.mkdir(parents=True, exist_ok=True)
    for p in GOLD_HISTORY.glob("*.parquet"):
        shutil.copy2(p, bdir / p.name)
    print(f"[BACKUP] Gold snapshot -> {bdir.name}")
    return bdir


def scrape_award_table(award_id: str, urls: list[str], min_year: int, max_rank: int = 3) -> list[dict[str, Any]]:
    aname, gender = CANONICAL_AWARD_META[award_id]
    rows: list[dict[str, Any]] = []
    for url in urls:
        tables = read_wiki_tables(url)
        found_url = 0
        for tbl in tables:
            cols = [flat_col(c) for c in tbl.columns]
            yr_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["year", "edition", "season"])), -1)
            pl_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["player", "winner", "recipient", "name"])), -1)
            rk_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["rank", "place", "pos"])), -1)
            cl_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["club", "team"])), -1)
            nt_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["country", "nation", "nationality"])), -1)
            pt_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["point", "vote"])), -1)

            first_i = next((i for i, c in enumerate(cols) if c in {"1st", "first", "winner", "1st place"} or "winner" in c), -1)
            second_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["2nd", "second", "runner"])), -1)
            third_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["3rd", "third"])), -1)

            if yr_i >= 0 and first_i >= 0 and second_i >= 0 and pl_i < 0:
                for _, r in tbl.iterrows():
                    vals = [clean_text(x) for x in r.values]
                    yr = parse_year(vals[yr_i]) if yr_i < len(vals) else None
                    if not (yr and min_year <= yr <= CURRENT_MAX_YEAR):
                        continue
                    for rank_num, ci in [(1, first_i), (2, second_i), (3, third_i)]:
                        if ci < 0 or ci >= len(vals) or rank_num > max_rank:
                            continue
                        raw_p = vals[ci]
                        if not raw_p or raw_p.lower() in {"not awarded", "cancelled", "canceled", "—", "-", "n/a", "tbd"}:
                            continue
                        m_club = re.search(r"\(([^)]+)\)", raw_p)
                        club = clean_text(m_club.group(1)) if m_club else None
                        player = clean_text(re.sub(r"\([^)]*\)", "", raw_p))
                        if not player or re.match(r"^\d+$", player):
                            continue
                        rows.append({
                            "award_id": award_id,
                            "award_name": aname,
                            "year": yr,
                            "season_label": f"{yr - 1}/{str(yr)[-2:]}",
                            "rank": rank_num,
                            "player_id": f"wiki_{slugify_nfkd(player)}",
                            "player_name": player,
                            "player_qid": None,
                            "club_name": club,
                            "nationality": None,
                            "points": None,
                            "source": "wikipedia_stage3",
                            "gender": gender,
                        })
                        found_url += 1
                if found_url >= 5:
                    break
                continue

            if yr_i < 0 or pl_i < 0:
                continue
            last_yr = None
            yr_seen: dict[int, int] = {}
            for _, r in tbl.iterrows():
                vals = [clean_text(x) for x in r.values]
                if max(yr_i, pl_i) >= len(vals):
                    continue
                yr = parse_year(vals[yr_i])
                if yr and min_year <= yr <= CURRENT_MAX_YEAR:
                    last_yr = yr
                elif last_yr is not None and rk_i >= 0:
                    yr = last_yr
                else:
                    continue
                player = clean_text(re.sub(r"\([^)]*\)", "", vals[pl_i]))
                if not player or player.lower() in {"player", "winner", "not awarded", "cancelled", "canceled", "—", "-", "n/a", "tbd"} or re.match(r"^\d+$", player):
                    continue
                if rk_i >= 0 and rk_i < len(vals):
                    m_rk = re.search(r"\d+", vals[rk_i])
                    rank_num = int(m_rk.group(0)) if m_rk else (yr_seen.get(yr, 0) + 1)
                else:
                    rank_num = 1
                if rank_num > max_rank:
                    continue
                yr_seen[yr] = yr_seen.get(yr, 0) + 1
                pts = None
                if pt_i >= 0 and pt_i < len(vals):
                    m_pt = re.search(r"\d+(?:\.\d+)?", vals[pt_i])
                    if m_pt:
                        pts = float(m_pt.group(0))
                rows.append({
                    "award_id": award_id,
                    "award_name": aname,
                    "year": yr,
                    "season_label": f"{yr - 1}/{str(yr)[-2:]}",
                    "rank": rank_num,
                    "player_id": f"wiki_{slugify_nfkd(player)}",
                    "player_name": player,
                    "player_qid": None,
                    "club_name": vals[cl_i] if 0 <= cl_i < len(vals) and vals[cl_i] else None,
                    "nationality": vals[nt_i] if 0 <= nt_i < len(vals) and vals[nt_i] else None,
                    "points": pts,
                    "source": "wikipedia_stage3",
                    "gender": gender,
                })
                found_url += 1
        if found_url >= 5:
            print(f"  [AWARD SCRAPE] {award_id:10s} <- {url.split('/wiki/')[-1]} ({found_url} rows)")
            break
    return rows


def finalize_awards() -> None:
    print("\n=== [1/6] FINALIZING awards_history.parquet (15 CANONICAL AWARDS) ===")
    path = GOLD_HISTORY / "awards_history.parquet"
    df = pd.read_parquet(path)
    before_n = len(df)

    missing_specs = [
        ("CAF_POTY", ["https://en.wikipedia.org/wiki/African_Footballer_of_the_Year"], 1970, 3),
        ("AFC_POTY", ["https://en.wikipedia.org/wiki/Asian_Footballer_of_the_Year", "https://en.wikipedia.org/wiki/AFC_Annual_Awards"], 1984, 3),
        ("KOPA", ["https://en.wikipedia.org/wiki/Kopa_Trophy"], 2018, 3),
        ("YASHIN", ["https://en.wikipedia.org/wiki/Yashin_Trophy"], 2019, 3),
    ]
    extra_rows: list[dict[str, Any]] = []
    for aid, urls, min_y, max_rk in missing_specs:
        got = scrape_award_table(aid, urls, min_y, max_rk)
        if not got:
            alt_urls = wiki_search_urls(CANONICAL_AWARD_META[aid][0], limit=3)
            got = scrape_award_table(aid, [u for u in alt_urls if u not in urls], min_y, max_rk)
        extra_rows.extend(got)

    if extra_rows:
        df = safe_concat([df, pd.DataFrame(extra_rows)])

    df["award_id"] = df["award_id"].astype(str).str.strip().str.upper().replace({"GOLDEN_SHOE": "EUROPEAN_GOLDEN_SHOE"})
    df["year"] = pd.to_numeric(df["year"], errors="coerce")
    df = df[df["year"].between(1950, CURRENT_MAX_YEAR)].copy()
    df["year"] = df["year"].astype(int)

    for aid, (aname, gender) in CANONICAL_AWARD_META.items():
        mask = df["award_id"] == aid
        df.loc[mask, "award_name"] = aname
        df.loc[mask, "gender"] = gender

    df["player_name"] = df["player_name"].map(clean_text)
    df = df[df["player_name"].ne("")].copy()
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce").fillna(1).astype(int)
    df["season_label"] = df["season_label"].fillna(df["year"].map(lambda y: f"{int(y)-1}/{str(int(y))[-2:]}"))

    df["_rich"] = (
        df["player_qid"].notna().astype(int) * 4
        + df["points"].notna().astype(int) * 2
        + df["club_name"].notna().astype(int)
        + df["nationality"].notna().astype(int)
    )
    df["_pkey"] = df["player_name"].map(slugify_nfkd)
    df = (
        df.sort_values(["award_id", "year", "rank", "_rich"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["award_id", "year", "rank", "_pkey"], keep="first")
        .drop(columns=["_rich", "_pkey"])
        .reset_index(drop=True)
    )

    cols = ["award_id", "award_name", "year", "season_label", "rank", "player_id", "player_name", "player_qid", "club_name", "nationality", "points", "source", "gender"]
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df = df[cols]
    df.to_parquet(path, index=False)

    chk = pd.read_parquet(path)
    summary = chk.groupby(["gender", "award_id", "award_name"])["year"].agg(["count", "nunique", "min", "max"]).reset_index()
    print(f"  [SAVED] awards_history.parquet: {before_n} -> {len(chk)} rows | unique award_ids={chk['award_id'].nunique()} | unique (id,name)={len(summary)}")
    print(summary.to_string(index=False))


def scrape_scorers_generic(comp_id: str, urls: list[str], min_year: int = 1920, split_season: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for url in urls:
        tables = read_wiki_tables(url)
        found = 0
        for tbl in tables:
            cols = [flat_col(c) for c in tbl.columns]
            s_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["season", "year", "edition"])), -1)
            p_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["player", "scorer", "topscorer", "name", "winner"])), -1)
            g_i = next((i for i, c in enumerate(cols) if "goal" in c), -1)
            c_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["club", "team"])), -1)
            if s_i < 0 or p_i < 0 or g_i < 0:
                continue
            last_ys = None
            for _, r in tbl.iterrows():
                vals = [clean_text(x) for x in r.values]
                if max(s_i, p_i, g_i) >= len(vals):
                    continue
                ys = parse_year(vals[s_i])
                if ys and min_year <= ys <= CURRENT_MAX_YEAR:
                    last_ys = ys
                elif last_ys is not None and not vals[s_i]:
                    ys = last_ys
                else:
                    continue
                player = clean_text(re.sub(r"\([^)]*\)", "", vals[p_i]))
                if not player or player.lower() in {"player", "scorer", "top scorer", "—", "-", "not held", "cancelled", "canceled"} or re.match(r"^\d+$", player):
                    continue
                m_g = re.search(r"\d+", vals[g_i])
                if not m_g:
                    continue
                goals = int(m_g.group(0))
                if not (4 <= goals <= 90):
                    continue
                lbl = f"{ys}/{str(ys + 1)[-2:]}" if split_season else str(ys)
                rows.append({
                    "edition_id": f"{comp_id}_{lbl.replace('/', '_')}",
                    "comp_id": comp_id,
                    "season_label": lbl,
                    "year_start": ys,
                    "rank": 1,
                    "player_id": f"wiki_{slugify_nfkd(player)}",
                    "player_name": player,
                    "player_qid": None,
                    "espn_athlete_id": None,
                    "club_name": vals[c_i] if 0 <= c_i < len(vals) and vals[c_i] else None,
                    "goals": goals,
                    "penalties": np.nan,
                    "assists": np.nan,
                    "matches": np.nan,
                    "minutes": np.nan,
                    "direct_headshot_url": None,
                    "source": "wikipedia_stage3",
                    "gender": "men",
                })
                found += 1
        if found >= 8:
            print(f"  [SCORERS WIKI] {comp_id:12s} <- {url.split('/wiki/')[-1]} ({found} rows)")
            break
    return rows


def finalize_top_scorers() -> None:
    print("\n=== [2/6] CLOSING GAPS IN season_top_scorers.parquet ===")
    path = GOLD_HISTORY / "season_top_scorers.parquet"
    base = pd.read_parquet(path)
    before_n = len(base)

    targets = [
        ("E0", ["https://en.wikipedia.org/wiki/List_of_top_English_football_goal_scorers_by_season"], "List of top English football goal scorers by season", 1888, True),
        ("D1", ["https://en.wikipedia.org/wiki/List_of_Bundesliga_top_scorers"], "List of Bundesliga top scorers", 1963, True),
        ("SAU", ["https://en.wikipedia.org/wiki/Saudi_Pro_League_Golden_Boot", "https://en.wikipedia.org/wiki/Saudi_Pro_League"], "Saudi Pro League top scorers", 1976, True),
        ("UEL", ["https://en.wikipedia.org/wiki/UEFA_Europa_League_records_and_statistics", "https://en.wikipedia.org/wiki/List_of_UEFA_Cup_and_Europa_League_top_scorers"], "UEFA Europa League top scorers", 1971, True),
        ("CAF_CL", ["https://en.wikipedia.org/wiki/CAF_Champions_League_records_and_statistics", "https://en.wikipedia.org/wiki/CAF_Champions_League"], "CAF Champions League top scorers", 1964, False),
        ("AFC_CL", ["https://en.wikipedia.org/wiki/AFC_Champions_League_Elite_records_and_statistics", "https://en.wikipedia.org/wiki/AFC_Champions_League_records_and_statistics"], "AFC Champions League top scorers", 2002, False),
        ("LIBERTADORES", ["https://en.wikipedia.org/wiki/Copa_Libertadores_records_and_statistics", "https://en.wikipedia.org/wiki/List_of_Copa_Libertadores_top_scorers"], "List of Copa Libertadores top scorers", 1960, False),
    ]

    extra: list[dict[str, Any]] = []
    for cid, seed_urls, search_q, min_y, split_s in targets:
        got = scrape_scorers_generic(cid, seed_urls, min_y, split_s)
        if len(got) < 8:
            alt = [u for u in wiki_search_urls(search_q, limit=4) if u not in seed_urls]
            got2 = scrape_scorers_generic(cid, alt, min_y, split_s)
            if len(got2) > len(got):
                got = got2
        extra.extend(got)

    combined = safe_concat([base, pd.DataFrame(extra)] if extra else [base])
    combined["year_start"] = pd.to_numeric(combined["year_start"], errors="coerce")
    combined = combined[combined["year_start"].between(1888, CURRENT_MAX_YEAR)].copy()
    combined["year_start"] = combined["year_start"].astype(int)
    combined["player_name"] = combined["player_name"].map(clean_text)
    combined = combined[combined["player_name"].ne("")].copy()
    combined["goals"] = pd.to_numeric(combined["goals"], errors="coerce").fillna(0)
    combined = combined[combined["goals"] > 0].copy()

    combined["_prio"] = (
        combined["direct_headshot_url"].notna().astype(int) * 4
        + combined["player_qid"].notna().astype(int) * 3
        + combined["espn_athlete_id"].notna().astype(int) * 2
        + (combined["source"] == "open_matchday_2627").astype(int) * 3
        + combined["assists"].notna().astype(int)
    )
    combined["_pkey"] = combined["player_name"].map(slugify_nfkd)
    combined = (
        combined.sort_values(["comp_id", "year_start", "goals", "_prio"], ascending=[True, True, False, False])
        .drop_duplicates(subset=["comp_id", "year_start", "_pkey"], keep="first")
        .reset_index(drop=True)
    )

    combined["_club_n"] = combined["club_name"].map(slugify_nfkd)
    combined["_last_n"] = combined["player_name"].map(last_token)
    drop_idx: set[int] = set()
    for _, grp in combined.groupby(["comp_id", "year_start", "_club_n", "goals", "_last_n"]):
        if len(grp) > 1 and grp["source"].nunique() > 1 and grp["_club_n"].iloc[0] != "unknown":
            ordered = grp.sort_values(["_prio", "player_name"], ascending=[False, True])
            drop_idx.update(ordered.index[1:].tolist())
    if drop_idx:
        combined = combined.drop(index=list(drop_idx))

    combined = combined.sort_values(["comp_id", "year_start", "goals", "_prio", "player_name"], ascending=[True, True, False, False, True]).reset_index(drop=True)
    combined["rank"] = combined.groupby(["comp_id", "year_start"]).cumcount() + 1
    combined = combined.drop(columns=["_prio", "_pkey", "_club_n", "_last_n"], errors="ignore")

    combined.to_parquet(path, index=False)
    chk = pd.read_parquet(path)
    print(f"  [SAVED] season_top_scorers.parquet: {before_n:,} -> {len(chk):,} rows | comps={chk['comp_id'].nunique()}")
    for c in ["E0", "SP1", "I1", "D1", "F1", "N1", "P1", "EGY", "SAU", "UCL", "UEL", "CAF_CL", "AFC_CL", "LIBERTADORES"]:
        sub = chk[chk["comp_id"] == c]
        if not sub.empty:
            print(f"    {c:12s}: rows={len(sub):3d} | seasons={sub['year_start'].nunique():3d} ({sub['year_start'].min()}..{sub['year_start'].max()})")


def finalize_editions_and_roster() -> None:
    print("\n=== [3/6] SYNCING season_editions.parquet & player_season_roster.parquet ===")
    ed_path = GOLD_HISTORY / "season_editions.parquet"
    std_path = GOLD_HISTORY / "season_standings_day1.parquet"
    sc_path = GOLD_HISTORY / "season_top_scorers.parquet"
    reg_path = GOLD_HISTORY / "competitions_registry.parquet"
    roster_path = GOLD_HISTORY / "player_season_roster.parquet"

    ed = pd.read_parquet(ed_path)
    std = pd.read_parquet(std_path)
    sc = pd.read_parquet(sc_path)
    reg = pd.read_parquet(reg_path) if reg_path.exists() else pd.DataFrame()
    before_ed = len(ed)

    champs: dict[tuple[str, int], tuple[str, str]] = {}
    if not std.empty:
        pos1 = std[(std["pos"] == 1) & (std["year_start"] < CURRENT_MAX_YEAR)]
        for _, r in pos1.iterrows():
            champs[(str(r["comp_id"]).upper(), int(r["year_start"]))] = (str(r["club_name"]), str(r["season_label"]))

    ed["comp_id"] = ed["comp_id"].astype(str).str.upper()
    ed["year_start"] = pd.to_numeric(ed["year_start"], errors="coerce")
    ed = ed[ed["year_start"].between(1888, CURRENT_MAX_YEAR)].copy()
    ed["year_start"] = ed["year_start"].astype(int)

    filled_champs = 0
    for idx, r in ed.iterrows():
        cname = r.get("champion_name")
        if cname is None or (isinstance(cname, float) and math.isnan(cname)) or str(cname).strip() == "":
            hit = champs.get((r["comp_id"], int(r["year_start"])))
            if hit:
                ed.at[idx, "champion_name"] = hit[0]
                filled_champs += 1

    existing_keys = set(zip(ed["comp_id"], ed["year_start"]))
    comp_name_map = dict(zip(reg["comp_id"].astype(str).str.upper(), reg["name"])) if not reg.empty else {}
    new_rows: list[dict[str, Any]] = []

    for src_df, src_tag in [(std, "standings_stage3"), (sc, "scorers_stage3")]:
        if src_df.empty:
            continue
        pairs = src_df[["comp_id", "year_start", "season_label"]].drop_duplicates(subset=["comp_id", "year_start"])
        for _, r in pairs.iterrows():
            cid = str(r["comp_id"]).upper()
            ys = int(r["year_start"])
            if ys > CURRENT_MAX_YEAR or (cid, ys) in existing_keys:
                continue
            lbl = str(r["season_label"])
            ch_hit = champs.get((cid, ys))
            new_rows.append({
                "edition_id": f"{cid}_{lbl.replace('/', '_')}",
                "comp_id": cid,
                "comp_name": comp_name_map.get(cid, cid),
                "edition_qid": None,
                "season_label": lbl,
                "year_start": ys,
                "year_end": ys + 1 if "/" in lbl else ys,
                "champion_name": ch_hit[0] if ch_hit else None,
                "source": src_tag,
            })
            existing_keys.add((cid, ys))

    if new_rows:
        ed = safe_concat([ed, pd.DataFrame(new_rows)])

    ed = (
        ed.sort_values(["comp_id", "year_start"])
        .drop_duplicates(subset=["comp_id", "year_start"], keep="first")
        .reset_index(drop=True)
    )
    ed.to_parquet(ed_path, index=False)
    print(f"  [SAVED] season_editions.parquet: {before_ed} -> {len(ed)} rows | comps={ed['comp_id'].nunique()} | champs_filled={filled_champs} | new_editions={len(new_rows)}")

    if roster_path.exists():
        ros = pd.read_parquet(roster_path)
        before_r = len(ros)
        if "year_start" in ros.columns:
            ros["year_start"] = pd.to_numeric(ros["year_start"], errors="coerce")
            ros = ros[ros["year_start"].isna() | (ros["year_start"] <= CURRENT_MAX_YEAR)].copy()
        if len(ros) != before_r:
            ros.to_parquet(roster_path, index=False)
        print(f"  [CHECK] player_season_roster.parquet: {before_r} -> {len(ros)} rows (clean)")


def sync_live_and_mirror_json() -> None:
    print("\n=== [4/6] REFRESHING LIVE 2026/27 & MIRRORING STATIC FALLBACK JSON ===")
    GOLD_LIVE.mkdir(parents=True, exist_ok=True)
    ev_path = GOLD_LIVE / "live_events_2627.parquet"
    std_path = GOLD_LIVE / "live_standings_2627.parquet"
    existing_ev = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
    existing_std = pd.read_parquet(std_path) if std_path.exists() else pd.DataFrame()

    all_ev: list[dict[str, Any]] = []
    all_std_frames: list[pd.DataFrame] = []

    for cid, slug in ESPN_LEAGUES.items():
        got_ev: list[dict[str, Any]] = []
        sc, raw = http_get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard", HEADERS_ESPN)
        if sc == 200:
            try:
                sb = json.loads(raw.decode("utf-8", errors="replace"))
                for ev in sb.get("events", []):
                    comp = (ev.get("competitions") or [{}])[0]
                    comps = comp.get("competitors") or []
                    home = next((c for c in comps if c.get("homeAway") == "home"), {})
                    away = next((c for c in comps if c.get("homeAway") == "away"), {})
                    got_ev.append({
                        "comp_id": cid,
                        "event_id": ev.get("id"),
                        "date": ev.get("date"),
                        "status": (ev.get("status") or {}).get("type", {}).get("name"),
                        "home_team": (home.get("team") or {}).get("displayName"),
                        "away_team": (away.get("team") or {}).get("displayName"),
                        "home_score": home.get("score"),
                        "away_score": away.get("score"),
                        "source": "espn_live",
                    })
            except Exception:
                pass
        if got_ev:
            all_ev.extend(got_ev)
        elif not existing_ev.empty:
            all_ev.extend(existing_ev[existing_ev["comp_id"] == cid].to_dict("records"))

        got_std: list[dict[str, Any]] = []
        tc, raw_s = http_get(f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings", HEADERS_ESPN)
        if tc == 200:
            try:
                st = json.loads(raw_s.decode("utf-8", errors="replace"))
                for grp in (st.get("children") or [st]):
                    gname = grp.get("name") or ""
                    for idx, entry in enumerate((grp.get("standings") or {}).get("entries") or [], start=1):
                        stats = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
                        got_std.append({
                            "comp_id": cid,
                            "season_label": "2026/27",
                            "group_name": gname,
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
                            "source": "espn_live_v2",
                        })
            except Exception:
                pass
        if got_std:
            df_s = pd.DataFrame(got_std)
            all_std_frames.append(df_s)
            df_s.to_parquet(GOLD_LIVE / f"standings_{cid}.parquet", index=False)
        elif not existing_std.empty:
            sub_s = existing_std[existing_std["comp_id"] == cid]
            if not sub_s.empty:
                all_std_frames.append(sub_s)

        print(f"  [LIVE] {cid:4s} ({slug:14s}) | ev={len(got_ev):2d} | std={len(got_std):2d}")

    if all_ev:
        pd.DataFrame(all_ev).to_parquet(ev_path, index=False)
    if all_std_frames:
        df_all_std = safe_concat(all_std_frames)
        df_all_std.to_parquet(std_path, index=False)

        if LIVE_JSON_LEGACY.parent.exists():
            payload = {"generated_at": datetime.now(timezone.utc).isoformat(), "competitions": {}}
            if LIVE_JSON_LEGACY.exists():
                try:
                    payload = json.loads(LIVE_JSON_LEGACY.read_text(encoding="utf-8"))
                except Exception:
                    pass
            comps_dict = payload.setdefault("competitions", {})
            for cid, g in df_all_std.groupby("comp_id"):
                g = g.sort_values("pos", ascending=True)
                rows_json = []
                for idx, r in enumerate(g.to_dict(orient="records"), start=1):
                    gf = int(r.get("gf") or 0)
                    ga = int(r.get("ga") or 0)
                    gd_v = r.get("gd")
                    gd = int(gd_v) if gd_v is not None and not pd.isna(gd_v) else (gf - ga)
                    gname = r.get("group_name")
                    rows_json.append({
                        "pos": int(r.get("pos") or idx),
                        "team": str(r.get("club_name") or ""),
                        "club_name": str(r.get("club_name") or ""),
                        "played": int(r.get("played") or 0),
                        "won": int(r.get("won") or 0),
                        "drawn": int(r.get("drawn") or 0),
                        "lost": int(r.get("lost") or 0),
                        "gf": gf,
                        "ga": ga,
                        "gd": gd,
                        "points": int(r.get("points") or 0),
                        "group": "" if (gname is None or pd.isna(gname)) else str(gname),
                    })
                prev = comps_dict.get(cid, {})
                comps_dict[cid] = {
                    "name": prev.get("name") or cid,
                    "n_rows": len(rows_json),
                    "source": "gold_live_synced",
                    "rows": rows_json,
                }
            payload["generated_at"] = datetime.now(timezone.utc).isoformat()
            LIVE_JSON_LEGACY.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            print(f"  [MIRRORED] {LIVE_JSON_LEGACY.relative_to(ROOT)} ({len(comps_dict)} competitions)")


def sync_frontend_awards_list() -> None:
    print("\n=== [5/6] SYNCING AWARDS_LIST IN frontend/src/app/archive/page.tsx ===")
    if not ARCHIVE_TSX.exists():
        print("  [SKIP] archive/page.tsx not found")
        return
    aw = pd.read_parquet(GOLD_HISTORY / "awards_history.parquet")
    avail = {}
    for aid, g in aw.groupby("award_id"):
        yrs = pd.to_numeric(g["year"], errors="coerce").dropna()
        avail[str(aid)] = (int(yrs.min()), int(yrs.max()), len(g))

    ordered_ids = [
        "BALLON_DOR",
        "EUROPEAN_GOLDEN_SHOE",
        "FIFA_THE_BEST",
        "UEFA_MEN_POTY",
        "PUSKAS",
        "CAF_POTY",
        "AFC_POTY",
        "KOPA",
        "YASHIN",
        "BALLON_DOR_FEMININ",
        "FIFA_BEST_WOMEN",
        "FIFA_WOMEN_POTY",
        "UEFA_WOMEN_POTY",
    ]
    label_map = {
        "BALLON_DOR": "Ballon d'Or",
        "EUROPEAN_GOLDEN_SHOE": "European Golden Shoe",
        "FIFA_THE_BEST": "FIFA World / The Best",
        "UEFA_MEN_POTY": "UEFA Men's POTY",
        "PUSKAS": "FIFA Puskás Award",
        "CAF_POTY": "African Player of the Year",
        "AFC_POTY": "Asian Player of the Year",
        "KOPA": "Kopa Trophy",
        "YASHIN": "Yashin Trophy",
        "BALLON_DOR_FEMININ": "Ballon d'Or Féminin",
        "FIFA_BEST_WOMEN": "The Best FIFA Women",
        "FIFA_WOMEN_POTY": "FIFA Women's World Player",
        "UEFA_WOMEN_POTY": "UEFA Women's POTY",
    }

    lines = ["const AWARDS_LIST = ["]
    kept_ids = []
    for aid in ordered_ids:
        if aid == "FIFA_THE_BEST":
            parts = [k for k in ("FIFA_BEST_MEN", "FIFA_WORLD_PLAYER", "FIFA_BALLON_DOR") if k in avail]
            if parts:
                lo = min(avail[k][0] for k in parts)
                hi = max(avail[k][1] for k in parts)
                lines.append(f'  {{ id: "{aid}", label: "{label_map[aid]} ({lo}–{hi})" }},')
                kept_ids.append(aid)
        elif aid in avail and avail[aid][2] > 0:
            lo, hi, _ = avail[aid]
            lines.append(f'  {{ id: "{aid}", label: "{label_map[aid]} ({lo}–{hi})" }},')
            kept_ids.append(aid)
    lines.append("];")
    new_block = "\n".join(lines)

    src = ARCHIVE_TSX.read_text(encoding="utf-8")
    pattern = re.compile(r"const AWARDS_LIST\s*=\s*\[[\s\S]*?\];", re.MULTILINE)
    if not pattern.search(src):
        print("  [WARN] Could not locate AWARDS_LIST in archive/page.tsx")
        return
    ARCHIVE_TSX.write_text(pattern.sub(new_block, src, count=1), encoding="utf-8", newline="\n")
    print(f"  [UPDATED] {ARCHIVE_TSX.relative_to(ROOT)} with {len(kept_ids)} populated awards: {kept_ids}")


def verify_everything() -> None:
    print("\n=== [6/6] FULL END-TO-END VERIFICATION (DISK + FASTAPI) ===")
    import importlib
    import app.history_routes as hr
    importlib.reload(hr)

    summary = hr.compute_history_summary(persist_json=True)
    print("  [SUMMARY]", json.dumps({
        "n_competitions": summary["n_competitions"],
        "n_awards": summary["n_awards"],
        "n_editions": summary["n_editions"],
        "n_standings_rows": summary["n_standings_rows"],
        "n_scorer_rows": summary["n_scorer_rows"],
        "n_award_rows": summary["n_award_rows"],
        "n_live_standings_rows": summary["n_live_standings_rows"],
        "n_live_events": summary["n_live_events"],
        "years": f"{summary['earliest_year']}..{summary['latest_year']}",
    }))

    import app.api as api_mod
    importlib.reload(api_mod)
    from fastapi.testclient import TestClient
    client = TestClient(api_mod.app)

    failures: list[str] = []
    endpoints = [
        ("/health", "core"),
        ("/leagues", "core"),
        ("/expansion/status", "expansion"),
        ("/history/summary", "history"),
        ("/history/competitions", "history"),
        ("/history/awards", "history"),
        ("/history/live/events", "history"),
        ("/history/live/events?comp_id=UCL", "history"),
        ("/history/editions/E0", "history"),
        ("/history/editions/EGY", "history"),
        ("/history/editions/SAU", "history"),
        ("/history/standings/UCL", "history"),
        ("/history/standings/E0", "history"),
        ("/history/standings/EGY", "history"),
        ("/history/standings/SAU", "history"),
        ("/history/scorers/E0", "history"),
        ("/history/scorers/SP1", "history"),
        ("/history/scorers/D1", "history"),
        ("/history/scorers/N1", "history"),
        ("/history/scorers/SAU", "history"),
        ("/history/awards/BALLON_DOR", "award"),
        ("/history/awards/GOLDEN_SHOE", "award"),
        ("/history/awards/EUROPEAN_GOLDEN_SHOE", "award"),
        ("/history/awards/FIFA_THE_BEST", "award"),
        ("/history/awards/UEFA_MEN_POTY", "award"),
        ("/history/awards/PUSKAS", "award"),
        ("/history/awards/CAF_POTY", "award"),
        ("/history/awards/AFC_POTY", "award"),
        ("/history/awards/KOPA", "award"),
        ("/history/awards/YASHIN", "award"),
        ("/history/awards/BALLON_DOR_FEMININ", "award"),
        ("/history/awards/FIFA_BEST_WOMEN", "award"),
        ("/history/awards/UEFA_WOMEN_POTY", "award"),
    ]

    summary_comps = summary["n_competitions"]
    catalog_comps = None
    catalog_awards = None

    for url, kind in endpoints:
        r = client.get(url)
        ok = r.status_code == 200
        try:
            d = r.json()
        except Exception as exc:
            ok = False
            d = f"JSON_ERR: {exc}"
        if url == "/history/competitions" and isinstance(d, list):
            catalog_comps = len(d)
        if url == "/history/awards" and isinstance(d, list):
            catalog_awards = len(d)

        if isinstance(d, list):
            desc = f"list({len(d)})"
            if kind == "award" and len(d) == 0:
                failures.append(f"EMPTY AWARD: {url}")
        elif isinstance(d, dict):
            if "rows" in d:
                desc = f"season={d.get('season_label')} seasons={len(d.get('available_seasons', []))} rows={len(d['rows'])}"
                if len(d["rows"]) == 0:
                    failures.append(f"EMPTY ROWS: {url}")
            elif "events" in d:
                desc = f"events={d.get('count')} comps={len(d.get('competitions', []))}"
            else:
                desc = f"dict({len(d)} keys)"
        else:
            desc = str(d)[:60]

        if not ok:
            failures.append(f"HTTP {r.status_code}: {url}")
        print(f"  [{'OK' if ok else 'FAIL':4s}] HTTP {r.status_code} | {url:36s} -> {desc}")

    if catalog_comps != summary_comps:
        failures.append(f"COMP MISMATCH: summary={summary_comps} vs catalog={catalog_comps}")
    if catalog_awards != summary["n_awards"]:
        failures.append(f"AWARD MISMATCH: summary={summary['n_awards']} vs catalog={catalog_awards}")

    print("\n=== CONSISTENCY CHECK ===")
    print(f"  summary.n_competitions ({summary_comps}) == /history/competitions ({catalog_comps}) -> {'PASS' if catalog_comps == summary_comps else 'FAIL'}")
    print(f"  summary.n_awards ({summary['n_awards']}) == /history/awards ({catalog_awards}) -> {'PASS' if catalog_awards == summary['n_awards'] else 'FAIL'}")

    if failures:
        print(f"\n[ITEMS TO CHECK] ({len(failures)}):")
        for f in failures:
            print("  -", f)
    else:
        print("\n=== ALL 33 ENDPOINTS & CONSISTENCY CHECKS PASSED 100% ===")


def main() -> None:
    backup_gold()
    finalize_awards()
    finalize_top_scorers()
    finalize_editions_and_roster()
    sync_live_and_mirror_json()
    sync_frontend_awards_list()
    verify_everything()
    print("\n=== STAGE 3 MASTER FINALIZATION COMPLETE ===")


if __name__ == "__main__":
    main()