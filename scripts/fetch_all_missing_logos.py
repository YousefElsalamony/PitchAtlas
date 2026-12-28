import concurrent.futures
import json
import re
import unicodedata
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\Zewail City\Year 2\Semester 1\PitchAtlas")
FE = ROOT / "frontend"
CLUB_DIR = FE / "public" / "badges" / "clubs"
LEAGUE_DIR = FE / "public" / "badges" / "leagues"
DATA_DIR = FE / "public" / "data"
RAW_MENA = ROOT / "data" / "external_harvest" / "egypt_saudi"
RAW_LIVE = ROOT / "data" / "external_harvest" / "live_feeds"
for d in (CLUB_DIR, LEAGUE_DIR, DATA_DIR):
    d.mkdir(parents=True, exist_ok=True)

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "*/*",
}

def fetch_bytes(url: str, timeout: int = 12) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status == 200:
                return r.read()
    except Exception:
        return None
    return None

def fetch_json(url: str, timeout: int = 12):
    b = fetch_bytes(url, timeout=timeout)
    if not b:
        return None
    try:
        return json.loads(b.decode("utf-8", errors="replace"))
    except Exception:
        return None

STOP_WORDS = {
    "fc", "cf", "sc", "ac", "as", "ss", "us", "uc", "cd", "ud", "rc", "rcd", "ca", "sd",
    "sv", "tsg", "vfb", "vfl", "fsv", "rb", "bsc", "tsv", "ksc", "hsv", "osc", "ogc",
    "afc", "fk", "sk", "bk", "if", "ik", "nk", "gnk", "hnk", "aek", "paok", "club",
    "de", "del", "la", "el", "los", "las", "calcio", "sporting", "athletic", "atletico",
    "united", "city", "town", "rovers", "wanderers", "albion", "hotspur", "county",
    "al", "saudi", "egypt", "football", "soccer", "cp", "kv", "krc", "kaa", "rsc",
    "1899", "1907", "1909", "1913", "1846", "1860", "04", "05", "96", "98", "1", "ii", "b"
}

def norm_strict(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    s = s.lower().replace("&", " and ").replace("'", "").replace(".", " ").replace("-", " ").replace("/", " ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def norm_core(name: str) -> str:
    toks = [t for t in norm_strict(name).split() if t not in STOP_WORDS]
    return " ".join(toks) if toks else norm_strict(name)

def slugify(name: str) -> str:
    s = norm_strict(name).replace(" ", "-")
    return re.sub(r"-+", "-", s).strip("-") or "club"

# Explicit football-data.co.uk & MENA short-name aliases -> canonical search keys
ALIASES: dict[str, list[str]] = {
    "ath madrid": ["atletico madrid", "atletico de madrid", "club atletico de madrid"],
    "ath bilbao": ["athletic club", "athletic bilbao", "athletic club bilbao"],
    "betis": ["real betis", "real betis balompie"],
    "sociedad": ["real sociedad"],
    "espanol": ["espanyol", "rcd espanyol"],
    "vallecano": ["rayo vallecano"],
    "celta": ["celta vigo", "rc celta", "celta de vigo"],
    "alaves": ["deportivo alaves"],
    "sevilla": ["sevilla fc"],
    "mallorca": ["rcd mallorca"],
    "getafe": ["getafe cf"],
    "osasuna": ["ca osasuna"],
    "girona": ["girona fc"],
    "valencia": ["valencia cf"],
    "villarreal": ["villarreal cf"],
    "las palmas": ["ud las palmas"],
    "leganes": ["cd leganes"],
    "valladolid": ["real valladolid"],
    "oviedo": ["real oviedo"],
    "elche": ["elche cf"],
    "levante": ["levante ud"],
    "man city": ["manchester city"],
    "man united": ["manchester united"],
    "nottm forest": ["nottingham forest"],
    "nott m forest": ["nottingham forest"],
    "wolves": ["wolverhampton wanderers", "wolverhampton"],
    "spurs": ["tottenham hotspur", "tottenham"],
    "west ham": ["west ham united"],
    "newcastle": ["newcastle united"],
    "brighton": ["brighton and hove albion", "brighton hove albion"],
    "leicester": ["leicester city"],
    "ipswich": ["ipswich town"],
    "leeds": ["leeds united"],
    "sheffield united": ["sheffield utd"],
    "west brom": ["west bromwich albion"],
    "qpr": ["queens park rangers"],
    "paris sg": ["paris saint germain", "psg"],
    "st etienne": ["saint etienne", "as saint etienne"],
    "lille": ["losc lille", "lille osc"],
    "marseille": ["olympique de marseille", "olympique marseille"],
    "lyon": ["olympique lyonnais", "olympique lyon"],
    "monaco": ["as monaco"],
    "nice": ["ogc nice"],
    "rennes": ["stade rennais"],
    "lens": ["rc lens"],
    "brest": ["stade brestois", "stade brestois 29"],
    "reims": ["stade de reims"],
    "strasbourg": ["rc strasbourg", "rc strasbourg alsace"],
    "toulouse": ["toulouse fc"],
    "nantes": ["fc nantes"],
    "auxerre": ["aj auxerre"],
    "angers": ["angers sco"],
    "le havre": ["le havre ac"],
    "montpellier": ["montpellier hsc"],
    "inter": ["inter milan", "internazionale", "fc internazionale milano"],
    "milan": ["ac milan"],
    "roma": ["as roma"],
    "lazio": ["ss lazio"],
    "napoli": ["ssc napoli"],
    "juventus": ["juventus fc"],
    "atalanta": ["atalanta bc"],
    "bologna": ["bologna fc", "bologna fc 1909"],
    "fiorentina": ["acf fiorentina"],
    "como": ["como 1907"],
    "torino": ["torino fc"],
    "udinese": ["udinese calcio"],
    "genoa": ["genoa cfc"],
    "parma": ["parma calcio", "parma calcio 1913"],
    "cagliari": ["cagliari calcio"],
    "lecce": ["us lecce"],
    "verona": ["hellas verona"],
    "empoli": ["empoli fc"],
    "monza": ["ac monza"],
    "venezia": ["venezia fc"],
    "sassuolo": ["us sassuolo"],
    "pisa": ["pisa sc"],
    "cremonese": ["us cremonese"],
    "ein frankfurt": ["eintracht frankfurt"],
    "m gladbach": ["borussia monchengladbach", "monchengladbach"],
    "mgladbach": ["borussia monchengladbach", "monchengladbach"],
    "leverkusen": ["bayer leverkusen", "bayer 04 leverkusen"],
    "dortmund": ["borussia dortmund"],
    "bayern munich": ["fc bayern munich", "bayern munchen", "fc bayern munchen"],
    "rb leipzig": ["rasenballsport leipzig", "leipzig"],
    "stuttgart": ["vfb stuttgart"],
    "freiburg": ["sc freiburg"],
    "mainz": ["1 fsv mainz 05", "fsv mainz 05", "mainz 05"],
    "hoffenheim": ["tsg hoffenheim", "tsg 1899 hoffenheim"],
    "werder bremen": ["sv werder bremen", "bremen"],
    "wolfsburg": ["vfl wolfsburg"],
    "augsburg": ["fc augsburg"],
    "union berlin": ["1 fc union berlin"],
    "bochum": ["vfl bochum"],
    "heidenheim": ["1 fc heidenheim", "fc heidenheim"],
    "st pauli": ["fc st pauli"],
    "holstein kiel": ["kiel"],
    "fc koln": ["1 fc koln", "cologne", "koln"],
    "hamburg": ["hamburger sv"],
    "sp lisbon": ["sporting cp", "sporting lisbon"],
    "sporting cp": ["sporting lisbon", "sporting clube de portugal"],
    "porto": ["fc porto"],
    "benfica": ["sl benfica"],
    "sp braga": ["sc braga", "braga"],
    "guimaraes": ["vitoria guimaraes", "vitoria sc"],
    "psv eindhoven": ["psv"],
    "az alkmaar": ["az"],
    "twente": ["fc twente"],
    "utrecht": ["fc utrecht"],
    "ajax": ["afc ajax"],
    "feyenoord": ["feyenoord rotterdam"],
    "club brugge": ["club brugge kv"],
    "st gilloise": ["union saint gilloise", "royale union saint gilloise", "union sg"],
    "anderlecht": ["rsc anderlecht"],
    "genk": ["krc genk"],
    "gent": ["kaa gent"],
    "antwerp": ["royal antwerp"],
    "galatasaray": ["galatasaray sk"],
    "fenerbahce": ["fenerbahce sk"],
    "besiktas": ["besiktas jk"],
    "trabzonspor": ["trabzonspor"],
    "olympiakos": ["olympiacos", "olympiacos fc"],
    "panathinaikos": ["panathinaikos fc"],
    "aek": ["aek athens"],
    "paok": ["paok salonika", "paok fc"],
    "salzburg": ["red bull salzburg", "fc red bull salzburg"],
    "sturm graz": ["sk sturm graz"],
    "rapid vienna": ["sk rapid wien", "rapid wien"],
    "austria vienna": ["fk austria wien"],
    "lask": ["lask linz"],
    "al ahly": ["al ahly cairo", "al ahly sc", "el ahly"],
    "zamalek": ["zamalek sc"],
    "pyramids": ["pyramids fc"],
    "al masry": ["al masry sc", "el masry"],
    "ceramica cleopatra": ["ceramica cleopatra fc"],
    "al hilal": ["al hilal sfc", "al hilal riyadh"],
    "al nassr": ["al nassr fc", "al nassr riyadh"],
    "al ittihad": ["al ittihad jeddah", "al ittihad club"],
    "al ahli": ["al ahli saudi", "al ahli jeddah", "al ahli sc"],
    "al qadsiah": ["al qadisiyah", "al qadsiah fc"],
    "al shabab": ["al shabab riyadh", "al shabab fc"],
    "al ettifaq": ["al ettifaq fc", "ettifaq"],
    "al taawoun": ["al taawoun fc", "al taawon"],
}

# ----------------------------------------------------------------------------
# STEP 1: COLLECT ALL CLUB NAMES FROM LOCAL API + HARVESTED MENA DATA
# ----------------------------------------------------------------------------
print("=== [1/4] Collecting target clubs from PitchAtlas API + Egypt/Saudi ===")
target_clubs: list[str] = []
# 1) Pull ranked top clubs from live API first (so Top-50/100 ordering is exact)
for lim in (250, 100):
    api_clubs = fetch_json(f"http://127.0.0.1:8000/ratings/top?limit={lim}", timeout=8)
    if isinstance(api_clubs, list) and api_clubs:
        for row in api_clubs:
            nm = str(row.get("team_name") or "").strip()
            if nm:
                target_clubs.append(nm)
        break
# 2) Read ALL clubs from local gold & silver parquet artifacts so 100% of clubs are covered!
for folder in (ROOT / "artifacts" / "gold", ROOT / "artifacts" / "silver" / "matches"):
    if not folder.exists():
        continue
    for pq in sorted(folder.rglob("*.parquet")):
        try:
            df = pd.read_parquet(pq)
            if "elo" in df.columns:
                df = df.sort_values("elo", ascending=False)
            for col in ("team_name", "team", "home_team", "away_team"):
                if col in df.columns:
                    for nm in df[col].dropna().astype(str).unique():
                        nm = nm.strip()
                        if nm:
                            target_clubs.append(nm)
        except Exception:
            pass
target_clubs = list(dict.fromkeys(target_clubs))
print(f"  [OK] Loaded {len(target_clubs)} total unique clubs from API + artifacts/")

mena_pq = RAW_MENA / "egypt_saudi_played_matches.parquet"
if mena_pq.exists():
    mdf = pd.read_parquet(mena_pq)
    for col in ("home_team", "away_team"):
        for nm in mdf[col].dropna().astype(str).unique():
            if nm.strip():
                target_clubs.append(nm.strip())

# ----------------------------------------------------------------------------
# STEP 2: HARVEST LOGO URL INDEX FROM ESPN + 365SCORES + LIVESCORE
# ----------------------------------------------------------------------------
print("\n=== [2/4] Building Logo URL Index (ESPN + 365Scores + LiveScore) ===")
# Maps normalized_name -> logo_url
logo_index_strict: dict[str, str] = {}
logo_index_core: dict[str, str] = {}
league_logo_urls: dict[str, str] = {}

def register_logo(name: str, url: str):
    if not name or not url:
        return
    ns = norm_strict(name)
    nc = norm_core(name)
    if ns and ns not in logo_index_strict:
        logo_index_strict[ns] = url
    if nc and nc not in logo_index_core:
        logo_index_core[nc] = url

# 2A. ESPN Teams API (500x500 crisp transparent PNGs, 1 request per league!)
ESPN_LEAGUES = {
    "E0": "eng.1", "E1": "eng.2", "E2": "eng.3", "E3": "eng.4", "EC": "eng.5",
    "SP1": "esp.1", "SP2": "esp.2", "D1": "ger.1", "D2": "ger.2",
    "I1": "ita.1", "I2": "ita.2", "F1": "fra.1", "F2": "fra.2",
    "N1": "ned.1", "P1": "por.1", "B1": "bel.1", "T1": "tur.1", "G1": "gre.1",
    "SC0": "sco.1", "SC1": "sco.2", "AUT": "aut.1", "DNK": "den.1",
    "NOR": "nor.1", "SWE": "swe.1", "SWZ": "sui.1", "POL": "pol.1",
    "ROU": "rou.1", "RUS": "rus.1", "FIN": "fin.1", "IRL": "irl.1",
    "ARG": "arg.1", "BRA": "bra.1", "MEX": "mex.1", "USA": "usa.1",
    "JPN": "jpn.1", "CHN": "chn.1", "EGY": "egy.1", "SAU": "ksa.1",
}

def pull_espn_league(item):
    code, slug = item
    j = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams?limit=100", timeout=10)
    out_teams = []
    lg_logo = None
    if isinstance(j, dict):
        for sp in j.get("sports") or []:
            for lg in sp.get("leagues") or []:
                lgs = lg.get("logos") or []
                if lgs and isinstance(lgs[0], dict) and lgs[0].get("href"):
                    lg_logo = lgs[0]["href"]
                for tw in lg.get("teams") or []:
                    t = tw.get("team") or {}
                    logos = t.get("logos") or []
                    href = logos[0].get("href") if logos and isinstance(logos[0], dict) else None
                    if href:
                        names = [t.get("displayName"), t.get("shortDisplayName"), t.get("name"), t.get("nickname")]
                        out_teams.append((names, href))
    return code, lg_logo, out_teams

espn_teams_found = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
    for code, lg_logo, teams in ex.map(pull_espn_league, ESPN_LEAGUES.items()):
        if lg_logo and code not in league_logo_urls:
            league_logo_urls[code] = lg_logo
        for names, href in teams:
            espn_teams_found += 1
            for nm in names:
                if nm:
                    register_logo(nm, href)
print(f"  [OK] ESPN indexed {espn_teams_found} club entries + {len(league_logo_urls)} league logos")

# 2B. 365Scores Catalog + Standings/Results (especially Egypt, Saudi & European tiers!)
S365_LEAGUES = {
    "E0": 7, "E1": 8, "E2": 9, "E3": 10, "SP1": 11, "SP2": 12,
    "D1": 25, "D2": 26, "I1": 17, "I2": 18, "F1": 35, "F2": 36,
    "N1": 57, "P1": 73, "B1": 64, "T1": 113, "G1": 102, "SC0": 54,
    "AUT": 63, "SWZ": 68, "DNK": 70, "SWE": 83, "NOR": 79, "POL": 88,
    "ARG": 72, "BRA": 113, "MEX": 141, "USA": 104, "JPN": 203,
    "EGY": 552, "SAU": 8273,
}

# Also read any already-harvested 365scores JSON files on disk!
s365_count = 0
for jpath in list(RAW_MENA.glob("365scores_*.json")) + list(RAW_LIVE.glob("365scores_*.json")):
    try:
        j = json.loads(jpath.read_text(encoding="utf-8", errors="replace"))
        for comp in j.get("competitors") or []:
            cid = comp.get("id")
            nm = comp.get("name")
            if cid and nm:
                url = f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitors/{cid}"
                register_logo(nm, url)
                s365_count += 1
        for g in j.get("games") or []:
            for k in ("homeCompetitor", "awayCompetitor"):
                c = g.get(k) or {}
                cid, nm = c.get("id"), c.get("name")
                if cid and nm:
                    url = f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitors/{cid}"
                    register_logo(nm, url)
                    s365_count += 1
        for st in j.get("standings") or []:
            for row in st.get("rows") or []:
                c = row.get("competitor") or {}
                cid, nm = c.get("id"), c.get("name")
                if cid and nm:
                    url = f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitors/{cid}"
                    register_logo(nm, url)
                    s365_count += 1
    except Exception:
        pass

# Also fetch 365Scores standings for key leagues to fill league logos & clubs
def pull_365_standings(item):
    code, cid = item
    j = fetch_json(f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&competitions={cid}", timeout=10)
    out = []
    if isinstance(j, dict):
        for comp in j.get("competitors") or []:
            if comp.get("id") and comp.get("name"):
                out.append((comp["name"], f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitors/{comp['id']}"))
        for st in j.get("standings") or []:
            for row in st.get("rows") or []:
                c = row.get("competitor") or {}
                if c.get("id") and c.get("name"):
                    out.append((c["name"], f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitors/{c['id']}"))
    return code, cid, out

with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
    for code, cid, items in ex.map(pull_365_standings, [("EGY", 552), ("SAU", 8273), ("E0", 7), ("SP1", 11), ("D1", 25), ("I1", 17), ("F1", 35), ("N1", 57), ("P1", 73), ("B1", 64), ("T1", 113), ("G1", 102), ("SC0", 54), ("AUT", 63)]):
        if code not in league_logo_urls:
            league_logo_urls[code] = f"https://imagecache.365scores.com/image/upload/f_png,w_96,h_96,c_limit,q_auto:eco/v2/Competitions/{cid}"
        for nm, url in items:
            register_logo(nm, url)
            s365_count += 1
print(f"  [OK] 365Scores indexed {s365_count} club entries")

# 2C. LiveScore JSONs already harvested on disk (includes EGY & SAU!)
ls_count = 0
for jpath in list(RAW_MENA.glob("livescore_*.json")) + list(RAW_LIVE.glob("livescore_*.json")):
    try:
        j = json.loads(jpath.read_text(encoding="utf-8", errors="replace"))
        for st in j.get("Stages") or []:
            for ev in st.get("Events") or []:
                for side in ("T1", "T2"):
                    t = ((ev.get(side) or [{}])[0])
                    nm = t.get("Nm")
                    img = t.get("Img")
                    if nm and img:
                        url = f"https://lsm-static-prod.livescore.com/medium/{img}"
                        register_logo(nm, url)
                        ls_count += 1
    except Exception:
        pass
print(f"  [OK] LiveScore indexed {ls_count} club entries")

# ----------------------------------------------------------------------------
# STEP 3: MATCH EVERY TARGET CLUB & DOWNLOAD MISSING PNGs IN PARALLEL
# ----------------------------------------------------------------------------
print("\n=== [3/4] Downloading missing club crests & league badges ===")

# First index all ALREADY-downloaded PNGs on disk
existing_slugs: dict[str, str] = {}
for p in CLUB_DIR.glob("*.png"):
    if p.stat().st_size > 400:
        existing_slugs[p.stem] = f"/badges/clubs/{p.name}"

def find_url_for_club(name: str) -> str | None:
    ns = norm_strict(name)
    candidates = [ns] + ALIASES.get(ns, [])
    for cand in candidates:
        if cand in logo_index_strict:
            return logo_index_strict[cand]
    for cand in candidates:
        nc = norm_core(cand)
        if nc in logo_index_core:
            return logo_index_core[nc]
    # Prefix / substring fallback for clean matches (length >= 5)
    nc0 = norm_core(ns)
    if len(nc0) >= 5:
        for k, u in logo_index_strict.items():
            if nc0 in k.split() or k.startswith(nc0 + " ") or k.endswith(" " + nc0):
                return u
    return None

download_jobs = []
manifest_clubs: dict[str, str] = {}

unique_targets = list(dict.fromkeys(target_clubs))
for name in unique_targets:
    ns = norm_strict(name)
    sl = slugify(name)
    # Check if already on disk under slug or any alias slug
    found_path = None
    for cand_slug in [sl] + [slugify(a) for a in ALIASES.get(ns, [])]:
        if cand_slug in existing_slugs:
            found_path = existing_slugs[cand_slug]
            break
    if found_path:
        manifest_clubs[ns] = found_path
        continue
    url = find_url_for_club(name)
    if url:
        dest = CLUB_DIR / f"{sl}.png"
        download_jobs.append((ns, sl, url, dest))

def dl_png(job):
    ns, sl, url, dest = job
    if dest.exists() and dest.stat().st_size > 400:
        return ns, f"/badges/clubs/{dest.name}"
    raw = fetch_bytes(url, timeout=10)
    if raw and len(raw) > 400 and (raw[:4] == b"\x89PNG" or b"WEBP" in raw[:16] or raw[:2] == b"\xff\xd8"):
        dest.write_bytes(raw)
        return ns, f"/badges/clubs/{dest.name}"
    return ns, None

dl_ok = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
    for ns, path in ex.map(dl_png, download_jobs):
        if path:
            manifest_clubs[ns] = path
            dl_ok += 1

# Also map every existing file on disk by its normalized stem so nothing is lost
for p in CLUB_DIR.glob("*.png"):
    if p.stat().st_size > 400:
        k = norm_strict(p.stem.replace("-", " "))
        manifest_clubs.setdefault(k, f"/badges/clubs/{p.name}")

# Download missing league badges
lg_dl_ok = 0
manifest_leagues: dict[str, str] = {}
for p in LEAGUE_DIR.glob("*.png"):
    if p.stat().st_size > 400:
        manifest_leagues[p.stem.upper()] = f"/badges/leagues/{p.name}"

for code, url in league_logo_urls.items():
    if code in manifest_leagues:
        continue
    raw = fetch_bytes(url, timeout=10)
    if raw and len(raw) > 400:
        dest = LEAGUE_DIR / f"{code}.png"
        dest.write_bytes(raw)
        manifest_leagues[code] = f"/badges/leagues/{code}.png"
        lg_dl_ok += 1

# Write deterministic TypeScript badge manifest (frontend/src/lib/badgeManifest.ts)
ts_manifest = (
    "// Auto-generated by scripts/fetch_all_missing_logos.py — verified local PNG crests\n"
    f"export const CLUB_BADGE_MAP: Record<string, string> = {json.dumps(dict(sorted(manifest_clubs.items())), indent=2, ensure_ascii=False)};\n\n"
    f"export const LEAGUE_BADGE_MAP: Record<string, string> = {json.dumps(dict(sorted(manifest_leagues.items())), indent=2, ensure_ascii=False)};\n"
)
(FE / "src" / "lib" / "badgeManifest.ts").write_text(ts_manifest, encoding="utf-8", newline="\n")

# Verify top 50 coverage specifically!
top50_hit = sum(1 for nm in unique_targets[:50] if norm_strict(nm) in manifest_clubs)
top100_hit = sum(1 for nm in unique_targets[:100] if norm_strict(nm) in manifest_clubs)
print(f"  [OK] Newly downloaded: {dl_ok} clubs + {lg_dl_ok} leagues")
print(f"  [OK] Total verified club crests in manifest: {len(manifest_clubs)} | league logos: {len(manifest_leagues)}")
print(f"  [OK] Top-50 World Clubs coverage: {top50_hit}/50 | Top-100 coverage: {top100_hit}/100")

# ----------------------------------------------------------------------------
# STEP 4: EXPORT LIVE 2026/27 EGYPT & SAUDI STANDINGS + RECENT MATCHES JSON
#         FOR INSTANT DISPLAY ON THE OBSERVATORY MAP!
# ----------------------------------------------------------------------------
print("\n=== [4/4] Exporting Egypt (EGY) & Saudi (SAU) Live 2026/27 Telemetry JSON ===")
mena_export = {}
if mena_pq.exists():
    mdf = pd.read_parquet(mena_pq)
    mdf["date"] = pd.to_datetime(mdf["date"], errors="coerce")
    # Keep 2026/27 season matches (from Jul 2026 onward)
    cur = mdf[mdf["date"] >= "2026-07-01"].copy()
    for code, meta in [
        ("EGY", {"name": "Egyptian Premier League", "country": "Egypt", "continent": "Africa"}),
        ("SAU", {"name": "Saudi Pro League", "country": "Saudi Arabia", "continent": "Asia"}),
    ]:
        sub = cur[cur["league_code"] == code].sort_values("date")
        if len(sub) == 0:
            continue
        teams: dict[str, dict] = {}
        for _, r in sub.iterrows():
            h, a = str(r["home_team"]), str(r["away_team"])
            hg, ag = int(r["fthg"]), int(r["ftag"])
            for t in (h, a):
                if t not in teams:
                    teams[t] = {"team": t, "played": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0}
            teams[h]["played"] += 1
            teams[a]["played"] += 1
            teams[h]["gf"] += hg
            teams[h]["ga"] += ag
            teams[a]["gf"] += ag
            teams[a]["ga"] += hg
            if hg > ag:
                teams[h]["w"] += 1
                teams[h]["pts"] += 3
                teams[a]["l"] += 1
            elif hg < ag:
                teams[a]["w"] += 1
                teams[a]["pts"] += 3
                teams[h]["l"] += 1
            else:
                teams[h]["d"] += 1
                teams[h]["pts"] += 1
                teams[a]["d"] += 1
                teams[a]["pts"] += 1
        table = sorted(
            teams.values(),
            key=lambda x: (-x["pts"], -(x["gf"] - x["ga"]), -x["gf"], x["team"]),
        )
        for row in table:
            row["gd"] = row["gf"] - row["ga"]
        home_wins = int((sub["fthg"] > sub["ftag"]).sum())
        draws = int((sub["fthg"] == sub["ftag"]).sum())
        away_wins = int((sub["fthg"] < sub["ftag"]).sum())
        n_m = len(sub)
        hfa_g = float((sub["fthg"] - sub["ftag"]).mean())
        recent = [
            {
                "date": r["date"].strftime("%Y-%m-%d"),
                "home": str(r["home_team"]),
                "away": str(r["away_team"]),
                "hg": int(r["fthg"]),
                "ag": int(r["ftag"]),
            }
            for _, r in sub.tail(6).iloc[::-1].iterrows()
        ]
        mena_export[code] = {
            "league_code": code,
            "name": meta["name"],
            "country": meta["country"],
            "continent": meta["continent"],
            "as_of_date": sub["date"].max().strftime("%Y-%m-%d"),
            "n_matches": n_m,
            "home_win_pct": home_wins / n_m,
            "draw_pct": draws / n_m,
            "away_win_pct": away_wins / n_m,
            "avg_home_goals": float(sub["fthg"].mean()),
            "avg_away_goals": float(sub["ftag"].mean()),
            "hfa_goals": hfa_g,
            "leader": table[0]["team"] if table else "",
            "table": table[:12],
            "recent": recent,
        }

(DATA_DIR / "mena_live_2026_27.json").write_text(
    json.dumps(mena_export, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
)
print(f"  [OK] Exported MENA live feed ({list(mena_export.keys())}) -> frontend/public/data/mena_live_2026_27.json")