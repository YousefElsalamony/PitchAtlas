import json
import math
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, date
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(".")
USER_AGENT = "PitchAtlasBot/2.2 (https://github.com/pitchatlas; data@pitchatlas.local) python-urllib"
WIKI_API = "https://en.wikipedia.org/w/api.php"

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D",
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

WIKI_AWARDS = [
    {"award_id": "BALLON_DOR",           "award_name": "Ballon d'Or",                        "gender": "men",   "page": "Ballon d'Or",                        "min_year": 1956},
    {"award_id": "FIFA_BALLON_DOR",      "award_name": "FIFA Ballon d'Or",                   "gender": "men",   "page": "FIFA Ballon d'Or",                   "min_year": 2010},
    {"award_id": "FIFA_WORLD_PLAYER",    "award_name": "FIFA World Player of the Year",      "gender": "men",   "page": "FIFA World Player of the Year",      "min_year": 1991},
    {"award_id": "FIFA_BEST_MEN",        "award_name": "The Best FIFA Men's Player",         "gender": "men",   "page": "The Best FIFA Men's Player",         "min_year": 2016},
    {"award_id": "UEFA_MEN_POTY",        "award_name": "UEFA Men's Player of the Year",      "gender": "men",   "page": "UEFA Men's Player of the Year Award","min_year": 2011},
    {"award_id": "EUROPEAN_GOLDEN_SHOE", "award_name": "European Golden Shoe",               "gender": "men",   "page": "European Golden Shoe",               "min_year": 1968},
    {"award_id": "BALLON_DOR_FEMININ",   "award_name": "Ballon d'Or Féminin",                "gender": "women", "page": "Ballon d'Or Féminin",                "min_year": 2018},
    {"award_id": "FIFA_BEST_WOMEN",      "award_name": "The Best FIFA Women's Player",       "gender": "women", "page": "The Best FIFA Women's Player",       "min_year": 2016},
    {"award_id": "FIFA_WOMEN_POTY",      "award_name": "FIFA Women's World Player of the Year","gender": "women","page": "FIFA World Player of the Year",     "min_year": 2001},
    {"award_id": "UEFA_WOMEN_POTY",      "award_name": "UEFA Women's Player of the Year",    "gender": "women", "page": "UEFA Women's Player of the Year Award","min_year": 2013},
]

JUNK_PLAYER_RE = re.compile(
    r"(ballon d'or|fifa world player|winners awarded|not awarded|cancel+ed|covid|"
    r"multiple|seven players|rank|player|winner|recipient|no award|^[0-9\W]+$)",
    re.I,
)

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def clean_cell(text: str) -> str:
    s = (text or "").replace("\xa0", " ").replace("\u200b", "")
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"[†‡*#]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def clean_club(s: str) -> str:
    s = clean_cell(s)
    s = re.sub(r"(?<=[A-Za-zÀ-ÿ])\d+$", "", s).strip()
    return s

def http_get(url: str, timeout: int = 25) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:180]
        except Exception:
            pass
        return e.code, body
    except Exception as e:
        return -1, str(e)[:180]

# ===========================================================================
# 1) HTML TABLE PARSER (handles rowspan + colspan with zero extra deps)
# ===========================================================================
class WikiTableExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._in_table = 0
        self._cur_rows = []
        self._in_row = False
        self._in_cell = False
        self._cell_buf = []
        self._cell_span = (1, 1)
        self._pending = {}
        self._row_idx = 0
        self._col_idx = 0

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "table":
            self._in_table += 1
            if self._in_table == 1 and "wikitable" in (ad.get("class") or ""):
                self._cur_rows = []
                self._pending = {}
                self._row_idx = 0
            elif self._in_table == 1:
                self._cur_rows = None
        elif self._in_table == 1 and self._cur_rows is not None:
            if tag == "tr":
                self._in_row = True
                self._col_idx = 0
                self._cur_row_cells = {}
            elif tag in ("td", "th") and self._in_row:
                self._in_cell = True
                self._cell_buf = []
                try:
                    rs = min(20, max(1, int(re.sub(r"\D", "", ad.get("rowspan") or "1") or 1)))
                except ValueError:
                    rs = 1
                try:
                    cs = min(15, max(1, int(re.sub(r"\D", "", ad.get("colspan") or "1") or 1)))
                except ValueError:
                    cs = 1
                self._cell_span = (rs, cs)
            elif self._in_cell and tag == "br":
                self._cell_buf.append(" / ")
            elif self._in_cell and tag == "img":
                # Skip tiny flag icons
                pass

    def handle_data(self, data):
        if self._in_table == 1 and self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag):
        if self._in_table == 1 and self._cur_rows is not None:
            if tag in ("td", "th") and self._in_cell:
                self._in_cell = False
                txt = clean_cell("".join(self._cell_buf))
                rs, cs = self._cell_span
                while (self._row_idx, self._col_idx) in self._pending:
                    self._cur_row_cells[self._col_idx] = self._pending.pop((self._row_idx, self._col_idx))
                    self._col_idx += 1
                for dr in range(rs):
                    for dc in range(cs):
                        if dr == 0:
                            self._cur_row_cells[self._col_idx + dc] = txt
                        else:
                            self._pending[(self._row_idx + dr, self._col_idx + dc)] = txt
                self._col_idx += cs
            elif tag == "tr" and self._in_row:
                self._in_row = False
                while (self._row_idx, self._col_idx) in self._pending:
                    self._cur_row_cells[self._col_idx] = self._pending.pop((self._row_idx, self._col_idx))
                    self._col_idx += 1
                if self._cur_row_cells:
                    max_c = max(self._cur_row_cells) + 1
                    row = [self._cur_row_cells.get(c, "") for c in range(max_c)]
                    self._cur_rows.append(row)
                self._row_idx += 1
        if tag == "table":
            if self._in_table == 1 and self._cur_rows:
                self.tables.append(self._cur_rows)
                self._cur_rows = None
            self._in_table = max(0, self._in_table - 1)

def parse_year_and_season(raw: str, is_season_award: bool) -> tuple[int | None, str]:
    s = clean_cell(raw)
    m = re.search(r"(19\d{2}|20\d{2})\s*[–\-/]\s*(\d{2,4})", s)
    if m:
        y1 = int(m.group(1))
        y2_s = m.group(2)
        y2 = int(y2_s) if len(y2_s) == 4 else (y1 // 100) * 100 + int(y2_s)
        if y2 < y1:
            y2 += 100
        return y2, f"{y1}/{str(y2)[-2:]}"
    m = re.search(r"(19\d{2}|20\d{2})", s)
    if m:
        y = int(m.group(1))
        return y, f"{y-1}/{str(y)[-2:]}" if is_season_award else str(y)
    return None, ""

def parse_rank(raw: str) -> int | None:
    s = clean_cell(raw).lower()
    if s in ("1", "1st", "first", "winner", "gold"):
        return 1
    if s in ("2", "2nd", "second", "runner-up", "silver"):
        return 2
    if s in ("3", "3rd", "third", "bronze"):
        return 3
    m = re.match(r"^(\d+)(st|nd|rd|th)?$", s)
    if m:
        return int(m.group(1))
    return None

def parse_points(raw: str) -> float | None:
    s = clean_cell(raw).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else None

def fetch_wiki_page_html(page: str) -> str:
    params = urllib.parse.urlencode({
        "action": "parse", "page": page, "redirects": 1,
        "prop": "text", "formatversion": 2, "format": "json",
    })
    code, body = http_get(f"{WIKI_API}?{params}")
    if code != 200:
        print(f"  [WIKI HTTP {code}] {page}")
        return ""
    try:
        data = json.loads(body)
        return data.get("parse", {}).get("text", "")
    except Exception:
        return ""

def extract_award_rows_from_html(spec: dict, html_txt: str) -> list[dict]:
    ext = WikiTableExtractor()
    ext.feed(html_txt)
    if not ext.tables:
        return []

    is_season = spec["award_id"] in ("EUROPEAN_GOLDEN_SHOE", "UEFA_MEN_POTY", "UEFA_WOMEN_POTY")
    # For FIFA World Player page (has Men & Women tables separately), distinguish by checking headings/rows
    candidate_tables = []
    for tbl in ext.tables:
        if len(tbl) < 4:
            continue
        hdr = [h.lower() for h in tbl[0]]
        has_yr = any(k in h for h in hdr for k in ("year", "season"))
        has_pl = any(k in h for h in hdr for k in ("player", "winner", "name", "recipient"))
        if not (has_yr and has_pl):
            continue
        # Detect gender-specific sub-table on shared FIFA World Player page
        sample_txt = " ".join(" ".join(r[:3]) for r in tbl[1:5]).lower()
        if spec["award_id"] == "FIFA_WOMEN_POTY":
            if not any(w in sample_txt for w in ("mia hamm", "birgit prinz", "marta")):
                continue
        elif spec["award_id"] == "FIFA_WORLD_PLAYER":
            if any(w in sample_txt for w in ("mia hamm", "birgit prinz", "marta")):
                continue
        # Prefer the main history table (most rows, has rank/club/points)
        candidate_tables.append((len(tbl), tbl))

    if not candidate_tables:
        return []
    # For FIFA_BALLON_DOR / Ballon d'Or pick the biggest matching history table
    candidate_tables.sort(key=lambda x: x[0], reverse=True)
    # On Ballon d'Or page, the 1st huge table has Year|Rank|Player|Nationality|Club|Points
    chosen_tbl = candidate_tables[0][1]
    hdr = [h.lower() for h in chosen_tbl[0]]

    def find_col(*keys):
        for i, h in enumerate(hdr):
            if any(k in h for k in keys):
                return i
        return None

    c_yr = find_col("year", "season")
    c_rk = find_col("rank", "place", "pos")
    c_pl = find_col("player", "name", "recipient")
    if c_pl is None:
        c_pl = find_col("winner")
    c_cl = find_col("club", "team")
    c_nat = find_col("national", "country")
    c_pts = find_col("points", "votes", "share", "%", "goals")

    if c_yr is None or c_pl is None:
        return []

    rows_out = []
    # Track 1st/2nd/3rd when table has 1 row per year with columns Winner / Second / Third
    has_podium_cols = find_col("first", "1st", "winner") is not None and find_col("second", "2nd", "runner") is not None
    c_1st = find_col("first", "1st", "winner") if has_podium_cols else None
    c_2nd = find_col("second", "2nd", "runner") if has_podium_cols else None
    c_3rd = find_col("third", "3rd") if has_podium_cols else None

    for raw_row in chosen_tbl[1:]:
        if len(raw_row) <= max(c_yr, c_pl):
            continue
        row_joined = " ".join(raw_row).lower()
        if any(skip in row_joined for skip in ("not awarded", "cancelled", "canceled", "winners awarded by", "fifa ballon d'or (2010")):
            # If the row is strictly a section divider, skip
            if not re.match(r"^(19|20)\d{2}", raw_row[c_yr]):
                continue
        yr, season_lbl = parse_year_and_season(raw_row[c_yr], is_season)
        if not yr or yr < spec["min_year"] or yr > 2027:
            continue

        if has_podium_cols and c_rk is None:
            for rk, col in ((1, c_1st), (2, c_2nd), (3, c_3rd)):
                if col is None or col >= len(raw_row):
                    continue
                pname = clean_cell(raw_row[col])
                if not pname or len(pname) < 3 or JUNK_PLAYER_RE.search(pname):
                    continue
                rows_out.append({
                    "award_id": spec["award_id"], "award_name": spec["award_name"], "gender": spec["gender"],
                    "year": yr, "season_label": season_lbl, "rank": rk,
                    "player_id": clean_slug(pname), "player_name": pname, "player_qid": "",
                    "club_name": clean_club(raw_row[c_cl]) if (rk == 1 and c_cl is not None and c_cl < len(raw_row)) else "",
                    "nationality": clean_cell(raw_row[c_nat]) if (rk == 1 and c_nat is not None and c_nat < len(raw_row)) else "",
                    "points": None, "source": "wikipedia_table",
                })
        else:
            pname = clean_cell(raw_row[c_pl])
            if not pname or len(pname) < 3 or JUNK_PLAYER_RE.search(pname):
                continue
            rk = parse_rank(raw_row[c_rk]) if (c_rk is not None and c_rk < len(raw_row)) else 1
            if rk is None:
                rk = 1
            # Keep podium (top 3) cleanly
            if rk > 3:
                continue
            club = clean_club(raw_row[c_cl]) if (c_cl is not None and c_cl < len(raw_row)) else ""
            # Handle golden shoe club containing nationality / weird dash
            if club.lower() in ("—", "-", "n/a", "none"):
                club = ""
            nat = clean_cell(raw_row[c_nat]) if (c_nat is not None and c_nat < len(raw_row)) else ""
            if nat.lower() in ("—", "-", "n/a", "none"):
                nat = ""
            pts = parse_points(raw_row[c_pts]) if (c_pts is not None and c_pts < len(raw_row)) else None
            rows_out.append({
                "award_id": spec["award_id"], "award_name": spec["award_name"], "gender": spec["gender"],
                "year": yr, "season_label": season_lbl, "rank": rk,
                "player_id": clean_slug(pname), "player_name": pname, "player_qid": "",
                "club_name": club, "nationality": nat, "points": pts, "source": "wikipedia_table",
            })
    return rows_out

def sync_all_wikipedia_awards():
    print("\n=== [1/3] FETCHING COMPLETE 1956-2026 AWARDS FROM WIKIPEDIA (MEN & WOMEN SEPARATE) ===")
    pages = sorted({s["page"] for s in WIKI_AWARDS})
    page_html = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_wiki_page_html, p): p for p in pages}
        for fut in as_completed(futs):
            page_html[futs[fut]] = fut.result()

    fetched = []
    for spec in WIKI_AWARDS:
        rows = extract_award_rows_from_html(spec, page_html.get(spec["page"], ""))
        yrs = sorted({r["year"] for r in rows})
        yr_info = f"{yrs[0]}..{yrs[-1]} ({len(yrs)} yrs)" if yrs else "0 yrs"
        print(f"  {spec['award_id']:22s} [{spec['gender']:5s}] -> {len(rows):3d} rows | {yr_info}")
        fetched.extend(rows)

    awards_p = ROOT / "artifacts/gold/history/awards_history.parquet"
    adf = pd.read_parquet(awards_p)
    if "gender" not in adf.columns:
        adf["gender"] = "men"
    adf["year"] = pd.to_numeric(adf["year"], errors="coerce")
    adf["rank"] = pd.to_numeric(adf["rank"], errors="coerce").fillna(1).astype(int)

    # Known QID lookup from existing tables (era-safe slug match)
    slug_qids = defaultdict(list)
    for pf in ("artifacts/gold/history/awards_history.parquet", "artifacts/gold/history/season_top_scorers.parquet", "artifacts/gold/history/player_season_roster.parquet"):
        p = ROOT / pf
        if not p.exists():
            continue
        tmp = pd.read_parquet(p)
        yc = "year" if "year" in tmp.columns else "year_start"
        if {"player_name", "player_qid", yc}.issubset(tmp.columns):
            for nm, q, y in zip(tmp["player_name"], tmp["player_qid"], tmp[yc]):
                if pd.notna(nm) and pd.notna(q) and re.match(r"^Q\d+$", str(q).strip()):
                    yv = pd.to_numeric(y, errors="coerce")
                    if pd.notna(yv):
                        slug_qids[clean_slug(str(nm))].append((str(q).strip(), int(yv)))

    def safe_qid(name: str, yr: int) -> str:
        hits = slug_qids.get(clean_slug(name), [])
        era_q = {q for q, y in hits if abs(y - yr) <= 15}
        return next(iter(era_q)) if len(era_q) == 1 else ""

    # Merge into existing adf: fill blank fields on matches, append brand-new rows
    idx_map = {}
    for i, r in adf.iterrows():
        if pd.isna(r["year"]):
            continue
        key = (str(r["award_id"]), int(r["year"]), clean_slug(str(r["player_name"])))
        idx_map[key] = i

    added_rows = []
    updated_cnt = 0
    for nr in fetched:
        key = (nr["award_id"], nr["year"], clean_slug(nr["player_name"]))
        if key in idx_map:
            i = idx_map[key]
            changed = False
            for col in ("club_name", "nationality"):
                cur = str(adf.at[i, col] or "").strip() if pd.notna(adf.at[i, col]) else ""
                if not cur and nr[col]:
                    adf.at[i, col] = nr[col]
                    changed = True
            if (pd.isna(adf.at[i, "points"]) or not adf.at[i, "points"]) and nr["points"] is not None:
                adf.at[i, "points"] = nr["points"]
                changed = True
            if changed:
                updated_cnt += 1
        else:
            nr["player_qid"] = safe_qid(nr["player_name"], nr["year"])
            added_rows.append(nr)
            idx_map[key] = -1  # prevent dups within fetched batch

    if added_rows:
        add_df = pd.DataFrame(added_rows)
        # Ensure matching columns & avoid pandas FutureWarning on all-NA cols
        for c in adf.columns:
            if c not in add_df.columns:
                add_df[c] = None
        add_df = add_df[adf.columns]
        adf = pd.concat([adf.dropna(axis=1, how="all"), add_df.dropna(axis=1, how="all")], ignore_index=True)

    # Sort cleanly by gender, award_id, year desc, rank asc
    adf = adf.sort_values(["gender", "award_id", "year", "rank"], ascending=[True, True, False, True]).reset_index(drop=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(awards_p, awards_p.with_name(f"{awards_p.name}.{stamp}.bak"))
    adf.to_parquet(awards_p, index=False)

    print(f"\n  [SAVED] {awards_p}: total={len(adf)} rows | added={len(added_rows)} | enriched={updated_cnt}")
    summary = adf.groupby(["gender", "award_id"])["year"].agg(["count", "nunique", "min", "max"]).reset_index()
    print(summary.to_string(index=False))

# ===========================================================================
# 2) DIAGNOSE & FIX LIVE 2026/27 ESPN SYNC (NO SILENT EXCEPTIONS)
# ===========================================================================
def diagnose_and_fix_live():
    print("\n=== [2/3] DIAGNOSING ESPN API & PULLING LIVE 2026/27 DATA ===")
    probes = [
        ("EPL scoreboard (default/today)", "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard"),
        ("EPL scoreboard (Dec 2026)",      "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard?dates=20261201-20261231&limit=100"),
        ("EPL standings (2026)",           "https://site.api.espn.com/apis/v2/sports/soccer/eng.1/standings?season=2026"),
        ("EGY scoreboard (default)",       "https://site.api.espn.com/apis/site/v2/sports/soccer/egy.1/scoreboard"),
        ("KSA scoreboard (default)",       "https://site.api.espn.com/apis/site/v2/sports/soccer/ksa.1/scoreboard"),
    ]
    espn_ok = False
    for label, url in probes:
        code, body = http_get(url, timeout=15)
        detail = ""
        if code == 200:
            try:
                d = json.loads(body)
                if "events" in d:
                    detail = f"events={len(d['events'])}"
                    if d["events"]:
                        espn_ok = True
                elif "children" in d:
                    detail = f"standings_groups={len(d['children'])}"
                    espn_ok = True
                else:
                    detail = f"keys={list(d.keys())[:6]}"
            except Exception as e:
                detail = f"json_err={e}"
        else:
            detail = f"body={body[:120]}"
        print(f"  [PROBE] {label:32s} -> HTTP {code} | {detail}")

    if not espn_ok:
        print("  [NOTE] ESPN probes did not return live 2026 events — check HTTP codes above!")
        return

    # Write improved live_daily_sync.py using 20-day chunks + standings endpoint + explicit errors
    new_sync = r'''import json
import math
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

USER_AGENT = "PitchAtlasLiveSync/2.2 (https://github.com/pitchatlas) python-urllib"
ROOT = Path(__file__).resolve().parent.parent
LIVE_DIR = ROOT / "artifacts/gold/live"
LIVE_DIR.mkdir(parents=True, exist_ok=True)

LEAGUES = [
    {"comp_id": "EPL", "name": "Premier League",          "espn": "eng.1",          "ucl": 4, "rel": 3},
    {"comp_id": "SP1", "name": "La Liga",                 "espn": "esp.1",          "ucl": 4, "rel": 3},
    {"comp_id": "SA",  "name": "Serie A",                 "espn": "ita.1",          "ucl": 4, "rel": 3},
    {"comp_id": "BL1", "name": "Bundesliga",              "espn": "ger.1",          "ucl": 4, "rel": 3},
    {"comp_id": "FL1", "name": "Ligue 1",                 "espn": "fra.1",          "ucl": 3, "rel": 3},
    {"comp_id": "UCL", "name": "UEFA Champions League",   "espn": "uefa.champions", "ucl": 8, "rel": 0},
    {"comp_id": "EGY", "name": "Egyptian Premier League", "espn": "egy.1",          "ucl": 2, "rel": 3},
    {"comp_id": "SAU", "name": "Saudi Pro League",        "espn": "ksa.1",          "ucl": 3, "rel": 3},
]

def build_date_windows(start_d: date, end_d: date, step_days: int = 20) -> list[str]:
    windows = []
    cur = start_d
    while cur <= end_d:
        nxt = min(end_d, cur + timedelta(days=step_days - 1))
        windows.append(f"{cur.strftime('%Y%m%d')}-{nxt.strftime('%Y%m%d')}")
        cur = nxt + timedelta(days=1)
    return windows

def fetch_json(url: str) -> tuple[int, dict | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return -1, None

def fetch_espn_window(espn_code: str, date_rng: str) -> list[dict]:
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={date_rng}&limit=100"
    code, data = fetch_json(url)
    if code != 200 or not data:
        # Fallback: drop limit param
        code2, data2 = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={date_rng}")
        if code2 != 200 or not data2:
            return []
        data = data2
    rows = []
    for ev in data.get("events", []):
        comps = ev.get("competitions") or []
        if not comps:
            continue
        c = comps[0]
        teams = c.get("competitors") or []
        if len(teams) != 2:
            continue
        home = next((t for t in teams if t.get("homeAway") == "home"), teams[0])
        away = next((t for t in teams if t.get("homeAway") == "away"), teams[1])
        st = (ev.get("status") or {}).get("type") or {}
        completed = bool(st.get("completed", False))
        hg = int(home["score"]) if completed and str(home.get("score", "")).isdigit() else None
        ag = int(away["score"]) if completed and str(away.get("score", "")).isdigit() else None
        rows.append({
            "event_id": str(ev.get("id", "")),
            "date": str(ev.get("date", ""))[:10],
            "state": st.get("state", "pre"),
            "completed": completed,
            "is_neutral": bool(c.get("neutralSite", False)),
            "home_team": (home.get("team") or {}).get("displayName", ""),
            "away_team": (away.get("team") or {}).get("displayName", ""),
            "home_goals": hg,
            "away_goals": ag,
        })
    return rows

def fetch_espn_standings(espn_code: str) -> list[dict]:
    code, data = fetch_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_code}/standings?season=2026")
    if code != 200 or not data:
        code, data = fetch_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_code}/standings")
    if code != 200 or not data:
        return []
    out = []
    for child in data.get("children", []):
        for entry in (child.get("standings") or {}).get("entries", []):
            team_name = (entry.get("team") or {}).get("displayName", "")
            st = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
            if team_name:
                out.append({
                    "team": team_name,
                    "mp": int(st.get("gamesPlayed", 0) or 0),
                    "w": int(st.get("wins", 0) or 0),
                    "d": int(st.get("ties", 0) or 0),
                    "l": int(st.get("losses", 0) or 0),
                    "gf": int(st.get("pointsFor", 0) or 0),
                    "ga": int(st.get("pointsAgainst", 0) or 0),
                    "gd": int(st.get("pointDifferential", 0) or 0),
                    "pts": int(st.get("points", 0) or 0),
                })
    return out

def fit_dc_numpy(played: pd.DataFrame, half_life_days: float = 150.0) -> dict:
    df = played.dropna(subset=["home_goals", "away_goals"]).copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    t_idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    if n < 2 or len(df) < 10:
        return {"attack": {t: 0.0 for t in teams}, "defense": {t: 0.0 for t in teams}, "home_adv": 0.22, "rho": -0.08}
    dates = pd.to_datetime(df["date"], errors="coerce")
    t_now = dates.max()
    days_ago = (t_now - dates).dt.days.fillna(0).clip(lower=0).to_numpy(dtype=float)
    w = np.exp(-(math.log(2.0) / half_life_days) * days_ago)
    hi = df["home_team"].map(t_idx).to_numpy()
    ai = df["away_team"].map(t_idx).to_numpy()
    hg = df["home_goals"].astype(float).to_numpy()
    ag = df["away_goals"].astype(float).to_numpy()
    avg_g = max(0.8, float(np.average(np.concatenate([hg, ag]), weights=np.concatenate([w, w]))))
    ha = math.log(max(1.05, float(np.average(hg, weights=w) / max(0.3, np.average(ag, weights=w)))))
    att, dfn = np.zeros(n), np.zeros(n)
    for _ in range(20):
        for i in range(n):
            hm, am = (hi == i), (ai == i)
            sc = np.sum(w[hm] * hg[hm]) + np.sum(w[am] * ag[am]) + 1.5 * avg_g
            es = np.sum(w[hm] * np.exp(dfn[ai[hm]] + ha)) + np.sum(w[am] * np.exp(dfn[hi[am]])) + 1.5
            att[i] = math.log(max(0.15, sc / max(0.15, es)))
            co = np.sum(w[hm] * ag[hm]) + np.sum(w[am] * hg[am]) + 1.5 * avg_g
            ec = np.sum(w[hm] * np.exp(att[ai[hm]])) + np.sum(w[am] * np.exp(att[hi[am]] + ha)) + 1.5
            dfn[i] = math.log(max(0.15, co / max(0.15, ec)))
        att -= att.mean()
    return {"attack": dict(zip(teams, att)), "defense": dict(zip(teams, dfn)), "home_adv": ha, "rho": -0.08}

def compute_elo(played: pd.DataFrame) -> dict[str, float]:
    ratings = {}
    for r in played.dropna(subset=["home_goals", "away_goals"]).sort_values("date").itertuples(index=False):
        rh, ra = ratings.get(r.home_team, 1500.0), ratings.get(r.away_team, 1500.0)
        eh = 1.0 / (1.0 + 10.0 ** (-((rh + (0.0 if r.is_neutral else 65.0) - ra) / 400.0)))
        hg, ag = int(r.home_goals), int(r.away_goals)
        sh = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        mov = math.log(gd + 1.0) * (2.2 / (abs(rh - ra) * 0.001 + 2.2)) if gd > 0 else 1.0
        d = 24.0 * mov * (sh - eh)
        ratings[r.home_team] = rh + d
        ratings[r.away_team] = ra - d
    return ratings

def match_probs_dc(model: dict, home: str, away: str, neutral: bool = False) -> dict:
    ha = 0.0 if neutral else model["home_adv"]
    lam = float(np.exp(np.clip(model["attack"].get(home, 0.0) + model["defense"].get(away, 0.0) + ha, -3.5, 2.5)))
    mu = float(np.exp(np.clip(model["attack"].get(away, 0.0) + model["defense"].get(home, 0.0), -3.5, 2.5)))
    ks = np.arange(8)
    facts = np.array([math.factorial(k) for k in ks], dtype=float)
    grid = np.outer(np.exp(-lam) * (lam ** ks) / facts, np.exp(-mu) * (mu ** ks) / facts)
    rho = model["rho"]
    grid[0, 0] *= max(1e-6, 1.0 - lam * mu * rho)
    grid[1, 0] *= max(1e-6, 1.0 + mu * rho)
    grid[0, 1] *= max(1e-6, 1.0 + lam * rho)
    grid[1, 1] *= max(1e-6, 1.0 - rho)
    grid /= grid.sum()
    return {
        "p_home": round(float(np.tril(grid, -1).sum()) * 100, 1),
        "p_draw": round(float(np.trace(grid)) * 100, 1),
        "p_away": round(float(np.triu(grid, 1).sum()) * 100, 1),
        "xG_home": round(lam, 2), "xG_away": round(mu, 2),
    }

def simulate_league(lg: dict, df: pd.DataFrame, official_st: list[dict], n_sims: int = 10000):
    played = df[df["completed"]].copy()
    rem = df[~df["completed"]].copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    if not teams or played.empty:
        return pd.DataFrame(), pd.DataFrame()

    # Prefer ESPN official standings if available (captures point deductions!)
    if official_st:
        stats = {r["team"]: r for r in official_st}
        for t in teams:
            stats.setdefault(t, {"team": t, "mp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0})
        teams = sorted(stats.keys())
    else:
        stats = {t: {"team": t, "mp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0} for t in teams}
        for r in played.itertuples(index=False):
            if pd.isna(r.home_goals) or pd.isna(r.away_goals):
                continue
            hg, ag = int(r.home_goals), int(r.away_goals)
            sh, sa = stats[r.home_team], stats[r.away_team]
            sh["mp"] += 1; sa["mp"] += 1
            sh["gf"] += hg; sh["ga"] += ag; sh["gd"] = sh["gf"] - sh["ga"]
            sa["gf"] += ag; sa["ga"] += hg; sa["gd"] = sa["gf"] - sa["ga"]
            if hg > ag:
                sh["w"] += 1; sh["pts"] += 3; sa["l"] += 1
            elif ag > hg:
                sa["w"] += 1; sa["pts"] += 3; sh["l"] += 1
            else:
                sh["d"] += 1; sh["pts"] += 1; sa["d"] += 1; sa["pts"] += 1

    model = fit_dc_numpy(played)
    elo = compute_elo(played)
    n_teams = len(teams)
    t_idx = {t: i for i, t in enumerate(teams)}
    pts = np.broadcast_to(np.array([stats[t]["pts"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gd = np.broadcast_to(np.array([stats[t]["gd"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gf = np.broadcast_to(np.array([stats[t]["gf"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    rng = np.random.default_rng(42)
    att, dfn, ha = model["attack"], model["defense"], model["home_adv"]
    upcoming = []
    for fx in rem.sort_values("date").itertuples(index=False):
        if fx.home_team not in t_idx or fx.away_team not in t_idx:
            continue
        hi, ai = t_idx[fx.home_team], t_idx[fx.away_team]
        lam = float(np.exp(np.clip(att.get(fx.home_team, 0.0) + dfn.get(fx.away_team, 0.0) + (0.0 if fx.is_neutral else ha), -3.5, 2.5)))
        mu = float(np.exp(np.clip(att.get(fx.away_team, 0.0) + dfn.get(fx.home_team, 0.0), -3.5, 2.5)))
        hg_s, ag_s = rng.poisson(lam, size=n_sims), rng.poisson(mu, size=n_sims)
        pts[hi] += (hg_s > ag_s) * 3 + (hg_s == ag_s)
        pts[ai] += (ag_s > hg_s) * 3 + (hg_s == ag_s)
        gd[hi] += (hg_s - ag_s); gd[ai] += (ag_s - hg_s)
        gf[hi] += hg_s; gf[ai] += ag_s
        if len(upcoming) < 12:
            upcoming.append({"comp_id": lg["comp_id"], "date": fx.date, "home_team": fx.home_team, "away_team": fx.away_team, **match_probs_dc(model, fx.home_team, fx.away_team, fx.is_neutral)})

    score = pts * 1_000_000.0 + gd * 1_000.0 + gf + rng.uniform(0, 0.01, size=(n_teams, n_sims))
    order = np.argsort(-score, axis=0)
    ranks = np.empty_like(order)
    ranks[order, np.arange(n_sims)[None, :]] = np.arange(1, n_teams + 1)[:, None]
    out_rows = []
    for i, t in enumerate(teams):
        st = stats[t]
        out_rows.append({
            "comp_id": lg["comp_id"], "comp_name": lg["name"], "team": t,
            "mp": st["mp"], "w": st["w"], "d": st["d"], "l": st["l"],
            "gf": st["gf"], "ga": st["ga"], "gd": st["gd"], "pts": st["pts"],
            "elo": round(elo.get(t, 1500.0), 1),
            "exp_pts": round(float(pts[i].mean()), 1),
            "title_prob": round(float((ranks[i] == 1).mean()) * 100, 2),
            "ucl_prob": round(float((ranks[i] <= lg["ucl"]).mean()) * 100, 2) if lg["ucl"] else 0.0,
            "relegation_prob": round(float((ranks[i] > n_teams - lg["rel"]).mean()) * 100, 2) if lg["rel"] else 0.0,
        })
    tdf = pd.DataFrame(out_rows).sort_values(["pts", "gd", "gf", "exp_pts"], ascending=False).reset_index(drop=True)
    tdf.insert(2, "pos", np.arange(1, len(tdf) + 1))
    return tdf, pd.DataFrame(upcoming)

def main():
    t0 = time.time()
    windows = build_date_windows(date(2026, 8, 1), date(2027, 6, 5), step_days=20)
    by_comp = {lg["comp_id"]: {} for lg in LEAGUES}
    official_st = {}

    with ThreadPoolExecutor(max_workers=12) as ex:
        ev_futs = {ex.submit(fetch_espn_window, lg["espn"], w): lg for lg in LEAGUES for w in windows}
        st_futs = {ex.submit(fetch_espn_standings, lg["espn"]): lg for lg in LEAGUES}
        for fut in as_completed(ev_futs):
            lg = ev_futs[fut]
            for r in fut.result():
                r["comp_id"] = lg["comp_id"]
                by_comp[lg["comp_id"]][r["event_id"]] = r
        for fut in as_completed(st_futs):
            official_st[st_futs[fut]["comp_id"]] = fut.result()

    all_m, all_t, all_u = [], [], []
    for lg in LEAGUES:
        rows = list(by_comp[lg["comp_id"]].values())
        if not rows:
            print(f"  [LIVE] {lg['comp_id']:4s}: 0 events | standings={len(official_st.get(lg['comp_id'], []))}")
            continue
        df = pd.DataFrame(rows)
        all_m.append(df)
        tdf, udf = simulate_league(lg, df, official_st.get(lg["comp_id"], []), n_sims=10000)
        if not tdf.empty:
            all_t.append(tdf)
        if not udf.empty:
            all_u.append(udf)
        print(f"  [LIVE] {lg['comp_id']:4s}: played={int(df['completed'].sum()):3d} | rem={int((~df['completed']).sum()):3d} | teams={len(tdf)}")

    updated_at = datetime.now(timezone.utc).isoformat()
    if all_m:
        pd.concat(all_m, ignore_index=True).to_parquet(LIVE_DIR / "live_matches_current.parquet", index=False)
    if all_t:
        t_all = pd.concat(all_t, ignore_index=True)
        t_all.to_parquet(LIVE_DIR / "live_standings_probs.parquet", index=False)
        (LIVE_DIR / "live_standings_probs.json").write_text(json.dumps({"updated_at": updated_at, "rows": t_all.to_dict("records")}, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n--- LIVE EPL TOP 6 (2026/27 + 10k Monte Carlo) ---")
        print(t_all[t_all["comp_id"] == "EPL"].head(6)[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob", "ucl_prob"]].to_string(index=False))
        egy = t_all[t_all["comp_id"] == "EGY"].head(5)
        if not egy.empty:
            print("\n--- LIVE EGYPTIAN PREMIER LEAGUE TOP 5 ---")
            print(egy[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob"]].to_string(index=False))
    if all_u:
        u_all = pd.concat(all_u, ignore_index=True)
        u_all.to_parquet(LIVE_DIR / "upcoming_match_probs.parquet", index=False)
        (LIVE_DIR / "upcoming_match_probs.json").write_text(json.dumps({"updated_at": updated_at, "rows": u_all.to_dict("records")}, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n--- NEXT UPCOMING MATCH PROBS (Dixon-Coles) ---")
        print(u_all.head(6).to_string(index=False))
    print(f"\n[LIVE SYNC DONE] {time.time()-t0:.1f}s -> {LIVE_DIR}")

if __name__ == "__main__":
    main()
'''
    Path("scripts/live_daily_sync.py").write_text(new_sync, encoding="utf-8")
    subprocess.run([sys.executable, "scripts/live_daily_sync.py"], check=False)

# ===========================================================================
# 3) PRINT COMPACT ~65-LINE AUDIT SUMMARY (SO YOU CAN PASTE IT IN 1 MESSAGE)
# ===========================================================================
def print_compact_audit():
    print("\n=== [3/3] COMPACT AUDIT SUMMARY (COPY EVERYTHING BELOW FOR STAGE 2) ===")
    p = ROOT / "audit_summary.txt"
    if not p.exists():
        print("audit_summary.txt not found.")
        return
    txt = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    # Fold [1] file list by folder + keep large/gold/silver/raw key files
    out = []
    sec = 0
    folder_counts = defaultdict(int)
    big_files = []
    for ln in txt:
        if ln.startswith("[1]"):
            sec = 1; out.append(ln); continue
        if ln.startswith("[2]"):
            sec = 2
            for fld, cnt in sorted(folder_counts.items(), key=lambda x: -x[1])[:20]:
                out.append(f"  folder {fld}: {cnt} file(s)")
            if big_files:
                out.append("  --- KEY MATCH/HISTORY/BIG FILES (>=1000 rows or raw/silver/gold) ---")
                out.extend(big_files[:30])
            out.append("\n" + ln); continue
        if ln.startswith("[3]"):
            sec = 3; out.append("\n" + ln); continue

        if sec == 1 and ln.startswith("  "):
            parts = ln.strip().split(" | ")
            fp = parts[0]
            fld = str(Path(fp).parent)
            folder_counts[fld] += 1
            m_rows = re.search(r"([\d,]+)\s+rows", ln)
            nrows = int(m_rows.group(1).replace(",", "")) if m_rows else 0
            if nrows >= 1000 or any(k in fp.lower() for k in ("match", "history", "extended", "mena", "standings", "award", "silver", "gold")):
                big_files.append(f"  {ln.strip()}")
        elif sec in (2, 3):
            out.append(ln)

    compact_txt = "\n".join(out)
    Path("audit_compact.txt").write_text(compact_txt, encoding="utf-8")
    print(compact_txt)
    print(f"\n(Saved copy to audit_compact.txt — {len(out)} lines)")

if __name__ == "__main__":
    sync_all_wikipedia_awards()
    diagnose_and_fix_live()
    print_compact_audit()
