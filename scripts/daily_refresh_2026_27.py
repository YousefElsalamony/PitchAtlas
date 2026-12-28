"""
PitchAtlas Full-History + Daily 2026/27 Live Refresh Pipeline
- Merges ALL historical archives:
    * Core 38-league Gold Parquet (artifacts/gold/matches_enriched.parquet)
    * Historical Founding-Era Archives (England 1888+, Spain 1929+, Italy 1929+, Germany 1963+, Holland 1956+)
    * Full Egypt (1948-2026) & Saudi Arabia (1976-2026) RSSSF + Live archives
    * Fresh 2026/27 season matches up to TODAY from football-data.co.uk (2627) + ESPN + LiveScore
- Rebuilds unified Parquet + all_league_dossiers.json (Backend Gold & Frontend Public)
- Resolves & downloads missing club crests across all 40 leagues (incl. football-data abbreviations)
Can be run anytime (or daily via Windows Task Scheduler / POST /expansion/refresh).
"""
from __future__ import annotations

import concurrent.futures
import io
import json
import re
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\Zewail City\Year 2\Semester 1\PitchAtlas")
FE = ROOT / "frontend"
EXP_GOLD = ROOT / "artifacts" / "gold" / "expansion"
HIST_CACHE = ROOT / "data" / "external_harvest" / "founding_era"
LIVE_2627_DIR = ROOT / "data" / "external_harvest" / "live_2026_27"
CLUB_DIR = FE / "public" / "badges" / "clubs"
MANIFEST_TS = FE / "src" / "lib" / "badgeManifest.ts"
MENA_LIVE_JSON = FE / "public" / "data" / "mena_live_2026_27.json"
MENA_HIST_PQ = EXP_GOLD / "mena_historical_matches.parquet"
DOSSIERS_GOLD = EXP_GOLD / "all_league_dossiers.json"
DOSSIERS_PUB = FE / "public" / "data" / "all_league_dossiers.json"
PAYLOADS_GOLD = EXP_GOLD / "expansion_payloads.json"

for d in (EXP_GOLD, HIST_CACHE, LIVE_2627_DIR, CLUB_DIR, DOSSIERS_PUB.parent):
    d.mkdir(parents=True, exist_ok=True)

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "*/*",
}

def fetch_bytes(url: str, timeout: int = 14) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status == 200:
                return r.read()
    except Exception:
        return None
    return None

def fetch_json(url: str, timeout: int = 12):
    raw = fetch_bytes(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None

def norm_strict(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    s = s.lower().replace("&", " and ").replace("'", "").replace(".", " ").replace("-", " ").replace("/", " ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def slugify(name: str) -> str:
    return re.sub(r"-+", "-", norm_strict(name).replace(" ", "-")).strip("-") or "club"

# Canonical team-name unification so historical (engsoccerdata/RSSSF), core (football-data),
# and live (ESPN/LiveScore) records merge into ONE consistent club identity per league!
TEAM_CANON_GLOBAL = {
    # Spain (SP1)
    "ath madrid": "Atletico Madrid", "atletico madrid": "Atletico Madrid", "atletico de madrid": "Atletico Madrid", "club atletico de madrid": "Atletico Madrid",
    "ath bilbao": "Athletic Club", "athletic bilbao": "Athletic Club", "athletic club": "Athletic Club",
    "betis": "Real Betis", "real betis": "Real Betis", "real betis balompie": "Real Betis",
    "sociedad": "Real Sociedad", "real sociedad": "Real Sociedad",
    "espanol": "Espanyol", "espanyol": "Espanyol", "rcd espanyol": "Espanyol", "espanyol barcelona": "Espanyol",
    "vallecano": "Rayo Vallecano", "rayo vallecano": "Rayo Vallecano",
    "celta": "Celta Vigo", "celta vigo": "Celta Vigo", "rc celta": "Celta Vigo", "celta de vigo": "Celta Vigo",
    "alaves": "Deportivo Alaves", "deportivo alaves": "Deportivo Alaves",
    "real madrid": "Real Madrid", "barcelona": "Barcelona", "fc barcelona": "Barcelona",
    "sevilla": "Sevilla", "sevilla fc": "Sevilla", "valencia": "Valencia", "valencia cf": "Valencia",
    "villarreal": "Villarreal", "villarreal cf": "Villarreal", "mallorca": "Mallorca", "rcd mallorca": "Mallorca",
    "osasuna": "Osasuna", "ca osasuna": "Osasuna", "getafe": "Getafe", "getafe cf": "Getafe",
    "girona": "Girona", "girona fc": "Girona", "las palmas": "Las Palmas", "ud las palmas": "Las Palmas",
    "leganes": "Leganes", "cd leganes": "Leganes", "valladolid": "Real Valladolid", "real valladolid": "Real Valladolid",
    "elche": "Elche", "elche cf": "Elche", "levante": "Levante", "levante ud": "Levante",
    "oviedo": "Real Oviedo", "real oviedo": "Real Oviedo", "almeria": "Almeria", "cadiz": "Cadiz", "granada": "Granada",
    "coruna": "Deportivo La Coruna", "deportivo la coruna": "Deportivo La Coruna", "la coruna": "Deportivo La Coruna",
    "zaragoza": "Real Zaragoza", "real zaragoza": "Real Zaragoza", "sp gijon": "Sporting Gijon", "sporting gijon": "Sporting Gijon",
    "santander": "Racing Santander", "racing santander": "Racing Santander", "malaga": "Malaga", "eibar": "Eibar",
    # England (E0/E1)
    "man united": "Manchester United", "manchester united": "Manchester United", "man utd": "Manchester United",
    "man city": "Manchester City", "manchester city": "Manchester City",
    "nottm forest": "Nottingham Forest", "nott m forest": "Nottingham Forest", "nottingham forest": "Nottingham Forest",
    "wolves": "Wolverhampton Wanderers", "wolverhampton": "Wolverhampton Wanderers", "wolverhampton wanderers": "Wolverhampton Wanderers",
    "west ham": "West Ham United", "west ham united": "West Ham United",
    "newcastle": "Newcastle United", "newcastle united": "Newcastle United",
    "tottenham": "Tottenham Hotspur", "tottenham hotspur": "Tottenham Hotspur", "spurs": "Tottenham Hotspur",
    "brighton": "Brighton & Hove Albion", "brighton and hove albion": "Brighton & Hove Albion", "brighton hove albion": "Brighton & Hove Albion",
    "leicester": "Leicester City", "leicester city": "Leicester City",
    "ipswich": "Ipswich Town", "ipswich town": "Ipswich Town",
    "leeds": "Leeds United", "leeds united": "Leeds United",
    "bournemouth": "AFC Bournemouth", "afc bournemouth": "AFC Bournemouth",
    "sheffield united": "Sheffield United", "sheffield utd": "Sheffield United",
    "west brom": "West Bromwich Albion", "west bromwich albion": "West Bromwich Albion",
    "blackburn": "Blackburn Rovers", "blackburn rovers": "Blackburn Rovers",
    "bolton": "Bolton Wanderers", "bolton wanderers": "Bolton Wanderers",
    "norwich": "Norwich City", "norwich city": "Norwich City",
    "coventry": "Coventry City", "coventry city": "Coventry City",
    "derby": "Derby County", "derby county": "Derby County",
    "luton": "Luton Town", "luton town": "Luton Town",
    "burnley": "Burnley", "sunderland": "Sunderland", "crystal palace": "Crystal Palace",
    "aston villa": "Aston Villa", "arsenal": "Arsenal", "chelsea": "Chelsea", "liverpool": "Liverpool",
    "everton": "Everton", "fulham": "Fulham", "brentford": "Brentford", "southampton": "Southampton",
    # Germany (D1)
    "bayern munich": "Bayern Munich", "fc bayern munich": "Bayern Munich", "bayern munchen": "Bayern Munich",
    "dortmund": "Borussia Dortmund", "borussia dortmund": "Borussia Dortmund",
    "leverkusen": "Bayer Leverkusen", "bayer leverkusen": "Bayer Leverkusen", "bayer 04 leverkusen": "Bayer Leverkusen",
    "ein frankfurt": "Eintracht Frankfurt", "eintracht frankfurt": "Eintracht Frankfurt",
    "m gladbach": "Borussia Monchengladbach", "mgladbach": "Borussia Monchengladbach", "borussia monchengladbach": "Borussia Monchengladbach", "borussia mgladbach": "Borussia Monchengladbach",
    "rb leipzig": "RB Leipzig", "leipzig": "RB Leipzig",
    "stuttgart": "VfB Stuttgart", "vfb stuttgart": "VfB Stuttgart",
    "freiburg": "SC Freiburg", "sc freiburg": "SC Freiburg",
    "werder bremen": "Werder Bremen", "sv werder bremen": "Werder Bremen",
    "wolfsburg": "VfL Wolfsburg", "vfl wolfsburg": "VfL Wolfsburg",
    "augsburg": "FC Augsburg", "fc augsburg": "FC Augsburg",
    "mainz": "Mainz 05", "mainz 05": "Mainz 05", "fsv mainz 05": "Mainz 05", "1 fsv mainz 05": "Mainz 05",
    "hoffenheim": "TSG Hoffenheim", "tsg hoffenheim": "TSG Hoffenheim", "tsg 1899 hoffenheim": "TSG Hoffenheim",
    "union berlin": "Union Berlin", "1 fc union berlin": "Union Berlin", "fc union berlin": "Union Berlin",
    "fc koln": "1. FC Koln", "koln": "1. FC Koln", "1 fc koln": "1. FC Koln", "cologne": "1. FC Koln",
    "st pauli": "St. Pauli", "fc st pauli": "St. Pauli",
    "heidenheim": "Heidenheim", "1 fc heidenheim": "Heidenheim", "1 fc heidenheim 1846": "Heidenheim",
    "bochum": "VfL Bochum", "vfl bochum": "VfL Bochum",
    "holstein kiel": "Holstein Kiel", "kiel": "Holstein Kiel",
    "hamburg": "Hamburger SV", "hamburger sv": "Hamburger SV",
    "schalke 04": "Schalke 04", "fc schalke 04": "Schalke 04", "hertha": "Hertha Berlin", "hertha bsc": "Hertha Berlin",
    # Italy (I1)
    "inter": "Inter Milan", "inter milan": "Inter Milan", "internazionale": "Inter Milan", "fc internazionale milano": "Inter Milan",
    "milan": "AC Milan", "ac milan": "AC Milan",
    "juventus": "Juventus", "napoli": "Napoli", "ssc napoli": "Napoli",
    "roma": "AS Roma", "as roma": "AS Roma", "lazio": "Lazio", "ss lazio": "Lazio",
    "atalanta": "Atalanta", "fiorentina": "Fiorentina", "acf fiorentina": "Fiorentina",
    "bologna": "Bologna", "torino": "Torino", "udinese": "Udinese", "genoa": "Genoa",
    "cagliari": "Cagliari", "empoli": "Empoli", "lecce": "Lecce", "parma": "Parma",
    "verona": "Hellas Verona", "hellas verona": "Hellas Verona", "como": "Como", "como 1907": "Como",
    "monza": "Monza", "venezia": "Venezia", "sassuolo": "Sassuolo", "pisa": "Pisa", "cremonese": "Cremonese",
    # France (F1)
    "paris sg": "Paris Saint-Germain", "paris saint germain": "Paris Saint-Germain", "psg": "Paris Saint-Germain",
    "marseille": "Marseille", "olympique marseille": "Marseille", "olympique de marseille": "Marseille",
    "lyon": "Lyon", "olympique lyonnais": "Lyon", "monaco": "AS Monaco", "as monaco": "AS Monaco",
    "lille": "Lille", "losc lille": "Lille", "nice": "Nice", "ogc nice": "Nice",
    "lens": "RC Lens", "rc lens": "RC Lens", "rennes": "Rennes", "stade rennais": "Rennes",
    "strasbourg": "Strasbourg", "rc strasbourg": "Strasbourg", "brest": "Brest", "stade brestois": "Brest",
    "toulouse": "Toulouse", "nantes": "Nantes", "fc nantes": "Nantes", "reims": "Reims", "stade de reims": "Reims",
    "montpellier": "Montpellier", "auxerre": "Auxerre", "aj auxerre": "Auxerre",
    "angers": "Angers", "le havre": "Le Havre", "st etienne": "Saint-Etienne", "as saint etienne": "Saint-Etienne",
    "lorient": "Lorient", "metz": "Metz", "paris fc": "Paris FC",
    # Portugal / Netherlands / Belgium / Brazil / Egypt / Saudi
    "sp lisbon": "Sporting CP", "sporting cp": "Sporting CP", "sporting lisbon": "Sporting CP",
    "sp braga": "SC Braga", "sc braga": "SC Braga", "braga": "SC Braga",
    "porto": "FC Porto", "fc porto": "FC Porto", "benfica": "Benfica", "sl benfica": "Benfica",
    "psv eindhoven": "PSV Eindhoven", "psv": "PSV Eindhoven", "ajax": "Ajax", "feyenoord": "Feyenoord",
    "az alkmaar": "AZ Alkmaar", "twente": "FC Twente", "utrecht": "FC Utrecht",
    "st gilloise": "Union Saint-Gilloise", "union saint gilloise": "Union Saint-Gilloise", "club brugge": "Club Brugge",
    "flamengo rj": "Flamengo", "flamengo": "Flamengo", "botafogo rj": "Botafogo", "botafogo": "Botafogo",
    "univ craiova": "Universitatea Craiova", "universitatea craiova": "Universitatea Craiova",
    "ahly": "Al Ahly", "al ahly": "Al Ahly", "zamalek": "Zamalek", "pyramids": "Pyramids FC", "pyramids fc": "Pyramids FC",
    "hilal": "Al Hilal", "al hilal": "Al Hilal", "nassr": "Al Nassr", "al nassr": "Al Nassr",
    "ahli": "Al Ahli", "al ahli": "Al Ahli", "ittihad": "Al Ittihad", "al ittihad": "Al Ittihad",
}

def canon_team_name(name: str) -> str:
    raw = str(name or "").strip()
    ns = norm_strict(raw)
    if ns in TEAM_CANON_GLOBAL:
        return TEAM_CANON_GLOBAL[ns]
    return raw

def infer_season_label(dt: pd.Timestamp, code: str) -> str:
    # Calendar-year leagues (Brazil, Argentina, USA, Japan, China, Norway, Sweden, Finland, Ireland)
    cal_leagues = {"BRA", "ARG", "USA", "JPN", "CHN", "NOR", "SWE", "FIN", "IRL"}
    if code in cal_leagues:
        return str(dt.year)
    if dt.month >= 7:
        return f"{dt.year}/{str(dt.year + 1)[-2:]}"
    return f"{dt.year - 1}/{str(dt.year)[-2:]}"

# ----------------------------------------------------------------------------
# 1. DOWNLOAD FOUNDING-ERA HISTORICAL ARCHIVES (engsoccerdata: E0 1888, SP1 1929, I1 1929, D1 1963, N1 1956)
# ----------------------------------------------------------------------------
print("  [1/5] Checking Founding-Era Historical Archives (England 1888+, Spain 1929+, Italy 1929+, Germany 1963+, Holland 1956+)...")
FOUNDING_URLS = {
    "E0": ("england.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/england.csv", "tier==1"),
    "E1": ("england.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/england.csv", "tier==2"),
    "SP1": ("spain.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/spain.csv", None),
    "I1": ("italy.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/italy.csv", None),
    "D1": ("germany.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/germany.csv", None),
    "N1": ("holland.csv", "https://raw.githubusercontent.com/jalapic/engsoccerdata/master/data-raw/holland.csv", None),
}

# Download each unique CSV once and cache locally
downloaded_files: set[str] = set()
for _code, (fname, url, _flt) in FOUNDING_URLS.items():
    dest = HIST_CACHE / fname
    if dest.exists() and dest.stat().st_size > 10000:
        downloaded_files.add(fname)
        continue
    if fname not in downloaded_files:
        raw = fetch_bytes(url, timeout=25)
        if raw and len(raw) > 10000 and b"," in raw[:300]:
            dest.write_bytes(raw)
            downloaded_files.add(fname)
            print(f"      [OK] Cached founding-era archive: {fname} ({len(raw):,} bytes)")

founding_frames = []
for code, (fname, _url, flt) in FOUNDING_URLS.items():
    p = HIST_CACHE / fname
    if not p.exists():
        continue
    try:
        df = pd.read_csv(p, low_memory=False)
        cols = {c.lower(): c for c in df.columns}
        if flt == "tier==1" and "tier" in cols:
            df = df[pd.to_numeric(df[cols["tier"]], errors="coerce") == 1]
        elif flt == "tier==2" and "tier" in cols:
            df = df[pd.to_numeric(df[cols["tier"]], errors="coerce") == 2]
        elif "tier" in cols and code in ("SP1", "I1", "D1", "N1"):
            df = df[pd.to_numeric(df[cols["tier"]], errors="coerce") == 1]
        c_dt = cols.get("date")
        c_ht = cols.get("home")
        c_at = cols.get("visitor") or cols.get("away")
        c_hg = cols.get("hgoal") or cols.get("fthg")
        c_ag = cols.get("vgoal") or cols.get("agoal") or cols.get("ftag")
        if all([c_dt, c_ht, c_at, c_hg, c_ag]):
            sub = pd.DataFrame({
                "league_code": code,
                "date": pd.to_datetime(df[c_dt], errors="coerce"),
                "home_team": df[c_ht].astype(str).map(canon_team_name),
                "away_team": df[c_at].astype(str).map(canon_team_name),
                "fthg": pd.to_numeric(df[c_hg], errors="coerce"),
                "ftag": pd.to_numeric(df[c_ag], errors="coerce"),
                "priority": 1,
            }).dropna(subset=["date", "fthg", "ftag"])
            founding_frames.append(sub)
            print(f"      [OK] {code} founding era: {len(sub):,} matches ({sub['date'].min():%Y-%m-%d} -> {sub['date'].max():%Y-%m-%d})")
    except Exception as ex:
        print(f"      [WARN] Could not parse {fname} for {code}: {ex}")

# ----------------------------------------------------------------------------
# 2. FETCH LIVE 2026/27 PLAYED MATCHES UP TO TODAY (football-data.co.uk/2627 + ESPN)
# ----------------------------------------------------------------------------
today_str = datetime.now().strftime("%Y%m%d")
print(f"\n  [2/5] Pulling LIVE 2026/27 Matches Up To Today ({datetime.now():%Y-%m-%d}) across European & Global Leagues...")
live_frames = []

FD_CODES = [
    "E0", "E1", "E2", "E3", "EC",
    "SC0", "SC1", "SC2", "SC3",
    "D1", "D2", "I1", "I2", "SP1", "SP2", "F1", "F2",
    "N1", "B1", "P1", "T1", "G1",
]

def pull_fd_2627(code: str):
    url = f"https://www.football-data.co.uk/mmz4281/2627/{code}.csv"
    raw = fetch_bytes(url, timeout=10)
    if not raw or len(raw) < 200 or b"HomeTeam" not in raw[:500]:
        return code, None
    try:
        df = pd.read_csv(io.BytesIO(raw), low_memory=False)
        if not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(df.columns):
            return code, None
        dt = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
        sub = pd.DataFrame({
            "league_code": code,
            "date": dt,
            "home_team": df["HomeTeam"].astype(str).map(canon_team_name),
            "away_team": df["AwayTeam"].astype(str).map(canon_team_name),
            "fthg": pd.to_numeric(df["FTHG"], errors="coerce"),
            "ftag": pd.to_numeric(df["FTAG"], errors="coerce"),
            "priority": 3,
        }).dropna(subset=["date", "fthg", "ftag"])
        return code, sub
    except Exception:
        return code, None

fd_hits = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
    for code, sub in ex.map(pull_fd_2627, FD_CODES):
        if sub is not None and len(sub) > 0:
            live_frames.append(sub)
            fd_hits += 1
            print(f"      [OK] football-data 2627 {code}: {len(sub)} matches (latest {sub['date'].max():%Y-%m-%d})")

# Also pull ESPN 2026/27 Scoreboards (Aug 2026 -> Today) for all major leagues (covers any league football-data doesn't update yet + BRA/ARG/USA/MEX/JPN/EGY/SAU!)
ESPN_LEAGUES = [
    ("E0", "eng.1"), ("E1", "eng.2"), ("E2", "eng.3"), ("E3", "eng.4"),
    ("SP1", "esp.1"), ("SP2", "esp.2"), ("D1", "ger.1"), ("D2", "ger.2"),
    ("I1", "ita.1"), ("I2", "ita.2"), ("F1", "fra.1"), ("F2", "fra.2"),
    ("N1", "ned.1"), ("P1", "por.1"), ("B1", "bel.1"), ("T1", "tur.1"),
    ("SC0", "sco.1"), ("G1", "gre.1"), ("AUT", "aut.1"), ("SWZ", "sui.1"),
    ("DEN", "den.1"), ("POL", "pol.1"), ("ROU", "rou.1"), ("RUS", "rus.1"),
    ("BRA", "bra.1"), ("ARG", "arg.1"), ("USA", "usa.1"), ("MEX", "mex.1"),
    ("JPN", "jpn.1"), ("CHN", "chn.1"), ("NOR", "nor.1"), ("SWE", "swe.1"),
    ("EGY", "egy.1"), ("SAU", "ksa.1"),
]

# Split 2026/27 season into monthly chunks so ESPN returns EVERY match (limit=500 per chunk)
MONTH_WINDOWS = [
    ("20260701", "20260831"),
    ("20260901", "20261031"),
    ("20261101", today_str),
]

espn_team_logos: dict[str, str] = {}

def pull_espn_chunk(job):
    code, slug, d1, d2 = job
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d1}-{d2}&limit=500"
    j = fetch_json(url, timeout=10)
    rows = []
    logos = {}
    if isinstance(j, dict):
        for ev in j.get("events") or []:
            d_str = str(ev.get("date") or "")[:10]
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            for c in comps:
                tm = c.get("team") or {}
                nm = str(tm.get("displayName") or "").strip()
                lg_url = str(tm.get("logo") or "").strip()
                if nm and lg_url:
                    logos[norm_strict(nm)] = lg_url
                    logos[norm_strict(canon_team_name(nm))] = lg_url
            if not bool(((comp.get("status") or {}).get("type") or {}).get("completed")):
                continue
            h = next((c for c in comps if c.get("homeAway") == "home"), None)
            a = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not h or not a:
                continue
            hs, as_ = h.get("score"), a.get("score")
            if str(hs).isdigit() and str(as_).isdigit():
                rows.append({
                    "league_code": code,
                    "date": d_str,
                    "home_team": canon_team_name((h.get("team") or {}).get("displayName", "")),
                    "away_team": canon_team_name((a.get("team") or {}).get("displayName", "")),
                    "fthg": int(hs),
                    "ftag": int(as_),
                    "priority": 4,
                })
    return code, rows, logos

espn_jobs = [(c, s, d1, d2) for c, s in ESPN_LEAGUES for d1, d2 in MONTH_WINDOWS]
espn_rows = []
espn_counts: dict[str, int] = {}
with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
    for code, rows, logos in ex.map(pull_espn_chunk, espn_jobs):
        espn_rows.extend(rows)
        espn_counts[code] = espn_counts.get(code, 0) + len(rows)
        espn_team_logos.update(logos)

if espn_rows:
    edf = pd.DataFrame(espn_rows)
    edf["date"] = pd.to_datetime(edf["date"], errors="coerce")
    edf = edf.dropna(subset=["date", "fthg", "ftag"])
    live_frames.append(edf)
    active_espn = sum(1 for v in espn_counts.values() if v > 0)
    print(f"      [OK] ESPN 2026/27 Live Sync: {len(edf):,} played matches across {active_espn} leagues (plus {len(espn_team_logos)} club logo URLs!)")
    for sample_c in ("SP1", "E0", "D1", "I1", "F1", "EGY", "SAU", "BRA"):
        if espn_counts.get(sample_c, 0) > 0:
            sub_e = edf[edf["league_code"] == sample_c]
            print(f"           ESPN {sample_c}: {len(sub_e)} matches (latest {sub_e['date'].max():%Y-%m-%d})")

# ----------------------------------------------------------------------------
# 3. MERGE ALL SOURCES: FOUNDING ERA + CORE 38-LEAGUE PARQUET + FULL MENA (1948/1976) + LIVE 2026/27
# ----------------------------------------------------------------------------
print("\n  [3/5] Merging ALL Historical & Live Sources into Unified 40-League Gold Archive...")
all_frames = []

# A) Core 38-league Gold Parquet
core_pq = ROOT / "artifacts" / "gold" / "matches_enriched.parquet"
if core_pq.exists():
    cdf = pd.read_parquet(core_pq)
    cols = {c.lower(): c for c in cdf.columns}
    core_std = pd.DataFrame({
        "league_code": cdf[cols.get("league_code", "league_code")].astype(str).str.strip(),
        "date": pd.to_datetime(cdf[cols.get("date", "date")], errors="coerce"),
        "home_team": cdf[cols.get("home_team", "home_team")].astype(str).map(canon_team_name),
        "away_team": cdf[cols.get("away_team", "away_team")].astype(str).map(canon_team_name),
        "fthg": pd.to_numeric(cdf[cols.get("fthg") or cols.get("home_goals")], errors="coerce"),
        "ftag": pd.to_numeric(cdf[cols.get("ftag") or cols.get("away_goals")], errors="coerce"),
        "priority": 2,
    }).dropna(subset=["date", "fthg", "ftag"])
    all_frames.append(core_std)
    print(f"      [OK] Core Gold Parquet: {len(core_std):,} matches across {core_std['league_code'].nunique()} leagues")

# B) Founding-era archives (1888 / 1929 / 1956 / 1963)
all_frames.extend(founding_frames)

# C) Full Egypt (1948-2026) & Saudi (1976-2026) Historical Parquet!
if MENA_HIST_PQ.exists():
    mhdf = pd.read_parquet(MENA_HIST_PQ)
    m_std = pd.DataFrame({
        "league_code": mhdf["league_code"].astype(str).str.strip(),
        "date": pd.to_datetime(mhdf["date"], errors="coerce"),
        "home_team": mhdf["home_team"].astype(str).map(canon_team_name),
        "away_team": mhdf["away_team"].astype(str).map(canon_team_name),
        "fthg": pd.to_numeric(mhdf["fthg"], errors="coerce"),
        "ftag": pd.to_numeric(mhdf["ftag"], errors="coerce"),
        "priority": 2,
    }).dropna(subset=["date", "fthg", "ftag"])
    all_frames.append(m_std)
    print(f"      [OK] Full Egypt (1948+) & Saudi (1976+) Parquet: {len(m_std):,} matches")

# D) Live 2026/27 fresh matches (highest priority!)
all_frames.extend(live_frames)

unified = pd.concat(all_frames, ignore_index=True)
unified["fthg"] = unified["fthg"].astype(int)
unified["ftag"] = unified["ftag"].astype(int)
unified["d_str"] = unified["date"].dt.strftime("%Y-%m-%d")
unified["hn"] = unified["home_team"].map(norm_strict)
unified["an"] = unified["away_team"].map(norm_strict)
unified = unified.sort_values(["priority", "date"], ascending=[False, True])
unified = unified.drop_duplicates(subset=["league_code", "d_str", "hn", "an"], keep="first")
# Also dedupe exact same match within +/- 1 day (timezone difference between ESPN UTC & local European date!)
unified = unified.sort_values(["league_code", "hn", "an", "date"])
prev_same = (
    (unified["league_code"] == unified["league_code"].shift(1))
    & (unified["hn"] == unified["hn"].shift(1))
    & (unified["an"] == unified["an"].shift(1))
    & ((unified["date"] - unified["date"].shift(1)).abs() <= pd.Timedelta(days=2))
)
unified = unified[~prev_same].sort_values("date").drop(columns=["d_str", "hn", "an", "priority"]).reset_index(drop=True)
unified["season"] = [infer_season_label(dt, c) for dt, c in zip(unified["date"], unified["league_code"])]

unified.to_parquet(EXP_GOLD / "all_40_leagues_unified_history.parquet", index=False)
print(f"      [OK] UNIFIED 40-LEAGUE GOLD ARCHIVE: {len(unified):,} unique matches across {unified['league_code'].nunique()} leagues!")

# ----------------------------------------------------------------------------
# 4. REBUILD ALL 40 LEAGUE DOSSIERS (CURRENT 2026/27 STANDINGS + FULL HISTORICAL ELO + RECENT)
# ----------------------------------------------------------------------------
print("\n  [4/5] Computing Live 2026/27 Standings & Full-History Elo for All 40 Leagues...")
mena_live = json.loads(MENA_LIVE_JSON.read_text(encoding="utf-8")) if MENA_LIVE_JSON.exists() else {}

def compute_standings(df_s: pd.DataFrame) -> list[dict]:
    tbl: dict[str, dict] = {}
    for _, r in df_s.iterrows():
        h, a = str(r["home_team"]), str(r["away_team"])
        hg, ag = int(r["fthg"]), int(r["ftag"])
        for t in (h, a):
            if t not in tbl:
                tbl[t] = {"team": t, "played": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0}
        tbl[h]["played"] += 1
        tbl[a]["played"] += 1
        tbl[h]["gf"] += hg
        tbl[h]["ga"] += ag
        tbl[a]["gf"] += ag
        tbl[a]["ga"] += hg
        if hg > ag:
            tbl[h]["w"] += 1
            tbl[h]["pts"] += 3
            tbl[a]["l"] += 1
        elif hg < ag:
            tbl[a]["w"] += 1
            tbl[a]["pts"] += 3
            tbl[h]["l"] += 1
        else:
            tbl[h]["d"] += 1
            tbl[a]["d"] += 1
            tbl[h]["pts"] += 1
            tbl[a]["pts"] += 1
    rows = []
    for v in tbl.values():
        v["gd"] = v["gf"] - v["ga"]
        rows.append(v)
    rows.sort(key=lambda x: (-x["pts"], -x["gd"], -x["gf"], x["team"]))
    return rows

def compute_historical_elo(sub: pd.DataFrame) -> list[dict]:
    elo: dict[str, float] = {}
    cnt: dict[str, int] = {}
    for _, r in sub.iterrows():
        h, a = str(r["home_team"]), str(r["away_team"])
        hg, ag = int(r["fthg"]), int(r["ftag"])
        rh, ra = elo.get(h, 1500.0), elo.get(a, 1500.0)
        we = 1.0 / (1.0 + 10.0 ** ((ra - (rh + 55.0)) / 400.0))
        sh = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        gm = 1.0 if gd <= 1 else (1.5 if gd == 2 else (11.0 + gd) / 8.0)
        d = 22.0 * gm * (sh - we)
        elo[h] = rh + d
        elo[a] = ra - d
        cnt[h] = cnt.get(h, 0) + 1
        cnt[a] = cnt.get(a, 0) + 1
    min_g = max(15, min(40, len(sub) // 80))
    top = sorted(
        [{"team": t, "elo": round(v, 1), "matches": cnt[t]} for t, v in elo.items() if cnt.get(t, 0) >= min_g],
        key=lambda x: -x["elo"],
    )[:8]
    return top

dossiers: dict[str, dict] = {}
all_standing_clubs: set[str] = set()

for code, sub in unified.groupby("league_code"):
    sub = sub.sort_values("date")
    seasons_order = sub.groupby("season")["date"].max().sort_values()
    latest_season = str(seasons_order.index[-1])
    df_latest = sub[sub["season"] == latest_season]
    if len(df_latest) < 8 and len(seasons_order) > 1:
        latest_season = str(seasons_order.index[-2])
        df_latest = sub[sub["season"] == latest_season]

    standings = compute_standings(df_latest)
    hist_elo = compute_historical_elo(sub)
    recent_df = sub.tail(8).iloc[::-1]
    recent = [
        {"date": r["date"].strftime("%Y-%m-%d"), "home": str(r["home_team"]), "away": str(r["away_team"]), "hg": int(r["fthg"]), "ag": int(r["ftag"])}
        for _, r in recent_df.iterrows()
    ]
    as_of = df_latest["date"].max().strftime("%Y-%m-%d")

    # For EGY/SAU, prefer live-scraped 2026/27 table if it has newer/richer standings
    if code in mena_live and mena_live[code].get("table"):
        md = mena_live[code]
        if len(md["table"]) >= len(standings):
            standings = [{**r, "team": canon_team_name(r["team"])} for r in md["table"]]
            as_of = max(as_of, str(md.get("as_of_date", as_of)))
            latest_season = "2026/27"

    for row in standings:
        all_standing_clubs.add(row["team"])
    for row in hist_elo:
        all_standing_clubs.add(row["team"])

    dossiers[str(code)] = {
        "league_code": str(code),
        "latest_season": latest_season,
        "as_of_date": as_of,
        "season_matches": int(len(df_latest)),
        "historical_matches": int(len(sub)),
        "historical_start": sub["date"].min().strftime("%Y-%m-%d"),
        "historical_end": sub["date"].max().strftime("%Y-%m-%d"),
        "historical_seasons": int(sub["season"].nunique()),
        "table": standings,
        "historical_elo_top": hist_elo,
        "recent": recent,
    }

DOSSIERS_GOLD.write_text(json.dumps(dossiers, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
DOSSIERS_PUB.write_text(json.dumps(dossiers, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

# Update total match counter in expansion_payloads.json so Backend & Home KPIs reflect full unified corpus!
if PAYLOADS_GOLD.exists():
    pl = json.loads(PAYLOADS_GOLD.read_text(encoding="utf-8"))
    pl["generated_at"] = datetime.now().isoformat(timespec="seconds")
    pl["total_club_matches_unified"] = int(len(unified))
    pl["added_matches_total"] = max(0, int(len(unified)) - 296196)
    PAYLOADS_GOLD.write_text(json.dumps(pl, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

for sc in ("SP1", "E0", "D1", "I1", "F1", "EGY", "SAU", "BRA"):
    if sc in dossiers:
        d = dossiers[sc]
        t1 = d["table"][0]
        print(f"      [OK] {sc}: {d['historical_matches']:,} matches ({d['historical_start'][:4]}-{d['historical_end'][:4]}, {d['historical_seasons']} seasons) | Live {d['latest_season']} (as of {d['as_of_date']}): #1 {t1['team']} ({t1['pts']} pts)")

# ----------------------------------------------------------------------------
# 5. COMPLETE ALL MISSING CLUB CRESTS ACROSS ALL 40 STANDINGS TABLES (ESPN + ALIASES)
# ----------------------------------------------------------------------------
print("\n  [5/5] Closing ALL Missing Club Crests across All 40 Standings Tables & Abbreviated Names...")
if MANIFEST_TS.exists():
    mtxt = MANIFEST_TS.read_text(encoding="utf-8")
    m_c = re.search(r"export const CLUB_BADGE_MAP[^=]*=\s*(\{[\s\S]*?\});", mtxt)
    m_l = re.search(r"export const LEAGUE_BADGE_MAP[^=]*=\s*(\{[\s\S]*?\});", mtxt)
    if m_c and m_l:
        cmap = json.loads(m_c.group(1))
        lmap = json.loads(m_l.group(1))

        # First pull complete ESPN teams list for all 34 leagues so we have EVERY official crest URL!
        def pull_espn_teams(slug: str):
            j = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams?limit=100", timeout=8)
            out = {}
            for sp in (j or {}).get("sports") or []:
                for lg in sp.get("leagues") or []:
                    for tw in lg.get("teams") or []:
                        tm = tw.get("team") or {}
                        logos = tm.get("logos") or []
                        url = logos[0].get("href") if logos else ""
                        if not url:
                            continue
                        for fld in ("displayName", "shortDisplayName", "name", "location"):
                            v = str(tm.get(fld) or "").strip()
                            if len(v) >= 3:
                                out[norm_strict(v)] = url
                                out[norm_strict(canon_team_name(v))] = url
            return out

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for d_logos in ex.map(pull_espn_teams, [s for _c, s in ESPN_LEAGUES]):
                espn_team_logos.update(d_logos)

        # Link canonical aliases to existing local PNGs first
        linked = 0
        for short_k, full_v in TEAM_CANON_GLOBAL.items():
            fk = norm_strict(full_v)
            if fk in cmap and short_k not in cmap:
                cmap[short_k] = cmap[fk]
                linked += 1
            elif short_k in cmap and fk not in cmap:
                cmap[fk] = cmap[short_k]
                linked += 1

        # Download any standing club still missing from cmap using ESPN logo URL
        to_dl = []
        for club in sorted(all_standing_clubs):
            ck = norm_strict(club)
            if ck in cmap:
                continue
            url = espn_team_logos.get(ck)
            if not url:
                # Substring check against espn_team_logos
                for ek, eu in espn_team_logos.items():
                    if len(ck) >= 4 and (ck == ek or ck in ek.split() or (len(ek) >= 5 and ek in ck)):
                        url = eu
                        break
            if url:
                to_dl.append((club, ck, url))

        def dl_crest(job):
            club, ck, url = job
            raw = fetch_bytes(url, timeout=10)
            if raw and len(raw) > 350:
                dest = CLUB_DIR / f"{slugify(club)}.png"
                dest.write_bytes(raw)
                return ck, f"/badges/clubs/{dest.name}"
            return ck, None

        dl_ok = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for ck, pth in ex.map(dl_crest, to_dl):
                if pth:
                    cmap[ck] = pth
                    dl_ok += 1

        # Re-propagate all aliases so abbreviated names (Ath Madrid, Betis, Sociedad, Espanol...) ALL hit local PNG!
        for short_k, full_v in TEAM_CANON_GLOBAL.items():
            fk = norm_strict(full_v)
            if fk in cmap and short_k not in cmap:
                cmap[short_k] = cmap[fk]
                linked += 1
            elif short_k in cmap and fk not in cmap:
                cmap[fk] = cmap[short_k]
                linked += 1

        ts_out = (
            "// Auto-generated verified local PNG crest manifest\n"
            f"export const CLUB_BADGE_MAP: Record<string, string> = {json.dumps(dict(sorted(cmap.items())), indent=2, ensure_ascii=False)};\n\n"
            f"export const LEAGUE_BADGE_MAP: Record<string, string> = {json.dumps(dict(sorted(lmap.items())), indent=2, ensure_ascii=False)};\n"
        )
        MANIFEST_TS.write_text(ts_out, encoding="utf-8", newline="\n")
        hit_sp1 = sum(1 for r in dossiers.get("SP1", {}).get("table", []) if norm_strict(r["team"]) in cmap)
        tot_sp1 = len(dossiers.get("SP1", {}).get("table", []))
        print(f"      [OK] Downloaded {dl_ok} new crests + linked {linked} aliases | Total verified crests: {len(cmap)} | La Liga coverage: {hit_sp1}/{tot_sp1}!")

print(f"\n[OK] Daily Refresh Complete @ {datetime.now().isoformat(timespec='seconds')}")