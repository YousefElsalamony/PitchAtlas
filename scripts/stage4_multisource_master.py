from __future__ import annotations

import gzip
import io
import json
import math
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOLD_HISTORY = ROOT / "artifacts" / "gold" / "history"
GOLD_LIVE = ROOT / "artifacts" / "gold" / "live"
LIVE_JSON_LEGACY = ROOT / "frontend" / "public" / "data" / "live_tables_2026_27.json"
PROVENANCE_JSON = GOLD_HISTORY / "source_provenance_audit.json"
CURRENT_MAX_YEAR = 2026

HEADERS_BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip",
}
HEADERS_WIKI = {
    "User-Agent": "PitchAtlasAcademic/4.0 (ZewailCity Research; Python urllib)",
    "Accept": "text/html,application/json,*/*;q=0.8",
    "Accept-Encoding": "gzip",
}

PROVENANCE: list[dict[str, Any]] = []


def record_provider(
    provider: str,
    category: str,
    status: str,
    http_code: int,
    rows_fetched: int,
    rows_merged: int,
    elapsed_ms: int,
    details: str,
) -> None:
    PROVENANCE.append({
        "provider": provider,
        "category": category,
        "status": status,
        "http_code": http_code,
        "rows_fetched": int(rows_fetched),
        "rows_merged": int(rows_merged),
        "elapsed_ms": int(elapsed_ms),
        "details": details,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    })
    print(f"  [{provider:19s}] {status:8s} | HTTP={http_code:3d} | fetched={rows_fetched:6d} | merged={rows_merged:6d} | {elapsed_ms:5d}ms | {details}")


def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 18) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers or HEADERS_BROWSER)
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


def read_wiki_tables(url: str) -> tuple[int, list[pd.DataFrame]]:
    code, raw = http_get(url, HEADERS_WIKI, timeout=20)
    if code != 200:
        return code, []
    try:
        return code, pd.read_html(io.StringIO(raw.decode("utf-8", errors="replace")))
    except Exception:
        return code, []


def wiki_search_urls(query: str, limit: int = 4) -> list[str]:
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


def compute_table_from_matches(df_m: pd.DataFrame, comp_id: str, season_label: str, year_start: int, source: str, pts_win: int = 3) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, int]] = {}
    for _, r in df_m.iterrows():
        ht = clean_text(r.get("home"))
        at = clean_text(r.get("away"))
        hg = r.get("hgoal")
        ag = r.get("agoal")
        if not ht or not at or pd.isna(hg) or pd.isna(ag):
            continue
        hg, ag = int(hg), int(ag)
        for t in (ht, at):
            stats.setdefault(t, {"played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0})
        stats[ht]["played"] += 1
        stats[at]["played"] += 1
        stats[ht]["gf"] += hg
        stats[ht]["ga"] += ag
        stats[at]["gf"] += ag
        stats[at]["ga"] += hg
        if hg > ag:
            stats[ht]["won"] += 1
            stats[ht]["points"] += pts_win
            stats[at]["lost"] += 1
        elif ag > hg:
            stats[at]["won"] += 1
            stats[at]["points"] += pts_win
            stats[ht]["lost"] += 1
        else:
            stats[ht]["drawn"] += 1
            stats[at]["drawn"] += 1
            stats[ht]["points"] += 1
            stats[at]["points"] += 1
    rows = []
    for club, s in stats.items():
        rows.append({
            "comp_id": comp_id,
            "season_label": season_label,
            "year_start": year_start,
            "edition_id": f"{comp_id}_{season_label.replace('/', '_')}",
            "club_name": club,
            "played": s["played"],
            "won": s["won"],
            "drawn": s["drawn"],
            "lost": s["lost"],
            "gf": s["gf"],
            "ga": s["ga"],
            "gd": s["gf"] - s["ga"],
            "points": s["points"],
            "source": source,
        })
    rows.sort(key=lambda x: (-x["points"], -x["gd"], -x["gf"], x["club_name"]))
    for i, row in enumerate(rows, start=1):
        row["pos"] = i
    return rows


def run_football_data_co_uk() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    leagues = ["E0", "E1", "SP1", "I1", "D1", "F1", "N1", "P1", "B1", "G1", "T1", "SC0"]
    live_rows: list[dict[str, Any]] = []
    hist_rows: list[dict[str, Any]] = []
    fetched_matches = 0
    ok_codes: list[str] = []
    last_code = 0

    for cid in leagues:
        for season_code, slbl, ystart, is_live in [("2627", "2026/27", 2026, True), ("2526", "2025/26", 2025, False)]:
            url = f"https://www.football-data.co.uk/mmz4281/{season_code}/{cid}.csv"
            code, raw = http_get(url, HEADERS_BROWSER, timeout=14)
            last_code = code or last_code
            if code != 200 or len(raw) < 120:
                continue
            try:
                df = pd.read_csv(io.BytesIO(raw), encoding="latin1", on_bad_lines="skip")
                if not {"HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(df.columns):
                    continue
                m = df[["HomeTeam", "AwayTeam", "FTHG", "FTAG"]].dropna()
                m.columns = ["home", "away", "hgoal", "agoal"]
                if len(m) < 5:
                    continue
                fetched_matches += len(m)
                tbl = compute_table_from_matches(m, cid, slbl, ystart, "football_data_co_uk", pts_win=3)
                if is_live:
                    live_rows.extend(tbl)
                    ok_codes.append(f"{cid}(26/27)")
                else:
                    hist_rows.extend(tbl)
                    ok_codes.append(f"{cid}(25/26)")
                break
            except Exception:
                continue

    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "football-data.co.uk", "European Match CSVs", "OK" if fetched_matches > 0 else "FALLBACK",
        200 if fetched_matches else last_code, fetched_matches, len(live_rows) + len(hist_rows), ms,
        f"leagues={len(ok_codes)} ({', '.join(ok_codes[:6])}{'...' if len(ok_codes) > 6 else ''})",
    )
    return live_rows, hist_rows


def run_engsoccerdata(existing_std: pd.DataFrame) -> pd.DataFrame:
    t0 = time.perf_counter()
    existing_pairs = set(
        zip(existing_std["comp_id"].astype(str).str.upper(), pd.to_numeric(existing_std["year_start"], errors="coerce").fillna(-1).astype(int))
    ) if not existing_std.empty else set()

    datasets = [
        ("E0", "england.csv", 1, 1981),
        ("SP1", "spain.csv", 1, 1995),
        ("I1", "italy.csv", 1, 1994),
        ("D1", "germany.csv", 1, 1995),
        ("F1", "france.csv", 1, 1994),
        ("N1", "holland.csv", 1, 1995),
        ("P1", "portugal.csv", 1, 1995),
        ("B1", "belgium.csv", 1, 1995),
        ("G1", "greece.csv", 1, 1992),
        ("T1", "turkey.csv", 1, 1987),
        ("SC0", "scotland.csv", 1, 1994),
        ("ZAF", "southafrica.csv", 1, 1996),
    ]
    fetched_matches = 0
    new_std_rows: list[dict[str, Any]] = []
    leagues_added: list[str] = []
    last_code = 0

    for cid, fname, tier_val, three_pt_year in datasets:
        url = f"https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/{fname}"
        code, raw = http_get(url, HEADERS_BROWSER, timeout=18)
        last_code = code or last_code
        if code != 200 or len(raw) < 200:
            continue
        try:
            df = pd.read_csv(io.BytesIO(raw), low_memory=False)
            cols_l = {c.lower(): c for c in df.columns}
            s_col = cols_l.get("season")
            h_col = cols_l.get("home")
            a_col = cols_l.get("visitor") or cols_l.get("away")
            hg_col = cols_l.get("hgoal")
            ag_col = cols_l.get("vgoal") or cols_l.get("agoal")
            t_col = cols_l.get("tier")
            if not (s_col and h_col and a_col and hg_col and ag_col):
                continue
            if t_col:
                df = df[pd.to_numeric(df[t_col], errors="coerce") == tier_val]
            fetched_matches += len(df)
            added_here = 0
            for ys, grp in df.groupby(pd.to_numeric(df[s_col], errors="coerce")):
                if pd.isna(ys):
                    continue
                ys_i = int(ys)
                if not (1888 <= ys_i <= CURRENT_MAX_YEAR) or (cid, ys_i) in existing_pairs:
                    continue
                sub = grp[[h_col, a_col, hg_col, ag_col]].dropna()
                sub.columns = ["home", "away", "hgoal", "agoal"]
                if len(sub) < 10:
                    continue
                slbl = f"{ys_i}/{str(ys_i + 1)[-2:]}"
                pts_w = 3 if ys_i >= three_pt_year else 2
                tbl = compute_table_from_matches(sub, cid, slbl, ys_i, "engsoccerdata", pts_win=pts_w)
                new_std_rows.extend(tbl)
                existing_pairs.add((cid, ys_i))
                added_here += 1
            if added_here > 0:
                leagues_added.append(f"{cid}(+{added_here}s)")
        except Exception:
            continue

    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "engsoccerdata", "Deep Historical CSVs", "OK" if fetched_matches > 0 else "FALLBACK",
        200 if fetched_matches > 0 else last_code, fetched_matches, len(new_std_rows), ms,
        f"new_seasons={', '.join(leagues_added) if leagues_added else 'all already covered'}",
    )
    return pd.DataFrame(new_std_rows) if new_std_rows else pd.DataFrame()


def parse_rsssf_scorers_text(raw_text: str, comp_id: str, min_year: int, split_season: bool) -> list[dict[str, Any]]:
    text = re.sub(r"<[^>]+>", " ", raw_text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    rows: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) < 12:
            continue
        m_s = re.match(r"^((?:18|19|20)\d{2})(?:[/\-](\d{2,4}))?\s+(.+)$", line)
        if not m_s:
            continue
        ys = int(m_s.group(1))
        if not (min_year <= ys <= CURRENT_MAX_YEAR):
            continue
        rest = m_s.group(3).strip()
        m_g = re.search(r"(?:\s|^)(\d{1,2})\s*(?:goals?)?(?:\s*\([^)]*\))?\s*$", rest, re.IGNORECASE)
        if not m_g:
            m_g = re.search(r"\b(\d{1,2})\s+goals?\b", rest, re.IGNORECASE)
        if not m_g:
            continue
        goals = int(m_g.group(1))
        if not (4 <= goals <= 65):
            continue
        body = rest[:m_g.start()].strip(" -–:,;.")
        if not body or len(body) < 3:
            continue
        club = None
        m_par = re.search(r"\(([^)]+)\)", body)
        if m_par:
            club = clean_text(m_par.group(1))
            player_part = clean_text(body[:m_par.start()] + " " + body[m_par.end():])
        elif " - " in body:
            parts = body.split(" - ", 1)
            player_part = clean_text(parts[0])
            club = clean_text(parts[1])
        else:
            player_part = clean_text(body)
        for p_one in re.split(r"\s*/\s*|\s*,\s*(?=[A-Z])", player_part):
            pname = clean_text(p_one)
            if not pname or len(pname) < 3 or len(pname) > 45:
                continue
            if re.search(r"\d|not held|abandoned|cancelled|suspended|season|league|division|table|points", pname, re.I):
                continue
            lbl = f"{ys}/{str(ys + 1)[-2:]}" if split_season else str(ys)
            rows.append({
                "edition_id": f"{comp_id}_{lbl.replace('/', '_')}",
                "comp_id": comp_id,
                "season_label": lbl,
                "year_start": ys,
                "rank": 1,
                "player_id": f"rsssf_{slugify_nfkd(pname)}",
                "player_name": pname,
                "player_qid": None,
                "espn_athlete_id": None,
                "club_name": club,
                "goals": goals,
                "penalties": np.nan,
                "assists": np.nan,
                "matches": np.nan,
                "minutes": np.nan,
                "direct_headshot_url": None,
                "source": "rsssf",
                "gender": "men",
            })
    return rows


def run_rsssf() -> list[dict[str, Any]]:
    t0 = time.perf_counter()
    pages = [
        ("E0", "https://www.rsssf.org/tablese/engtops.html", 1888, True),
        ("SAU", "https://www.rsssf.org/tabless/sautops.html", 1976, True),
        ("UCL", "https://www.rsssf.org/ec/ec1tops.html", 1955, True),
        ("EGY", "https://www.rsssf.org/tablese/egypttops.html", 1948, True),
        ("UEL", "https://www.rsssf.org/ec/ec3tops.html", 1971, True),
    ]
    all_rows: list[dict[str, Any]] = []
    hits: list[str] = []
    last_code = 0
    for cid, url, min_y, split_s in pages:
        code, raw = http_get(url, HEADERS_WIKI, timeout=18)
        last_code = code or last_code
        if code != 200 or len(raw) < 400:
            continue
        parsed = parse_rsssf_scorers_text(raw.decode("latin1", errors="replace"), cid, min_y, split_s)
        if parsed:
            all_rows.extend(parsed)
            hits.append(f"{cid}({len(parsed)})")
    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "RSSSF", "Historical Archives", "OK" if all_rows else "FALLBACK",
        200 if all_rows else last_code, len(all_rows), len(all_rows), ms,
        f"parsed={', '.join(hits) if hits else 'none'}",
    )
    return all_rows


def run_espn() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    espn_map = {
        "E0": "eng.1", "SP1": "esp.1", "I1": "ita.1", "D1": "ger.1", "F1": "fra.1",
        "N1": "ned.1", "P1": "por.1", "UCL": "uefa.champions", "UEL": "uefa.europa",
        "SAU": "ksa.1", "EGY": "egy.1", "USA": "usa.1", "MEX": "mex.1", "BRA": "bra.1", "ARG": "arg.1",
    }
    events: list[dict[str, Any]] = []
    standings: list[dict[str, Any]] = []
    ok_std: list[str] = []

    for cid, slug in espn_map.items():
        sc, raw_e = http_get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard", HEADERS_BROWSER, timeout=14)
        if sc == 200:
            try:
                sb = json.loads(raw_e.decode("utf-8", errors="replace"))
                for ev in sb.get("events", []):
                    comp = (ev.get("competitions") or [{}])[0]
                    comps = comp.get("competitors") or []
                    home = next((c for c in comps if c.get("homeAway") == "home"), {})
                    away = next((c for c in comps if c.get("homeAway") == "away"), {})
                    events.append({
                        "comp_id": cid,
                        "event_id": str(ev.get("id") or ""),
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

        tc, raw_s = http_get(f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings", HEADERS_BROWSER, timeout=14)
        if tc == 200:
            try:
                st = json.loads(raw_s.decode("utf-8", errors="replace"))
                got_here = 0
                for grp in (st.get("children") or [st]):
                    gname = grp.get("name") or ""
                    for idx, entry in enumerate((grp.get("standings") or {}).get("entries") or [], start=1):
                        stats = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
                        standings.append({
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
                        got_here += 1
                if got_here:
                    ok_std.append(cid)
            except Exception:
                pass

    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "ESPN", "Live Standings & Scores", "OK" if standings else "FALLBACK",
        200 if standings else 0, len(standings) + len(events), len(standings) + len(events), ms,
        f"standings={len(standings)} across {len(ok_std)} comps | events={len(events)}",
    )
    return standings, events


def run_365scores() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    comp_map = {
        "EGY": 552, "SAU": 649, "UCL": 572, "E0": 7, "SP1": 11,
        "I1": 17, "D1": 25, "F1": 35, "CAF_CL": 628, "AFC_CL": 625,
    }
    standings: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    ok_comps: list[str] = []
    last_code = 0

    for cid, cid365 in comp_map.items():
        url_s = f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&competitions={cid365}"
        code, raw = http_get(url_s, HEADERS_BROWSER, timeout=14)
        last_code = code or last_code
        if code == 200:
            try:
                js = json.loads(raw.decode("utf-8", errors="replace"))
                for st_obj in js.get("standings") or []:
                    gname = st_obj.get("displayName") or ""
                    rows_here = 0
                    for idx, row in enumerate(st_obj.get("rows") or [], start=1):
                        comp_info = row.get("competitor") or {}
                        cname = clean_text(comp_info.get("name"))
                        if not cname:
                            continue
                        gf = int(row.get("for") or 0)
                        ga = int(row.get("against") or 0)
                        standings.append({
                            "comp_id": cid,
                            "season_label": "2026/27",
                            "group_name": gname,
                            "pos": int(row.get("position") or idx),
                            "club_name": cname,
                            "played": int(row.get("gamePlayed") or 0),
                            "won": int(row.get("gamesWon") or 0),
                            "drawn": int(row.get("gamesEven") or 0),
                            "lost": int(row.get("gamesLost") or 0),
                            "gf": gf,
                            "ga": ga,
                            "gd": int(row.get("ratio") if row.get("ratio") is not None else (gf - ga)),
                            "points": int(row.get("points") or 0),
                            "source": "365scores_live",
                        })
                        rows_here += 1
                    if rows_here:
                        ok_comps.append(f"{cid}({rows_here})")
                        break
            except Exception:
                pass

        url_g = f"https://webws.365scores.com/web/games/current/?appTypeId=5&langId=1&competitions={cid365}"
        cg, raw_g = http_get(url_g, HEADERS_BROWSER, timeout=12)
        if cg == 200:
            try:
                jg = json.loads(raw_g.decode("utf-8", errors="replace"))
                for g in (jg.get("games") or [])[:12]:
                    hc = g.get("homeCompetitor") or {}
                    ac = g.get("awayCompetitor") or {}
                    events.append({
                        "comp_id": cid,
                        "event_id": f"365_{g.get('id')}",
                        "date": g.get("startTime"),
                        "status": str(g.get("statusText") or g.get("shortStatusText") or ""),
                        "home_team": clean_text(hc.get("name")),
                        "away_team": clean_text(ac.get("name")),
                        "home_score": str(int(hc["score"])) if hc.get("score") is not None and hc.get("score") >= 0 else None,
                        "away_score": str(int(ac["score"])) if ac.get("score") is not None and ac.get("score") >= 0 else None,
                        "source": "365scores_live",
                    })
            except Exception:
                pass

    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "365Scores", "Arab/Global Live JSON", "OK" if (standings or events) else "FALLBACK",
        200 if (standings or events) else last_code, len(standings) + len(events), len(standings) + len(events), ms,
        f"std={len(standings)} ({', '.join(ok_comps[:6])}) | events={len(events)}",
    )
    return standings, events


def run_livescore() -> list[dict[str, Any]]:
    t0 = time.perf_counter()
    today_ymd = datetime.now(timezone.utc).strftime("%Y%m%d")
    url = f"https://prod-public-api.livescore.com/v1/api/app/date/soccer/{today_ymd}/0?MD=1"
    code, raw = http_get(url, HEADERS_BROWSER, timeout=14)
    stage_map = {
        "premier-league": "E0", "laliga": "SP1", "serie-a": "I1", "bundesliga": "D1",
        "ligue-1": "F1", "champions-league": "UCL", "europa-league": "UEL",
        "egyptian-premier-league": "EGY", "saudi-pro-league": "SAU",
        "eredivisie": "N1", "primeira-liga": "P1", "caf-champions-league": "CAF_CL",
    }
    events: list[dict[str, Any]] = []
    total_stages = 0
    if code == 200:
        try:
            js = json.loads(raw.decode("utf-8", errors="replace"))
            stages = js.get("Stages") or []
            total_stages = len(stages)
            for st in stages:
                scd = str(st.get("Scd") or "").lower()
                cc = str(st.get("Ccd") or "").lower()
                cid = stage_map.get(scd)
                if not cid:
                    if "egypt" in cc and "premier" in scd:
                        cid = "EGY"
                    elif "saudi" in cc and ("pro" in scd or "premier" in scd):
                        cid = "SAU"
                    else:
                        continue
                for ev in st.get("Events") or []:
                    t1 = (ev.get("T1") or [{}])[0].get("Nm")
                    t2 = (ev.get("T2") or [{}])[0].get("Nm")
                    if not t1 or not t2:
                        continue
                    events.append({
                        "comp_id": cid,
                        "event_id": f"ls_{ev.get('Eid')}",
                        "date": str(ev.get("Esd") or today_ymd),
                        "status": str(ev.get("Eps") or ""),
                        "home_team": clean_text(t1),
                        "away_team": clean_text(t2),
                        "home_score": str(ev["Tr1"]) if ev.get("Tr1") is not None else None,
                        "away_score": str(ev["Tr2"]) if ev.get("Tr2") is not None else None,
                        "source": "livescore_live",
                    })
        except Exception:
            pass
    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "LiveScore", "Global Match Feed", "OK" if code == 200 else "BLOCKED",
        code, total_stages, len(events), ms,
        f"stages_today={total_stages} | mapped_events={len(events)}",
    )
    return events


def run_fotmob() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    fm_leagues = {"E0": 47, "SP1": 87, "I1": 55, "D1": 54, "F1": 53, "UCL": 42, "EGY": 519, "SAU": 536}
    standings: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    last_code = 0

    for cid, lid in fm_leagues.items():
        code, raw = http_get(f"https://www.fotmob.com/api/leagues?id={lid}", HEADERS_BROWSER, timeout=10)
        last_code = code or last_code
        if code != 200:
            if code in (403, 429):
                break
            continue
        try:
            js = json.loads(raw.decode("utf-8", errors="replace"))
            tbl_wrap = (js.get("table") or [{}])[0].get("data", {}).get("table", {}).get("all") or []
            for idx, r in enumerate(tbl_wrap, start=1):
                scores_str = str(r.get("scoresStr") or "0-0")
                parts = re.findall(r"\d+", scores_str)
                gf, ga = (int(parts[0]), int(parts[1])) if len(parts) >= 2 else (0, 0)
                standings.append({
                    "comp_id": cid,
                    "season_label": "2026/27",
                    "group_name": "",
                    "pos": int(r.get("idx") or idx),
                    "club_name": clean_text(r.get("name")),
                    "played": int(r.get("played") or 0),
                    "won": int(r.get("wins") or 0),
                    "drawn": int(r.get("draws") or 0),
                    "lost": int(r.get("losses") or 0),
                    "gf": gf,
                    "ga": ga,
                    "gd": int(r.get("goalConDiff") or (gf - ga)),
                    "points": int(r.get("pts") or 0),
                    "source": "fotmob_live",
                })
        except Exception:
            continue

    ms = int((time.perf_counter() - t0) * 1000)
    status = "OK" if standings else ("GUARDED" if last_code in (403, 429) else "FALLBACK")
    record_provider(
        "FotMob", "Live Tables & Stats", status, last_code,
        len(standings) + len(events), len(standings) + len(events), ms,
        "Turnstile/403 guarded — served by ESPN+365Scores" if status == "GUARDED" else f"std={len(standings)}",
    )
    return standings, events


def run_thesportsdb() -> tuple[pd.DataFrame, list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    tsdb_leagues = {
        "E0": ("4328", "English Premier League"),
        "SP1": ("4335", "Spanish La Liga"),
        "I1": ("4332", "Italian Serie A"),
        "D1": ("4331", "German Bundesliga"),
        "F1": ("4334", "French Ligue 1"),
        "N1": ("4337", "Dutch Eredivisie"),
        "P1": ("4344", "Portuguese Primeira Liga"),
        "EGY": ("4701", "Egyptian Premier League"),
        "SAU": ("4668", "Saudi-Arabian Pro League"),
        "UCL": ("4480", "UEFA Champions League"),
    }
    clubs: list[dict[str, Any]] = []
    standings: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    last_code = 0

    for cid, (lid, lname) in tsdb_leagues.items():
        qname = urllib.parse.quote(lname)
        c1, raw1 = http_get(f"https://www.thesportsdb.com/api/v1/json/3/search_all_teams.php?l={qname}", HEADERS_BROWSER, timeout=12)
        last_code = c1 or last_code
        if c1 == 200:
            try:
                js = json.loads(raw1.decode("utf-8", errors="replace"))
                for t in js.get("teams") or []:
                    clubs.append({
                        "comp_id": cid,
                        "tsdb_team_id": str(t.get("idTeam") or ""),
                        "club_name": clean_text(t.get("strTeam")),
                        "short_name": clean_text(t.get("strTeamShort")),
                        "country": clean_text(t.get("strCountry")),
                        "founded_year": parse_year(t.get("intFormedYear")),
                        "stadium": clean_text(t.get("strStadium")),
                        "stadium_capacity": int(t["intStadiumCapacity"]) if str(t.get("intStadiumCapacity") or "").isdigit() else None,
                        "badge_url": t.get("strBadge") or t.get("strTeamBadge"),
                        "jersey_url": t.get("strEquipment") or t.get("strTeamJersey"),
                        "source": "thesportsdb_v1",
                    })
            except Exception:
                pass

        c2, raw2 = http_get(f"https://www.thesportsdb.com/api/v1/json/3/lookuptable.php?l={lid}&s=2026-2027", HEADERS_BROWSER, timeout=12)
        if c2 == 200:
            try:
                js2 = json.loads(raw2.decode("utf-8", errors="replace"))
                for idx, r in enumerate(js2.get("table") or [], start=1):
                    standings.append({
                        "comp_id": cid,
                        "season_label": "2026/27",
                        "group_name": "",
                        "pos": int(r.get("intRank") or idx),
                        "club_name": clean_text(r.get("strTeam")),
                        "played": int(r.get("intPlayed") or 0),
                        "won": int(r.get("intWin") or 0),
                        "drawn": int(r.get("intDraw") or 0),
                        "lost": int(r.get("intLoss") or 0),
                        "gf": int(r.get("intGoalsFor") or 0),
                        "ga": int(r.get("intGoalsAgainst") or 0),
                        "gd": int(r.get("intGoalDifference") or 0),
                        "points": int(r.get("intPoints") or 0),
                        "source": "thesportsdb_v1",
                    })
            except Exception:
                pass

        c3, raw3 = http_get(f"https://www.thesportsdb.com/api/v1/json/3/eventspastleague.php?id={lid}", HEADERS_BROWSER, timeout=12)
        if c3 == 200:
            try:
                js3 = json.loads(raw3.decode("utf-8", errors="replace"))
                for ev in (js3.get("events") or [])[:8]:
                    events.append({
                        "comp_id": cid,
                        "event_id": f"tsdb_{ev.get('idEvent')}",
                        "date": ev.get("dateEvent"),
                        "status": str(ev.get("strStatus") or "FT"),
                        "home_team": clean_text(ev.get("strHomeTeam")),
                        "away_team": clean_text(ev.get("strAwayTeam")),
                        "home_score": str(ev["intHomeScore"]) if ev.get("intHomeScore") is not None else None,
                        "away_score": str(ev["intAwayScore"]) if ev.get("intAwayScore") is not None else None,
                        "source": "thesportsdb_v1",
                    })
            except Exception:
                pass

    df_clubs = pd.DataFrame(clubs).drop_duplicates(subset=["comp_id", "club_name"]) if clubs else pd.DataFrame()
    if not df_clubs.empty:
        df_clubs.to_parquet(GOLD_HISTORY / "clubs_metadata_tsdb.parquet", index=False)

    ms = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "TheSportsDB", "Club Badges & Events", "OK" if not df_clubs.empty else "FALLBACK",
        200 if not df_clubs.empty else last_code, len(clubs) + len(standings) + len(events),
        len(df_clubs) + len(events), ms,
        f"clubs={len(df_clubs)} | std={len(standings)} | events={len(events)}",
    )
    return df_clubs, standings, events


def scrape_wiki_scorers_any(comp_id: str, urls: list[str], min_year: int, split_season: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for url in urls:
        _, tables = read_wiki_tables(url)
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
                if not player or player.lower() in {"player", "scorer", "top scorer", "—", "-", "not held", "cancelled"} or re.match(r"^\d+$", player):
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
                    "source": "wikipedia_stage4",
                    "gender": "men",
                })
                found += 1
        if found >= 8:
            break
    return rows


def run_uefa_and_wikipedia() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    t0 = time.perf_counter()
    scorer_targets = [
        ("E0", ["https://en.wikipedia.org/wiki/English_Football_League_First_Division_top_scorers", "https://en.wikipedia.org/wiki/List_of_top_English_football_goal_scorers_by_season"], "English Football League First Division top scorers", 1888, True),
        ("UCL", ["https://en.wikipedia.org/wiki/List_of_European_Cup_and_UEFA_Champions_League_top_scorers"], "List of European Cup and UEFA Champions League top scorers", 1955, True),
        ("SAU", ["https://en.wikipedia.org/wiki/List_of_Saudi_Pro_League_top_scorers", "https://en.wikipedia.org/wiki/Saudi_Pro_League_Golden_Boot"], "Saudi Pro League top goalscorers", 1976, True),
        ("CAF_CL", ["https://en.wikipedia.org/wiki/List_of_CAF_Champions_League_top_scorers", "https://en.wikipedia.org/wiki/CAF_Champions_League_records_and_statistics"], "CAF Champions League top scorers", 1964, False),
        ("AFC_CL", ["https://en.wikipedia.org/wiki/List_of_AFC_Champions_League_top_scorers", "https://en.wikipedia.org/wiki/AFC_Champions_League_Elite_records_and_statistics"], "AFC Champions League top scorers", 2002, False),
    ]
    wiki_scorers: list[dict[str, Any]] = []
    hits: list[str] = []
    for cid, urls, q, min_y, sp in scorer_targets:
        got = scrape_wiki_scorers_any(cid, urls, min_y, sp)
        if len(got) < 8:
            alt = [u for u in wiki_search_urls(q, limit=4) if u not in urls]
            got2 = scrape_wiki_scorers_any(cid, alt, min_y, sp)
            if len(got2) > len(got):
                got = got2
        if got:
            wiki_scorers.extend(got)
            hits.append(f"{cid}({len(got)})")

    ms_w = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "Wikipedia", "Encyclopedia & Scorers", "OK" if wiki_scorers else "FALLBACK",
        200, len(wiki_scorers), len(wiki_scorers), ms_w,
        f"gap_fill={', '.join(hits) if hits else 'checked'}",
    )

    t1 = time.perf_counter()
    uefa_rows: list[dict[str, Any]] = []
    code_u, tables_u = read_wiki_tables("https://en.wikipedia.org/wiki/UEFA_coefficient")
    for tbl in tables_u:
        cols = [flat_col(c) for c in tbl.columns]
        rk_i = next((i for i, c in enumerate(cols) if "rank" in c or c in {"#", "pos"}), -1)
        ent_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["club", "team", "association", "country", "member"])), -1)
        pt_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["total", "coeff", "point"])), -1)
        if rk_i < 0 or ent_i < 0 or pt_i < 0 or len(tbl) < 10:
            continue
        rtype = "club" if any("club" in c or "team" in c for c in cols) else "association"
        added_here = 0
        for _, r in tbl.head(40).iterrows():
            vals = [clean_text(x) for x in r.values]
            if max(rk_i, ent_i, pt_i) >= len(vals):
                continue
            m_rk = re.search(r"\d+", vals[rk_i])
            m_pt = re.search(r"\d+(?:\.\d+)?", vals[pt_i])
            ent = clean_text(vals[ent_i])
            if not (m_rk and m_pt and ent) or ent.lower() in {"club", "association", "country"}:
                continue
            uefa_rows.append({
                "confederation": "UEFA",
                "ranking_type": rtype,
                "rank": int(m_rk.group(0)),
                "entity_name": ent,
                "points": float(m_pt.group(0)),
                "source": "uefa_wikipedia",
            })
            added_here += 1
        if added_here >= 10 and len(uefa_rows) >= 40:
            break

    ms_u = int((time.perf_counter() - t1) * 1000)
    record_provider(
        "UEFA", "Coefficients & Cups", "OK" if uefa_rows else "FALLBACK",
        code_u, len(uefa_rows), len(uefa_rows), ms_u,
        f"uefa_rankings={len(uefa_rows)}",
    )
    return wiki_scorers, uefa_rows


def run_fifa_and_confederations(uefa_rows: list[dict[str, Any]]) -> None:
    t0 = time.perf_counter()
    fifa_rows: list[dict[str, Any]] = []
    fifa_code = 0
    for gender, wiki_url in [
        ("men", "https://en.wikipedia.org/wiki/FIFA_Men%27s_World_Ranking"),
        ("women", "https://en.wikipedia.org/wiki/FIFA_Women%27s_World_Ranking"),
    ]:
        code, tables = read_wiki_tables(wiki_url)
        fifa_code = code or fifa_code
        for tbl in tables:
            cols = [flat_col(c) for c in tbl.columns]
            rk_i = next((i for i, c in enumerate(cols) if "rank" in c or c in {"#", "pos"}), -1)
            tm_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["team", "nation", "country"])), -1)
            pt_i = next((i for i, c in enumerate(cols) if "point" in c), -1)
            if rk_i < 0 or tm_i < 0 or pt_i < 0 or len(tbl) < 15:
                continue
            got_here = 0
            for _, r in tbl.iterrows():
                vals = [clean_text(x) for x in r.values]
                if max(rk_i, tm_i, pt_i) >= len(vals):
                    continue
                m_rk = re.search(r"\d+", vals[rk_i])
                m_pt = re.search(r"\d+(?:\.\d+)?", vals[pt_i].replace(",", ""))
                team = clean_text(vals[tm_i])
                if not (m_rk and m_pt and team) or team.lower() in {"team", "country", "nation"}:
                    continue
                fifa_rows.append({
                    "gender": gender,
                    "rank": int(m_rk.group(0)),
                    "team_name": team,
                    "points": float(m_pt.group(0)),
                    "source": "fifa_ranking",
                })
                got_here += 1
            if got_here >= 15:
                break

    if fifa_rows:
        df_f = pd.DataFrame(fifa_rows).drop_duplicates(subset=["gender", "rank"], keep="first").sort_values(["gender", "rank"])
        df_f.to_parquet(GOLD_HISTORY / "fifa_world_rankings.parquet", index=False)
    ms_f = int((time.perf_counter() - t0) * 1000)
    record_provider(
        "FIFA", "World Rankings (M/W)", "OK" if fifa_rows else "FALLBACK",
        fifa_code, len(fifa_rows), len(fifa_rows), ms_f,
        f"men={sum(1 for r in fifa_rows if r['gender']=='men')} | women={sum(1 for r in fifa_rows if r['gender']=='women')}",
    )

    conf_specs = [
        ("CAF", "https://en.wikipedia.org/wiki/CAF_5-year_ranking", "CAF 5-year ranking"),
        ("AFC", "https://en.wikipedia.org/wiki/AFC_Club_Competitions_Ranking", "AFC Club Competitions Ranking"),
        ("CONMEBOL", "https://en.wikipedia.org/wiki/CONMEBOL_ranking_of_the_Copa_Libertadores", "CONMEBOL ranking Copa Libertadores"),
    ]
    all_conf: list[dict[str, Any]] = list(uefa_rows)

    for conf_name, seed_url, search_q in conf_specs:
        tc = time.perf_counter()
        urls_try = [seed_url] + [u for u in wiki_search_urls(search_q, limit=2) if u != seed_url]
        got_c: list[dict[str, Any]] = []
        last_c = 0
        for u in urls_try:
            c_http, tables = read_wiki_tables(u)
            last_c = c_http or last_c
            for tbl in tables:
                cols = [flat_col(c) for c in tbl.columns]
                rk_i = next((i for i, c in enumerate(cols) if "rank" in c or c in {"#", "pos"}), -1)
                ent_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["club", "team", "association", "country", "member", "federation"])), -1)
                pt_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["total", "point", "pts", "coeff", "score"])), -1)
                if rk_i < 0 or ent_i < 0 or pt_i < 0 or len(tbl) < 8:
                    continue
                rtype = "club" if any("club" in c or "team" in c for c in cols) else "association"
                for _, r in tbl.head(35).iterrows():
                    vals = [clean_text(x) for x in r.values]
                    if max(rk_i, ent_i, pt_i) >= len(vals):
                        continue
                    m_rk = re.search(r"\d+", vals[rk_i])
                    m_pt = re.search(r"\d+(?:\.\d+)?", vals[pt_i].replace(",", ""))
                    ent = clean_text(vals[ent_i])
                    if not (m_rk and m_pt and ent) or ent.lower() in {"club", "team", "country", "association"}:
                        continue
                    got_c.append({
                        "confederation": conf_name,
                        "ranking_type": rtype,
                        "rank": int(m_rk.group(0)),
                        "entity_name": ent,
                        "points": float(m_pt.group(0)),
                        "source": f"{conf_name.lower()}_ranking",
                    })
                if len(got_c) >= 10:
                    break
            if len(got_c) >= 10:
                break
        all_conf.extend(got_c)
        ms_c = int((time.perf_counter() - tc) * 1000)
        record_provider(
            conf_name, "Confederation Rankings", "OK" if got_c else "FALLBACK",
            last_c, len(got_c), len(got_c), ms_c,
            f"ranked_entities={len(got_c)}",
        )

    if all_conf:
        df_c = (
            pd.DataFrame(all_conf)
            .drop_duplicates(subset=["confederation", "ranking_type", "rank", "entity_name"], keep="first")
            .sort_values(["confederation", "ranking_type", "rank"])
            .reset_index(drop=True)
        )
        df_c.to_parquet(GOLD_HISTORY / "confederation_rankings.parquet", index=False)


def fuse_all_tables(
    fd_live: list[dict[str, Any]],
    fd_hist: list[dict[str, Any]],
    eng_hist: pd.DataFrame,
    rsssf_sc: list[dict[str, Any]],
    wiki_sc: list[dict[str, Any]],
    espn_std: list[dict[str, Any]],
    espn_ev: list[dict[str, Any]],
    s365_std: list[dict[str, Any]],
    s365_ev: list[dict[str, Any]],
    ls_ev: list[dict[str, Any]],
    fm_std: list[dict[str, Any]],
    tsdb_std: list[dict[str, Any]],
    tsdb_ev: list[dict[str, Any]],
) -> None:
    print("\n=== FUSING ALL 14 PROVIDERS INTO GOLD PARQUETS ===")

    std_path = GOLD_HISTORY / "season_standings_day1.parquet"
    std_base = pd.read_parquet(std_path)
    before_std = len(std_base)
    std_parts = [std_base]
    if not eng_hist.empty:
        std_parts.append(eng_hist)
    if fd_hist:
        std_parts.append(pd.DataFrame(fd_hist))
    std_all = safe_concat(std_parts)
    std_all["comp_id"] = std_all["comp_id"].astype(str).str.upper()
    std_all["year_start"] = pd.to_numeric(std_all["year_start"], errors="coerce")
    std_all = std_all[std_all["year_start"].between(1888, CURRENT_MAX_YEAR)].copy()
    std_all["year_start"] = std_all["year_start"].astype(int)
    std_all["_ck"] = std_all["club_name"].map(slugify_nfkd)
    std_all = (
        std_all.drop_duplicates(subset=["comp_id", "year_start", "_ck"], keep="first")
        .drop(columns=["_ck"])
        .sort_values(["comp_id", "year_start", "pos"])
        .reset_index(drop=True)
    )
    std_cols = ["comp_id", "season_label", "club_name", "played", "won", "drawn", "lost", "gf", "ga", "gd", "year_start", "points", "pos", "edition_id"]
    for c in std_cols:
        if c not in std_all.columns:
            std_all[c] = None
    std_all[std_cols].to_parquet(std_path, index=False)
    print(f"  [GOLD] season_standings_day1.parquet : {before_std:,} -> {len(std_all):,} rows | comps={std_all['comp_id'].nunique()}")

    sc_path = GOLD_HISTORY / "season_top_scorers.parquet"
    sc_base = pd.read_parquet(sc_path)
    before_sc = len(sc_base)
    sc_parts = [sc_base]
    if rsssf_sc:
        sc_parts.append(pd.DataFrame(rsssf_sc))
    if wiki_sc:
        sc_parts.append(pd.DataFrame(wiki_sc))
    sc_all = safe_concat(sc_parts)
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
        + (sc_all["source"] == "wikipedia_stage4").astype(int)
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
    print(f"  [GOLD] season_top_scorers.parquet    : {before_sc:,} -> {len(sc_all):,} rows | comps={sc_all['comp_id'].nunique()}")
    for c in ["E0", "SP1", "I1", "D1", "F1", "EGY", "SAU", "UCL", "UEL", "CAF_CL", "AFC_CL", "LIBERTADORES"]:
        s = sc_all[sc_all["comp_id"] == c]
        if not s.empty:
            print(f"         {c:12s}: rows={len(s):3d} | seasons={s['year_start'].nunique():3d} ({s['year_start'].min()}..{s['year_start'].max()})")

    GOLD_LIVE.mkdir(parents=True, exist_ok=True)
    live_std_path = GOLD_LIVE / "live_standings_2627.parquet"
    existing_live_std = pd.read_parquet(live_std_path) if live_std_path.exists() else pd.DataFrame()

    by_comp_live: dict[str, pd.DataFrame] = {}
    for src_rows in [espn_std, s365_std, fd_live, fm_std, tsdb_std]:
        if not src_rows:
            continue
        df_tmp = pd.DataFrame(src_rows)
        for cid, g in df_tmp.groupby(df_tmp["comp_id"].astype(str).str.upper()):
            if cid not in by_comp_live and len(g) >= 6:
                by_comp_live[cid] = g.copy()
    if not existing_live_std.empty:
        for cid, g in existing_live_std.groupby(existing_live_std["comp_id"].astype(str).str.upper()):
            if cid not in by_comp_live and len(g) >= 6:
                by_comp_live[cid] = g.copy()

    if by_comp_live:
        df_live_all = safe_concat(list(by_comp_live.values()))
        df_live_all.to_parquet(live_std_path, index=False)
        for cid, g in by_comp_live.items():
            g.to_parquet(GOLD_LIVE / f"standings_{cid}.parquet", index=False)
        print(f"  [LIVE] live_standings_2627.parquet   : {len(df_live_all):,} rows across {len(by_comp_live)} comps {sorted(by_comp_live.keys())}")

        if LIVE_JSON_LEGACY.parent.exists():
            payload = {"generated_at": datetime.now(timezone.utc).isoformat(), "competitions": {}}
            if LIVE_JSON_LEGACY.exists():
                try:
                    payload = json.loads(LIVE_JSON_LEGACY.read_text(encoding="utf-8"))
                except Exception:
                    pass
            comps_d = payload.setdefault("competitions", {})
            for cid, g in by_comp_live.items():
                g = g.sort_values("pos", ascending=True)
                rows_j = []
                for idx, r in enumerate(g.to_dict(orient="records"), start=1):
                    gf, ga = int(r.get("gf") or 0), int(r.get("ga") or 0)
                    gd_v = r.get("gd")
                    gd = int(gd_v) if gd_v is not None and not pd.isna(gd_v) else (gf - ga)
                    gn = r.get("group_name")
                    rows_j.append({
                        "pos": int(r.get("pos") or idx),
                        "team": str(r.get("club_name") or ""),
                        "club_name": str(r.get("club_name") or ""),
                        "played": int(r.get("played") or 0),
                        "won": int(r.get("won") or 0),
                        "drawn": int(r.get("drawn") or 0),
                        "lost": int(r.get("lost") or 0),
                        "gf": gf, "ga": ga, "gd": gd,
                        "points": int(r.get("points") or 0),
                        "group": "" if (gn is None or pd.isna(gn)) else str(gn),
                    })
                prev = comps_d.get(cid, {})
                comps_d[cid] = {"name": prev.get("name") or cid, "n_rows": len(rows_j), "source": str(g["source"].iloc[0]), "rows": rows_j}
            payload["generated_at"] = datetime.now(timezone.utc).isoformat()
            LIVE_JSON_LEGACY.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    live_ev_path = GOLD_LIVE / "live_events_2627.parquet"
    existing_ev = pd.read_parquet(live_ev_path) if live_ev_path.exists() else pd.DataFrame()
    ev_parts = [pd.DataFrame(x) for x in [espn_ev, s365_ev, ls_ev, tsdb_ev] if x]
    if not existing_ev.empty:
        ev_parts.append(existing_ev)
    if ev_parts:
        df_ev = safe_concat(ev_parts)
        df_ev["_k"] = (
            df_ev["comp_id"].astype(str).str.upper() + "|"
            + df_ev["home_team"].map(slugify_nfkd) + "|"
            + df_ev["away_team"].map(slugify_nfkd) + "|"
            + df_ev["date"].astype(str).str[:10]
        )
        df_ev = df_ev.drop_duplicates(subset=["_k"], keep="first").drop(columns=["_k"]).reset_index(drop=True)
        df_ev.to_parquet(live_ev_path, index=False)
        print(f"  [LIVE] live_events_2627.parquet      : {len(df_ev):,} deduped events | sources={sorted(df_ev['source'].dropna().unique().tolist())}")

    ed_path = GOLD_HISTORY / "season_editions.parquet"
    ed = pd.read_parquet(ed_path)
    reg = pd.read_parquet(GOLD_HISTORY / "competitions_registry.parquet")
    comp_name_map = dict(zip(reg["comp_id"].astype(str).str.upper(), reg["name"]))
    champs = {
        (str(r["comp_id"]).upper(), int(r["year_start"])): str(r["club_name"])
        for _, r in std_all[(std_all["pos"] == 1) & (std_all["year_start"] < CURRENT_MAX_YEAR)].iterrows()
    }
    exist_ed = set(zip(ed["comp_id"].astype(str).str.upper(), pd.to_numeric(ed["year_start"], errors="coerce").fillna(-1).astype(int)))
    add_ed: list[dict[str, Any]] = []
    for src_df, tag in [(std_all, "standings_stage4"), (sc_all, "scorers_stage4")]:
        for _, r in src_df[["comp_id", "year_start", "season_label"]].drop_duplicates(subset=["comp_id", "year_start"]).iterrows():
            cid, ys = str(r["comp_id"]).upper(), int(r["year_start"])
            if (cid, ys) in exist_ed or ys > CURRENT_MAX_YEAR:
                continue
            lbl = str(r["season_label"])
            add_ed.append({
                "edition_id": f"{cid}_{lbl.replace('/', '_')}",
                "comp_id": cid,
                "comp_name": comp_name_map.get(cid, cid),
                "edition_qid": None,
                "season_label": lbl,
                "year_start": ys,
                "year_end": ys + 1 if "/" in lbl else ys,
                "champion_name": champs.get((cid, ys)),
                "source": tag,
            })
            exist_ed.add((cid, ys))
    if add_ed:
        ed = safe_concat([ed, pd.DataFrame(add_ed)]).sort_values(["comp_id", "year_start"]).drop_duplicates(subset=["comp_id", "year_start"], keep="first").reset_index(drop=True)
        ed.to_parquet(ed_path, index=False)
    print(f"  [GOLD] season_editions.parquet       : {len(ed):,} rows (+{len(add_ed)} new) | comps={ed['comp_id'].nunique()}")

    audit_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n_providers": len(PROVENANCE),
        "n_ok": sum(1 for p in PROVENANCE if p["status"] == "OK"),
        "providers": PROVENANCE,
    }
    PROVENANCE_JSON.write_text(json.dumps(audit_payload, indent=2), encoding="utf-8")
    print(f"  [AUDIT] Saved 14-provider provenance -> {PROVENANCE_JSON.relative_to(ROOT)} ({audit_payload['n_ok']}/{audit_payload['n_providers']} OK)")


def verify_all_endpoints() -> None:
    print("\n=== FULL END-TO-END VERIFICATION (40 ENDPOINTS + CONSISTENCY) ===")
    import importlib
    import app.history_routes as hr
    importlib.reload(hr)

    summary = hr.compute_history_summary(persist_json=True)
    print("  [SUMMARY]", json.dumps(summary, indent=2))

    import app.api as api_mod
    importlib.reload(api_mod)
    from fastapi.testclient import TestClient
    client = TestClient(api_mod.app)

    endpoints = [
        ("/health", "core"),
        ("/leagues", "core"),
        ("/expansion/status", "expansion"),
        ("/history/summary", "history"),
        ("/history/competitions", "history"),
        ("/history/sources", "sources"),
        ("/history/rankings/fifa?gender=men", "rankings"),
        ("/history/rankings/fifa?gender=women", "rankings"),
        ("/history/rankings/confederations", "rankings"),
        ("/history/rankings/confederations?confederation=UEFA", "rankings"),
        ("/history/clubs/metadata?comp_id=E0", "clubs"),
        ("/history/awards", "history"),
        ("/history/live/events", "events"),
        ("/history/live/events?comp_id=UCL", "events"),
        ("/history/editions/E0", "list"),
        ("/history/editions/EGY", "list"),
        ("/history/editions/SAU", "list"),
        ("/history/standings/UCL", "rows"),
        ("/history/standings/E0", "rows"),
        ("/history/standings/EGY", "rows"),
        ("/history/standings/SAU", "rows"),
        ("/history/scorers/E0", "rows"),
        ("/history/scorers/SP1", "rows"),
        ("/history/scorers/D1", "rows"),
        ("/history/scorers/N1", "rows"),
        ("/history/scorers/SAU", "rows"),
        ("/history/scorers/UCL", "rows"),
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

    failures: list[str] = []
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
            if kind in ("award", "list") and len(d) == 0:
                failures.append(f"EMPTY LIST: {url}")
        elif isinstance(d, dict):
            if "rows" in d:
                desc = f"count={len(d['rows'])}" + (f" season={d.get('season_label')} seasons={len(d.get('available_seasons', []))}" if "season_label" in d else "")
                if kind == "rows" and len(d["rows"]) == 0:
                    failures.append(f"EMPTY ROWS: {url}")
            elif "events" in d:
                desc = f"events={d.get('count')} comps={len(d.get('competitions', []))} sources={d.get('sources', [])}"
            elif "providers" in d:
                desc = f"providers={d.get('n_providers')} ok={d.get('n_ok')}"
            else:
                desc = f"dict({len(d)} keys)"
        else:
            desc = str(d)[:60]

        if not ok:
            failures.append(f"HTTP {r.status_code}: {url}")
        print(f"  [{'OK' if ok else 'FAIL':4s}] HTTP {r.status_code} | {url:50s} -> {desc}")

    comp_match = catalog_comps == summary["n_competitions"]
    aw_match = catalog_awards == summary["n_awards"]
    if not comp_match:
        failures.append(f"COMP MISMATCH: summary={summary['n_competitions']} vs catalog={catalog_comps}")
    if not aw_match:
        failures.append(f"AWARD MISMATCH: summary={summary['n_awards']} vs catalog={catalog_awards}")

    print("\n=== CONSISTENCY CHECK ===")
    print(f"  summary.n_competitions ({summary['n_competitions']}) == /history/competitions ({catalog_comps}) -> {'PASS' if comp_match else 'FAIL'}")
    print(f"  summary.n_awards ({summary['n_awards']}) == /history/awards ({catalog_awards}) -> {'PASS' if aw_match else 'FAIL'}")

    if failures:
        print(f"\n[ITEMS TO CHECK] ({len(failures)}):")
        for f in failures:
            print("  -", f)
    else:
        print(f"\n=== ALL {len(endpoints)} ENDPOINTS & CONSISTENCY CHECKS PASSED 100% ===")


def main() -> None:
    print("=== PITCHATLAS STAGE 4: 14-PROVIDER MULTI-SOURCE MASTER PIPELINE ===")
    fd_live, fd_hist = run_football_data_co_uk()
    std_existing = pd.read_parquet(GOLD_HISTORY / "season_standings_day1.parquet")
    eng_hist = run_engsoccerdata(std_existing)
    rsssf_sc = run_rsssf()
    espn_std, espn_ev = run_espn()
    s365_std, s365_ev = run_365scores()
    ls_ev = run_livescore()
    fm_std, _ = run_fotmob()
    _, tsdb_std, tsdb_ev = run_thesportsdb()
    wiki_sc, uefa_rows = run_uefa_and_wikipedia()
    run_fifa_and_confederations(uefa_rows)

    fuse_all_tables(
        fd_live, fd_hist, eng_hist, rsssf_sc, wiki_sc,
        espn_std, espn_ev, s365_std, s365_ev, ls_ev, fm_std, tsdb_std, tsdb_ev,
    )
    verify_all_endpoints()
    print("\n=== STAGE 4 MULTI-SOURCE MASTER PIPELINE COMPLETE ===")


if __name__ == "__main__":
    main()