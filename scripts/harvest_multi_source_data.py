import concurrent.futures
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\Zewail City\Year 2\Semester 1\PitchAtlas")
FE = ROOT / "frontend"
OUT_DIR = ROOT / "data" / "external_harvest"
RAW_FD = OUT_DIR / "football_data"
RAW_ENG = OUT_DIR / "engsoccerdata"
RAW_LIVE = OUT_DIR / "live_feeds"
RAW_MENA = OUT_DIR / "egypt_saudi"
for d in (OUT_DIR, RAW_FD, RAW_ENG, RAW_LIVE, RAW_MENA):
    d.mkdir(parents=True, exist_ok=True)

REPORT_PATH = Path(sys.argv[1])

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "*/*",
}

def fetch_bytes(url: str, timeout: int = 16) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status == 200:
                return r.read()
    except Exception:
        return None
    return None

def fetch_json(url: str, timeout: int = 14):
    raw = fetch_bytes(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None

report_lines = [
    f"PitchAtlas Multi-Source Pure-Football Harvest Report — {datetime.now().isoformat(timespec='seconds')}",
    "=" * 90,
]

all_frames: list[pd.DataFrame] = []

# ----------------------------------------------------------------------------
# SOURCE 1: engsoccerdata (1888 -> 2022)
# ----------------------------------------------------------------------------
print("=== [Harvest 1/5] engsoccerdata historical archive (1888+) ===")
ENGSOC_FILES = [
    ("england.csv", {1: "E0", 2: "E1", 3: "E2", 4: "E3"}),
    ("spain.csv", {1: "SP1", 2: "SP2"}),
    ("italy.csv", {1: "I1", 2: "I2"}),
    ("germany.csv", {1: "D1", 2: "D2"}),
    ("france.csv", {1: "F1", 2: "F2"}),
    ("holland.csv", {1: "N1"}),
    ("belgium.csv", {1: "B1"}),
    ("portugal.csv", {1: "P1"}),
    ("scotland.csv", {1: "SC0", 2: "SC1", 3: "SC2", 4: "SC3"}),
    ("turkey.csv", {1: "T1"}),
    ("greece.csv", {1: "G1"}),
]

def dl_eng(spec):
    fname, tier_map = spec
    dest = RAW_ENG / fname
    if not dest.exists() or dest.stat().st_size < 1000:
        data = fetch_bytes(f"https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/{fname}", timeout=25)
        if not data:
            return fname, None
        dest.write_bytes(data)
    try:
        df = pd.read_csv(dest, low_memory=False)
        cols_l = {c.lower(): c for c in df.columns}
        date_c = cols_l.get("date")
        home_c = cols_l.get("home")
        away_c = cols_l.get("visitor") or cols_l.get("away")
        hg_c = cols_l.get("hgoal")
        ag_c = cols_l.get("vgoal") or cols_l.get("agoal")
        tier_c = cols_l.get("tier")
        seas_c = cols_l.get("season")
        if not all([date_c, home_c, away_c, hg_c, ag_c]):
            return fname, None
        out = pd.DataFrame({
            "source": "engsoccerdata",
            "league_code": df[tier_c].map(lambda t: tier_map.get(int(t), list(tier_map.values())[0]) if pd.notna(t) else list(tier_map.values())[0]) if tier_c else list(tier_map.values())[0],
            "season": df[seas_c].astype(str) if seas_c else "",
            "date": pd.to_datetime(df[date_c], errors="coerce"),
            "home_team": df[home_c].astype(str).str.strip(),
            "away_team": df[away_c].astype(str).str.strip(),
            "fthg": pd.to_numeric(df[hg_c], errors="coerce"),
            "ftag": pd.to_numeric(df[ag_c], errors="coerce"),
        })
        out = out.dropna(subset=["date", "fthg", "ftag"])
        out["ftr"] = out.apply(lambda r: "H" if r["fthg"] > r["ftag"] else ("A" if r["fthg"] < r["ftag"] else "D"), axis=1)
        return fname, out
    except Exception:
        return fname, None

with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
    for fname, df in ex.map(dl_eng, ENGSOC_FILES):
        if df is not None and len(df) > 0:
            all_frames.append(df)
            line = f"  [OK] engsoccerdata/{fname}: {len(df):,} matches ({df['date'].min():%Y-%m-%d} -> {df['date'].max():%Y-%m-%d})"
            print(line)
            report_lines.append(line)

# ----------------------------------------------------------------------------
# SOURCE 2: football-data.co.uk (2024/25, 2025/26, 2026/27 LIVE + Global /new/)
# ----------------------------------------------------------------------------
print("\n=== [Harvest 2/5] football-data.co.uk (Live 2026/27 + Global 38 Leagues) ===")
EU_CODES = ["E0","E1","E2","E3","EC","SP1","SP2","D1","D2","I1","I2","F1","F2","N1","B1","P1","T1","G1","SC0","SC1","SC2","SC3"]
GLOBAL_CODES = ["ARG","AUT","BRA","CHN","DNK","FIN","IRL","JPN","MEX","NOR","POL","ROU","RUS","SWE","SWZ","USA"]

fd_jobs = []
for s in ["2627", "2526", "2425"]:
    for c in EU_CODES:
        fd_jobs.append((c, s, f"https://www.football-data.co.uk/mmz4281/{s}/{c}.csv", RAW_FD / f"{c}_{s}.csv"))
for c in GLOBAL_CODES:
    fd_jobs.append((c, "ALL", f"https://www.football-data.co.uk/new/{c}.csv", RAW_FD / f"{c}_new.csv"))

def dl_fd(job):
    code, seas, url, dest = job
    if seas in ("2627", "ALL") or not dest.exists() or dest.stat().st_size < 300:
        data = fetch_bytes(url, timeout=14)
        if not data or len(data) < 200 or b"<html" in data[:200].lower():
            return code, seas, None
        dest.write_bytes(data)
    try:
        df = pd.read_csv(dest, encoding="latin-1", low_memory=False)
        cols = {c.strip(): c for c in df.columns}
        h_col = cols.get("HomeTeam") or cols.get("Home")
        a_col = cols.get("AwayTeam") or cols.get("Away")
        hg_col = cols.get("FTHG") or cols.get("HG")
        ag_col = cols.get("FTAG") or cols.get("AG")
        d_col = cols.get("Date")
        if not all([h_col, a_col, hg_col, ag_col, d_col]):
            return code, seas, None
        parsed_dates = pd.to_datetime(df[d_col], dayfirst=True, errors="coerce")
        out = pd.DataFrame({
            "source": "football-data.co.uk",
            "league_code": code,
            "season": df[cols["Season"]].astype(str) if "Season" in cols else seas,
            "date": parsed_dates,
            "home_team": df[h_col].astype(str).str.strip(),
            "away_team": df[a_col].astype(str).str.strip(),
            "fthg": pd.to_numeric(df[hg_col], errors="coerce"),
            "ftag": pd.to_numeric(df[ag_col], errors="coerce"),
            "ftr": df[cols["FTR"]] if "FTR" in cols else (df[cols["Res"]] if "Res" in cols else None),
            "hthg": pd.to_numeric(df[cols["HTHG"]], errors="coerce") if "HTHG" in cols else None,
            "htag": pd.to_numeric(df[cols["HTAG"]], errors="coerce") if "HTAG" in cols else None,
            "hs": pd.to_numeric(df[cols["HS"]], errors="coerce") if "HS" in cols else None,
            "as_": pd.to_numeric(df[cols["AS"]], errors="coerce") if "AS" in cols else None,
            "hst": pd.to_numeric(df[cols["HST"]], errors="coerce") if "HST" in cols else None,
            "ast": pd.to_numeric(df[cols["AST"]], errors="coerce") if "AST" in cols else None,
            "hc": pd.to_numeric(df[cols["HC"]], errors="coerce") if "HC" in cols else None,
            "ac": pd.to_numeric(df[cols["AC"]], errors="coerce") if "AC" in cols else None,
            "hf": pd.to_numeric(df[cols["HF"]], errors="coerce") if "HF" in cols else None,
            "af": pd.to_numeric(df[cols["AF"]], errors="coerce") if "AF" in cols else None,
            "hy": pd.to_numeric(df[cols["HY"]], errors="coerce") if "HY" in cols else None,
            "ay": pd.to_numeric(df[cols["AY"]], errors="coerce") if "AY" in cols else None,
            "hr": pd.to_numeric(df[cols["HR"]], errors="coerce") if "HR" in cols else None,
            "ar": pd.to_numeric(df[cols["AR"]], errors="coerce") if "AR" in cols else None,
            "referee": df[cols["Referee"]].astype(str).str.strip() if "Referee" in cols else None,
        })
        out = out.dropna(subset=["date", "fthg", "ftag"])
        return code, seas, out
    except Exception:
        return code, seas, None

fd_2627_count = 0
fd_total_rows = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
    for _code, seas, df in ex.map(dl_fd, fd_jobs):
        if df is not None and len(df) > 0:
            fd_total_rows += len(df)
            if seas == "2627":
                fd_2627_count += len(df)
            all_frames.append(df)

line_fd = f"  [OK] football-data.co.uk: {fd_total_rows:,} matches (2026/27 European live: {fd_2627_count:,})"
print(line_fd)
report_lines.append(line_fd)

# ----------------------------------------------------------------------------
# SOURCE 3: EGYPTIAN PREMIER LEAGUE (EGY) + SAUDI PRO LEAGUE (SAU) UP TO TODAY!
# ----------------------------------------------------------------------------
print("\n=== [Harvest 3/5] Harvesting EGYPT (EGY) & SAUDI PRO LEAGUE (SAU) up to today (Dec 27, 2026) ===")

mena_played_rows = []
mena_upcoming_rows = []

# 3A. LiveScore API (try all known slugs for Egypt + Saudi Arabia + Top 10 European)
LIVESCORE_MAP = {
    "EGY": ["egypt/premier-league", "egypt/egyptian-premier-league"],
    "SAU": ["saudi-arabia/saudi-professional-league", "saudi-arabia/pro-league", "saudi-arabia/saudi-pro-league"],
    "E0": ["england/premier-league"],
    "SP1": ["spain/laliga"],
    "D1": ["germany/bundesliga"],
    "I1": ["italy/serie-a"],
    "F1": ["france/ligue-1"],
    "N1": ["netherlands/eredivisie"],
    "P1": ["portugal/primeira-liga"],
    "T1": ["turkey/super-lig"],
    "B1": ["belgium/first-division-a"],
    "SC0": ["scotland/premiership"],
}

ls_summary = {}
ls_all_fixtures = []
for code, slugs in LIVESCORE_MAP.items():
    found_data = None
    used_slug = ""
    for slug in slugs:
        raw = fetch_bytes(f"https://prod-public-api.livescore.com/v1/api/app/stage/soccer/{slug}/0", timeout=10)
        if raw and len(raw) > 500:
            try:
                j = json.loads(raw.decode("utf-8", errors="replace"))
                if j.get("Stages"):
                    found_data = (raw, j)
                    used_slug = slug
                    break
            except Exception:
                pass
    if not found_data:
        continue
    raw, j = found_data
    dest_dir = RAW_MENA if code in ("EGY", "SAU") else RAW_LIVE
    (dest_dir / f"livescore_{code}.json").write_bytes(raw)
    played_c = 0
    up_c = 0
    for st in j.get("Stages") or []:
        for ev in st.get("Events") or []:
            t1 = ((ev.get("T1") or [{}])[0]).get("Nm", "")
            t2 = ((ev.get("T2") or [{}])[0]).get("Nm", "")
            esd = str(ev.get("Esd", ""))
            d_str = f"{esd[0:4]}-{esd[4:6]}-{esd[6:8]}" if len(esd) >= 8 else ""
            tr1 = ev.get("Tr1")
            tr2 = ev.get("Tr2")
            eps = str(ev.get("Eps", ""))
            is_ft = eps in ("FT", "AET", "AP") and tr1 is not None and tr2 is not None and str(tr1).isdigit() and str(tr2).isdigit()
            rec = {
                "source": "livescore",
                "league_code": code,
                "season": "2026/27",
                "date": d_str,
                "home_team": t1,
                "away_team": t2,
                "fthg": int(tr1) if is_ft else None,
                "ftag": int(tr2) if is_ft else None,
                "status": eps,
            }
            ls_all_fixtures.append(rec)
            if is_ft:
                played_c += 1
                if code in ("EGY", "SAU"):
                    mena_played_rows.append(rec)
            else:
                up_c += 1
                if code in ("EGY", "SAU"):
                    mena_upcoming_rows.append(rec)
    ls_summary[code] = (used_slug, played_c, up_c)
    if code in ("EGY", "SAU"):
        msg = f"  [OK] LiveScore {code} ({used_slug}): {played_c} played + {up_c} upcoming 2026/27 fixtures"
        print(msg)
        report_lines.append(msg)

if ls_all_fixtures:
    pd.DataFrame(ls_all_fixtures).to_parquet(RAW_LIVE / "livescore_2026_27_fixtures.parquet", index=False)

# 3B. 365Scores API: Auto-discover exact Egypt & Saudi competition IDs + fetch full current season results & schedule!
print("  [..] Querying 365Scores competitions catalog for Egypt & Saudi Arabia...")
s365_cat = fetch_json("https://webws.365scores.com/web/competitions/?appTypeId=5&langId=1&sports=1", timeout=14)
egy_id = 552
sau_id = 649
if isinstance(s365_cat, dict):
    comps = s365_cat.get("competitions") or []
    countries = {c.get("id"): (c.get("name") or "") for c in (s365_cat.get("countries") or [])}
    for comp in comps:
        cname = (comp.get("name") or "").lower()
        ctry = countries.get(comp.get("countryId"), "").lower()
        if ctry == "egypt" and "premier" in cname:
            egy_id = comp.get("id")
        if "saudi" in ctry and ("pro" in cname or "premier" in cname or "roshn" in cname):
            sau_id = comp.get("id")

for code, cid in [("EGY", egy_id), ("SAU", sau_id), ("E0", 7), ("SP1", 11), ("D1", 25), ("I1", 17), ("F1", 35)]:
    # Results + upcoming fixtures from 365Scores
    for endpoint_tag, url in [
        ("results", f"https://webws.365scores.com/web/games/results/?appTypeId=5&langId=1&competitions={cid}"),
        ("fixtures", f"https://webws.365scores.com/web/games/fixtures/?appTypeId=5&langId=1&competitions={cid}"),
        ("standings", f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&competitions={cid}"),
    ]:
        data = fetch_json(url, timeout=12)
        if not data:
            continue
        dest_dir = RAW_MENA if code in ("EGY", "SAU") else RAW_LIVE
        (dest_dir / f"365scores_{code}_{endpoint_tag}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        games = data.get("games") or []
        if code in ("EGY", "SAU") and games:
            p_cnt = 0
            u_cnt = 0
            for g in games:
                hc = g.get("homeCompetitor") or {}
                ac = g.get("awayCompetitor") or {}
                h_name = hc.get("name", "")
                a_name = ac.get("name", "")
                st_time = str(g.get("startTime") or "")[:10]
                hs = hc.get("score")
                as_ = ac.get("score")
                status_grp = g.get("statusGroup") # 4 = ended in 365scores
                if status_grp == 4 and hs is not None and as_ is not None and int(hs) >= 0 and int(as_) >= 0:
                    p_cnt += 1
                    mena_played_rows.append({
                        "source": "365scores",
                        "league_code": code,
                        "season": "2026/27",
                        "date": st_time,
                        "home_team": h_name,
                        "away_team": a_name,
                        "fthg": int(hs),
                        "ftag": int(as_),
                        "status": "FT",
                    })
                else:
                    u_cnt += 1
                    mena_upcoming_rows.append({
                        "source": "365scores",
                        "league_code": code,
                        "season": "2026/27",
                        "date": st_time,
                        "home_team": h_name,
                        "away_team": a_name,
                        "fthg": None,
                        "ftag": None,
                        "status": str(g.get("statusText") or "NS"),
                    })
            msg = f"  [OK] 365Scores {code} (id={cid}) {endpoint_tag}: {len(games)} games (played={p_cnt}, upcoming={u_cnt})"
            print(msg)
            report_lines.append(msg)

# 3C. ESPN Soccer API for Egypt (egy.1) & Saudi (ksa.1) — multi-season sweep (2019 -> 2026/27)!
print("  [..] Sweeping ESPN Soccer API for Egypt (egy.1) & Saudi Pro League (ksa.1) multi-season...")
for code, espn_slug in [("EGY", "egy.1"), ("SAU", "ksa.1")]:
    espn_played = 0
    espn_up = 0
    # Pull current standings
    st_j = fetch_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_slug}/standings", timeout=10)
    if st_j:
        (RAW_MENA / f"espn_{code}_standings.json").write_text(json.dumps(st_j, ensure_ascii=False), encoding="utf-8")
    # Pull current & historical year-by-year scoreboards in 3-month chunks (ESPN accepts YYYYMMDD-YYYYMMDD up to ~120d)
    date_windows = [
        ("20260701", "20261015"), ("20261016", "20261228"), ("20261229", "20270415"), ("20270416", "20270630"),
        ("20250701", "20251015"), ("20251016", "20260131"), ("20260201", "20260630"),
        ("20240701", "20241031"), ("20241101", "20250228"), ("20250301", "20250630"),
        ("20230701", "20231031"), ("20231101", "20240228"), ("20240301", "20240630"),
        ("20220701", "20221031"), ("20221101", "20230228"), ("20230301", "20230630"),
    ]
    def pull_espn_win(win, slug=espn_slug):
        d1, d2 = win
        return fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d1}-{d2}&limit=500", timeout=10)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(pull_espn_win, date_windows):
            if not isinstance(res, dict):
                continue
            for ev in res.get("events") or []:
                d_str = str(ev.get("date") or "")[:10]
                comp = (ev.get("competitions") or [{}])[0]
                comps = comp.get("competitors") or []
                h = next((c for c in comps if c.get("homeAway") == "home"), None)
                a = next((c for c in comps if c.get("homeAway") == "away"), None)
                if not h or not a:
                    continue
                h_name = (h.get("team") or {}).get("displayName", "")
                a_name = (a.get("team") or {}).get("displayName", "")
                completed = bool(((comp.get("status") or {}).get("type") or {}).get("completed"))
                hs = h.get("score")
                as_ = a.get("score")
                if completed and hs is not None and as_ is not None and str(hs).isdigit() and str(as_).isdigit():
                    espn_played += 1
                    mena_played_rows.append({
                        "source": "espn",
                        "league_code": code,
                        "season": str((ev.get("season") or {}).get("year", "")),
                        "date": d_str,
                        "home_team": h_name,
                        "away_team": a_name,
                        "fthg": int(hs),
                        "ftag": int(as_),
                        "status": "FT",
                    })
                else:
                    espn_up += 1
                    mena_upcoming_rows.append({
                        "source": "espn",
                        "league_code": code,
                        "season": str((ev.get("season") or {}).get("year", "")),
                        "date": d_str,
                        "home_team": h_name,
                        "away_team": a_name,
                        "fthg": None,
                        "ftag": None,
                        "status": "NS",
                    })
    msg = f"  [OK] ESPN {code} ({espn_slug}, 2022->2027): {espn_played:,} played + {espn_up:,} upcoming fixtures"
    print(msg)
    report_lines.append(msg)

# 3D. Footiqo snapshots for E0, Egypt, Saudi
for tag, url in [
    ("e0", "https://footiqo.com/database/leagues/england-premier-league/"),
    ("egy", "https://footiqo.com/database/leagues/egypt-premier-league/"),
    ("sau", "https://footiqo.com/database/leagues/saudi-arabia-pro-league/"),
]:
    fq = fetch_bytes(url, timeout=10)
    if fq and len(fq) > 1000:
        (RAW_LIVE / f"footiqo_{tag}.html").write_bytes(fq)
        report_lines.append(f"  [OK] Footiqo {tag.upper()} snapshot saved ({len(fq):,} bytes)")

# Save unified Egypt + Saudi played & upcoming Parquets + append played to all_frames
if mena_played_rows:
    mdf = pd.DataFrame(mena_played_rows)
    mdf["date"] = pd.to_datetime(mdf["date"], errors="coerce")
    mdf = mdf.dropna(subset=["date", "fthg", "ftag"])
    mdf["ftr"] = mdf.apply(lambda r: "H" if r["fthg"] > r["ftag"] else ("A" if r["fthg"] < r["ftag"] else "D"), axis=1)
    mdf["h_norm"] = mdf["home_team"].str.lower().str.strip()
    mdf["a_norm"] = mdf["away_team"].str.lower().str.strip()
    mdf["d_str"] = mdf["date"].dt.strftime("%Y-%m-%d")
    mdf = mdf.drop_duplicates(subset=["league_code", "d_str", "h_norm", "a_norm"]).drop(columns=["h_norm", "a_norm", "d_str"])
    mdf.to_parquet(RAW_MENA / "egypt_saudi_played_matches.parquet", index=False)
    all_frames.append(mdf.drop(columns=["status"], errors="ignore"))
    for lc in ("EGY", "SAU"):
        sub = mdf[mdf["league_code"] == lc]
        if len(sub) > 0:
            msg = f"  [OK] UNIFIED {lc} PLAYED: {len(sub):,} unique matches ({sub['date'].min():%Y-%m-%d} -> {sub['date'].max():%Y-%m-%d})"
            print(msg)
            report_lines.append(msg)

if mena_upcoming_rows:
    udf = pd.DataFrame(mena_upcoming_rows)
    udf = udf.drop_duplicates(subset=["league_code", "date", "home_team", "away_team"])
    udf.to_parquet(RAW_MENA / "egypt_saudi_upcoming_fixtures.parquet", index=False)
    report_lines.append(f"  [OK] UNIFIED EGY+SAU UPCOMING FIXTURES: {len(udf):,} scheduled matches")

# ----------------------------------------------------------------------------
# SOURCE 4: DOWNLOAD REAL CLUB CRESTS & LEAGUE BADGES FOR EGYPT + SAUDI
# ----------------------------------------------------------------------------
print("\n=== [Harvest 4/5] Fetching real official crests for Egypt & Saudi clubs + leagues ===")
badges_clubs = FE / "public" / "badges" / "clubs"
badges_leagues = FE / "public" / "badges" / "leagues"
badges_clubs.mkdir(parents=True, exist_ok=True)
badges_leagues.mkdir(parents=True, exist_ok=True)

MENA_CLUBS_QUERY = [
    ("al-ahly", "Al Ahly"),
    ("zamalek", "Zamalek"),
    ("pyramids", "Pyramids FC"),
    ("al-masry", "Al Masry"),
    ("ismaily", "Ismaily"),
    ("ceramica-cleopatra", "Ceramica Cleopatra"),
    ("al-hilal", "Al-Hilal"),
    ("al-nassr", "Al-Nassr"),
    ("al-ittihad", "Al-Ittihad"),
    ("al-ahli-saudi", "Al-Ahli Saudi"),
    ("al-shabab", "Al-Shabab"),
    ("al-qadsiah", "Al Qadsiah"),
]

crest_ok = 0
for slug, qname in MENA_CLUBS_QUERY:
    dest = badges_clubs / f"{slug}.png"
    if dest.exists() and dest.stat().st_size > 1000:
        crest_ok += 1
        continue
    res = fetch_json(f"https://www.thesportsdb.com/api/v1/json/3/searchteams.php?t={urllib.parse.quote(qname)}", timeout=8)
    teams = (res or {}).get("teams") or []
    badge_url = None
    for t in teams:
        if (t.get("strSport") or "").lower() == "soccer" and t.get("strBadge"):
            badge_url = t["strBadge"]
            break
    if badge_url:
        img = fetch_bytes(badge_url, timeout=10)
        if img and len(img) > 500:
            dest.write_bytes(img)
            crest_ok += 1

for lcode, lid in [("EGY", "4639"), ("SAU", "4668")]:
    dest = badges_leagues / f"{lcode}.png"
    if not dest.exists() or dest.stat().st_size < 1000:
        res = fetch_json(f"https://www.thesportsdb.com/api/v1/json/3/lookupleague.php?id={lid}", timeout=8)
        lg = ((res or {}).get("leagues") or [{}])[0]
        burl = lg.get("strBadge")
        if burl:
            img = fetch_bytes(burl, timeout=10)
            if img and len(img) > 500:
                dest.write_bytes(img)

report_lines.append(f"  [OK] Downloaded/verified {crest_ok}/{len(MENA_CLUBS_QUERY)} Egyptian & Saudi club crests + EGY/SAU league badges")

# ----------------------------------------------------------------------------
# SOURCE 5: BUILD UNIFIED PURE-FOOTBALL MASTER PARQUET + DUMP MAP FILES FOR NEXT STEP
# ----------------------------------------------------------------------------
print("\n=== [Harvest 5/5] Writing unified Pure-Football Master Parquet + Inspection Context ===")
if all_frames:
    combined = pd.concat(all_frames, ignore_index=True)
    combined["date_str"] = combined["date"].dt.strftime("%Y-%m-%d")
    combined["home_norm"] = combined["home_team"].str.lower().str.strip()
    combined["away_norm"] = combined["away_team"].str.lower().str.strip()
    prio_map = {"football-data.co.uk": 0, "365scores": 1, "livescore": 2, "espn": 3, "engsoccerdata": 4}
    combined["prio"] = combined["source"].map(prio_map).fillna(5)
    combined = combined.sort_values(["date", "prio"]).drop_duplicates(
        subset=["league_code", "date_str", "home_norm", "away_norm"], keep="first"
    )
    combined = combined.drop(columns=["date_str", "home_norm", "away_norm", "prio"]).reset_index(drop=True)
    master_pq = OUT_DIR / "extended_matches_1888_2026.parquet"
    combined.to_parquet(master_pq, index=False)

    pre_95 = int((combined["date"] < "1995-07-01").sum())
    s_2627 = int((combined["date"] >= "2026-07-01").sum())
    summary = (
        f"\n[OK] UNIFIED MASTER PURE-FOOTBALL PARQUET: {len(combined):,} unique matches "
        f"({combined['date'].min():%Y-%m-%d} -> {combined['date'].max():%Y-%m-%d}) "
        f"across {combined['league_code'].nunique()} leagues -> {master_pq}\n"
        f"  - Pre-1995/96 historical (1888->1995): {pre_95:,}\n"
        f"  - Current 2026/27 live season (Jul->Dec 2026): {s_2627:,}"
    )
    print(summary)
    report_lines.append(summary)

# Append exact ObservatoryMap.tsx, atlasData.ts, types.ts & silver schema so our next Overpower Map upgrade is 100% zero-error
report_lines.append("\n" + "=" * 90)
report_lines.append("=== SILVER PARQUET SCHEMA & PIPELINE FILES ===")
silver_dir = ROOT / "artifacts" / "silver" / "matches"
for pq in sorted(silver_dir.rglob("*.parquet"))[:2]:
    try:
        sdf = pd.read_parquet(pq)
        report_lines.append(f"Silver: {pq.relative_to(ROOT)} | rows={len(sdf):,} | cols={list(sdf.columns)}")
    except Exception as e:
        report_lines.append(f"Silver err: {e}")

for rel in ["frontend/src/lib/types.ts", "frontend/src/lib/atlasData.ts", "frontend/src/components/ObservatoryMap.tsx"]:
    p = ROOT / rel
    if p.exists():
        report_lines.append(f"\n=== FILE: {rel} ===")
        report_lines.append(p.read_text(encoding="utf-8"))

REPORT_PATH.write_text("\n".join(report_lines), encoding="utf-8", newline="\n")
print(f"\n[OK] Complete report saved to Desktop: {REPORT_PATH}")