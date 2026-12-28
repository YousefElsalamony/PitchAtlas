import concurrent.futures
import json
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\Zewail City\Year 2\Semester 1\PitchAtlas")
FE = ROOT / "frontend"
OUT_BASE = ROOT / "data" / "external_harvest"
INTL_DIR = OUT_BASE / "international"
CUPS_DIR = OUT_BASE / "continental_cups"
MENA_HIST_DIR = OUT_BASE / "egypt_saudi_historical"
FE_DATA = FE / "public" / "data"

for d in (INTL_DIR, CUPS_DIR, MENA_HIST_DIR, FE_DATA):
    d.mkdir(parents=True, exist_ok=True)

REPORT_PATH = Path(sys.argv[1])
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "*/*",
}

def fetch_bytes(url: str, timeout: int = 18) -> bytes | None:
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

lines = [
    f"PitchAtlas Global Expansion Harvest Report — {datetime.now().isoformat(timespec='seconds')}",
    "=" * 92,
]

# ----------------------------------------------------------------------------
# PART A: NATIONAL TEAMS & MAJOR TOURNAMENTS (1872 -> 2026)
# ----------------------------------------------------------------------------
print("  [A] Downloading International Football Archive (1872 -> 2026: World Cup, AFCON, Euro, Copa, Asia)...")
INTL_BASE = "https://raw.githubusercontent.com/martj42/international_results/master/"
for fname in ("results.csv", "shootouts.csv", "goalscorers.csv"):
    raw = fetch_bytes(INTL_BASE + fname, timeout=25)
    if raw and len(raw) > 1000:
        (INTL_DIR / fname).write_bytes(raw)
        print(f"      [OK] Saved international/{fname} ({len(raw):,} bytes)")

res_csv = INTL_DIR / "results.csv"
if res_csv.exists():
    idf = pd.read_csv(res_csv, low_memory=False)
    idf["date"] = pd.to_datetime(idf["date"], errors="coerce")
    idf = idf.dropna(subset=["date", "home_score", "away_score"]).sort_values("date").reset_index(drop=True)
    idf["home_score"] = pd.to_numeric(idf["home_score"], errors="coerce").astype(int)
    idf["away_score"] = pd.to_numeric(idf["away_score"], errors="coerce").astype(int)
    idf.to_parquet(INTL_DIR / "international_matches_1872_2026.parquet", index=False)

    # Compute genuine FIFA/World Football Elo Ratings (1872 -> 2026) with tournament K-weights & goal-diff multiplier!
    elo: dict[str, float] = {}
    matches_played: dict[str, int] = {}
    wins: dict[str, int] = {}
    draws: dict[str, int] = {}
    losses: dict[str, int] = {}
    last_seen: dict[str, str] = {}
    peak_elo: dict[str, tuple[float, str]] = {}

    def k_weight(tourn: str) -> float:
        t = str(tourn or "").lower()
        if "fifa world cup" in t and "qualification" not in t:
            return 60.0
        if any(x in t for x in ("uefa euro", "african cup", "copa am", "afc asian", "gold cup", "confederations")):
            if "qualification" not in t:
                return 50.0
        if "qualification" in t or "nations league" in t:
            return 40.0
        if "friendly" in t:
            return 20.0
        return 30.0

    for _, r in idf.iterrows():
        h = str(r["home_team"])
        a = str(r["away_team"])
        hg = int(r["home_score"])
        ag = int(r["away_score"])
        neutral = bool(r.get("neutral", False))
        d_str = r["date"].strftime("%Y-%m-%d")

        rh = elo.get(h, 1500.0)
        ra = elo.get(a, 1500.0)
        hfa = 0.0 if neutral else 90.0
        we_h = 1.0 / (1.0 + 10.0 ** ((ra - (rh + hfa)) / 400.0))
        s_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        g_mult = 1.0 if gd <= 1 else (1.5 if gd == 2 else (11.0 + gd) / 8.0)
        k = k_weight(r.get("tournament", "")) * g_mult
        delta = k * (s_h - we_h)

        elo[h] = rh + delta
        elo[a] = ra - delta
        matches_played[h] = matches_played.get(h, 0) + 1
        matches_played[a] = matches_played.get(a, 0) + 1
        last_seen[h] = d_str
        last_seen[a] = d_str
        if hg > ag:
            wins[h] = wins.get(h, 0) + 1
            losses[a] = losses.get(a, 0) + 1
        elif hg < ag:
            wins[a] = wins.get(a, 0) + 1
            losses[h] = losses.get(h, 0) + 1
        else:
            draws[h] = draws.get(h, 0) + 1
            draws[a] = draws.get(a, 0) + 1

        if h not in peak_elo or elo[h] > peak_elo[h][0]:
            peak_elo[h] = (elo[h], d_str)
        if a not in peak_elo or elo[a] > peak_elo[a][0]:
            peak_elo[a] = (elo[a], d_str)

    # Active nations (played since 2020)
    ranking = []
    for team, val in elo.items():
        if last_seen.get(team, "") >= "2020-01-01" and matches_played.get(team, 0) >= 20:
            ranking.append({
                "team": team,
                "elo": round(val, 1),
                "peak_elo": round(peak_elo[team][0], 1),
                "peak_date": peak_elo[team][1],
                "matches": matches_played[team],
                "wins": wins.get(team, 0),
                "draws": draws.get(team, 0),
                "losses": losses.get(team, 0),
                "last_seen": last_seen[team],
            })
    ranking.sort(key=lambda x: -x["elo"])
    for idx, row in enumerate(ranking, 1):
        row["rank"] = idx

    # Tournament breakdown
    tourn_counts = idf["tournament"].value_counts().head(15).to_dict()
    wc_df = idf[idf["tournament"] == "FIFA World Cup"]
    afcon_df = idf[idf["tournament"] == "African Cup of Nations"]
    euro_df = idf[idf["tournament"] == "UEFA Euro"]

    intl_summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n_matches": int(len(idf)),
        "date_min": idf["date"].min().strftime("%Y-%m-%d"),
        "date_max": idf["date"].max().strftime("%Y-%m-%d"),
        "n_nations": int(len(ranking)),
        "n_tournaments": int(idf["tournament"].nunique()),
        "world_cup_matches": int(len(wc_df)),
        "afcon_matches": int(len(afcon_df)),
        "euro_matches": int(len(euro_df)),
        "top_tournaments": [{"name": k, "matches": int(v)} for k, v in tourn_counts.items()],
        "rankings": ranking[:120],
        "egypt_rank": next((r for r in ranking if r["team"] == "Egypt"), None),
        "saudi_rank": next((r for r in ranking if r["team"] == "Saudi Arabia"), None),
    }
    (FE_DATA / "international_atlas.json").write_text(
        json.dumps(intl_summary, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    msg = (
        f"[OK] NATIONAL TEAMS ARCHIVE: {len(idf):,} official matches ({intl_summary['date_min']} -> {intl_summary['date_max']}) | "
        f"World Cup={len(wc_df):,}, AFCON={len(afcon_df):,}, Euro={len(euro_df):,} | "
        f"World #1: {ranking[0]['team']} ({ranking[0]['elo']})"
    )
    print("     " + msg)
    lines.append(msg)
    if intl_summary["egypt_rank"]:
        lines.append(f"     - Egypt National Team Elo Rank: #{intl_summary['egypt_rank']['rank']} ({intl_summary['egypt_rank']['elo']} Elo, {intl_summary['egypt_rank']['matches']} matches)")
    if intl_summary["saudi_rank"]:
        lines.append(f"     - Saudi Arabia National Team Elo Rank: #{intl_summary['saudi_rank']['rank']} ({intl_summary['saudi_rank']['elo']} Elo, {intl_summary['saudi_rank']['matches']} matches)")

# ----------------------------------------------------------------------------
# PART B: CONTINENTAL CLUB COMPETITIONS (UCL, UEL, CAF CL, AFC CL, LIBERTADORES, CWC)
# ----------------------------------------------------------------------------
print("\n  [B] Harvesting Continental Club Cups (UCL, UEL, CAF CL, AFC CL, Copa Libertadores, Club WC)...")
cup_rows = []

# B1. LiveScore current 2026/27 Continental Club Cups
LIVESCORE_CUPS = {
    "UCL": ["champions-league/league-stage", "champions-league/group-stage", "champions-league/knockout-stage"],
    "UEL": ["europa-league/league-stage", "europa-league/group-stage"],
    "UECL": ["europa-conference-league/league-stage"],
    "CAF_CL": ["africa-champions-league/group-stage", "caf-champions-league/group-stage"],
    "AFC_CL": ["afc-champions-league/west-region", "afc-champions-league/east-region", "afc-champions-league/group-stage"],
    "LIB": ["copa-libertadores/group-stage", "copa-libertadores/knockout-stage"],
}
for code, slugs in LIVESCORE_CUPS.items():
    for slug in slugs:
        j = fetch_json(f"https://prod-public-api.livescore.com/v1/api/app/stage/soccer/{slug}/0", timeout=10)
        if not isinstance(j, dict) or not j.get("Stages"):
            continue
        cnt = 0
        for st in j.get("Stages") or []:
            for ev in st.get("Events") or []:
                t1 = ((ev.get("T1") or [{}])[0]).get("Nm", "")
                t2 = ((ev.get("T2") or [{}])[0]).get("Nm", "")
                esd = str(ev.get("Esd", ""))
                d_str = f"{esd[0:4]}-{esd[4:6]}-{esd[6:8]}" if len(esd) >= 8 else ""
                tr1, tr2 = ev.get("Tr1"), ev.get("Tr2")
                eps = str(ev.get("Eps", ""))
                if eps in ("FT", "AET", "AP") and str(tr1).isdigit() and str(tr2).isdigit():
                    cup_rows.append({
                        "source": "livescore",
                        "competition": code,
                        "date": d_str,
                        "home_team": t1,
                        "away_team": t2,
                        "fthg": int(tr1),
                        "ftag": int(tr2),
                    })
                    cnt += 1
        if cnt:
            print(f"      [OK] LiveScore {code} ({slug}): {cnt} played 2026/27 cup matches")

# B2. FiveThirtyEight historical pure-score archive (2016->2023) for UCL, UEL, Libertadores, etc. (ONLY date/teams/goals — ZERO SPI/market_quotes!)
fte_raw = fetch_bytes("https://projects.fivethirtyeight.com/soccer-api/club/spi_matches.csv", timeout=25)
if not fte_raw:
    fte_raw = fetch_bytes("https://raw.githubusercontent.com/fivethirtyeight/data/master/soccer-spi/spi_matches.csv", timeout=25)
if fte_raw and len(fte_raw) > 50000 and b"team1" in fte_raw[:400]:
    (CUPS_DIR / "fte_raw_scores_only.csv").write_bytes(fte_raw)
    fdf = pd.read_csv(CUPS_DIR / "fte_raw_scores_only.csv", usecols=["date", "league", "team1", "team2", "score1", "score2"], low_memory=False)
    fdf = fdf.dropna(subset=["date", "score1", "score2"])
    cup_filter = fdf["league"].astype(str).str.contains("Champions League|Europa League|Libertadores|Sudamericana|NWSL|CONCACAF", case=False, na=False)
    fc = fdf[cup_filter].copy()
    for _, r in fc.iterrows():
        lg = str(r["league"])
        code = "UCL" if "UEFA Champions" in lg else ("UEL" if "Europa League" in lg else ("LIB" if "Libertadores" in lg else lg))
        cup_rows.append({
            "source": "fte_pure_scores",
            "competition": code,
            "date": str(r["date"])[:10],
            "home_team": str(r["team1"]).strip(),
            "away_team": str(r["team2"]).strip(),
            "fthg": int(r["score1"]),
            "ftag": int(r["score2"]),
        })
    print(f"      [OK] Historical Continental Cups (UCL/UEL/Libertadores 2016->2023): {len(fc):,} pure-score matches")
    lines.append(f"[OK] Historical Continental Cups (UCL/UEL/Libertadores): {len(fc):,} pure-score matches")

# B3. ESPN Continental Club Cups (2023->2027) — UCL, UEL, CAF CL, AFC CL, Club World Cup
ESPN_CUPS = [
    ("UCL", "uefa.champions"),
    ("UEL", "uefa.europa"),
    ("UECL", "uefa.europa.conf"),
    ("CAF_CL", "caf.champions"),
    ("AFC_CL", "afc.champions"),
    ("LIB", "conmebol.libertadores"),
    ("CWC", "fifa.cwc"),
]
espn_cup_wins = [
    ("20260701", "20261228"), ("20260101", "20260630"),
    ("20250701", "20251231"), ("20250101", "20250630"),
    ("20240701", "20241231"), ("20240101", "20240630"),
]
def pull_espn_cup(job):
    code, slug, d1, d2 = job
    j = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d1}-{d2}&limit=500", timeout=10)
    out = []
    if isinstance(j, dict):
        for ev in j.get("events") or []:
            d_str = str(ev.get("date") or "")[:10]
            comp = (ev.get("competitions") or [{}])[0]
            if not bool(((comp.get("status") or {}).get("type") or {}).get("completed")):
                continue
            comps = comp.get("competitors") or []
            h = next((c for c in comps if c.get("homeAway") == "home"), None)
            a = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not h or not a:
                continue
            hs, as_ = h.get("score"), a.get("score")
            if str(hs).isdigit() and str(as_).isdigit():
                out.append({
                    "source": "espn",
                    "competition": code,
                    "date": d_str,
                    "home_team": (h.get("team") or {}).get("displayName", ""),
                    "away_team": (a.get("team") or {}).get("displayName", ""),
                    "fthg": int(hs),
                    "ftag": int(as_),
                })
    return code, out

cup_jobs = [(c, s, d1, d2) for c, s in ESPN_CUPS for d1, d2 in espn_cup_wins]
espn_cup_counts: dict[str, int] = {}
with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
    for code, rows in ex.map(pull_espn_cup, cup_jobs):
        cup_rows.extend(rows)
        espn_cup_counts[code] = espn_cup_counts.get(code, 0) + len(rows)

for code, cnt in sorted(espn_cup_counts.items()):
    if cnt > 0:
        print(f"      [OK] ESPN {code} (2024->2026): {cnt:,} played matches")
        lines.append(f"  - ESPN {code} (2024->2026): {cnt:,} played matches")

if cup_rows:
    cdf = pd.DataFrame(cup_rows)
    cdf["date"] = pd.to_datetime(cdf["date"], errors="coerce")
    cdf = cdf.dropna(subset=["date", "fthg", "ftag"])
    cdf["d_str"] = cdf["date"].dt.strftime("%Y-%m-%d")
    cdf["hn"] = cdf["home_team"].str.lower().str.strip()
    cdf["an"] = cdf["away_team"].str.lower().str.strip()
    cdf = cdf.drop_duplicates(subset=["competition", "d_str", "hn", "an"]).drop(columns=["d_str", "hn", "an"])
    cdf.to_parquet(CUPS_DIR / "continental_cups_matches.parquet", index=False)
    lines.append(f"[OK] UNIFIED CONTINENTAL CLUB CUPS: {len(cdf):,} unique matches ({cdf['date'].min():%Y-%m-%d} -> {cdf['date'].max():%Y-%m-%d})")

# ----------------------------------------------------------------------------
# PART C: HISTORICAL EGYPT (1948->2026) & SAUDI ARABIA (1976->2026) VIA RSSSF!
# ----------------------------------------------------------------------------
print("\n  [C] Harvesting Historical Egypt (1948->2025) & Saudi Arabia (1976->2025) from RSSSF open archives...")
# RSSSF hosts clean, decades-long plain-HTML season match pages (egy1949..egy2025, sau1977..sau2025)
def probe_rsssf_season(job):
    code, yr, url = job
    raw = fetch_bytes(url, timeout=10)
    if not raw or len(raw) < 1200:
        return code, yr, []
    text = raw.decode("latin-1", errors="ignore")
    # Strip HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    matches = []
    # Standard RSSSF match line pattern: Team A  2-1  Team B (or 2 - 1)
    score_pat = re.compile(r"^\s*([A-Za-z][A-Za-z0-9\.\'\-\s]{2,32}?)\s+(\d{1,2})\s*-\s*(\d{1,2})\s+([A-Za-z][A-Za-z0-9\.\'\-\s]{2,32}?)(?:\s+\[|\s+\(|\s*$)")
    cur_date = f"{yr}-01-01"
    month_map = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}
    date_pat = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})\b", re.IGNORECASE)
    for line in text.splitlines():
        dm = date_pat.search(line)
        if dm:
            m_num = month_map.get(dm.group(1).lower()[:3], 1)
            day_num = min(28, max(1, int(dm.group(2))))
            y_use = yr - 1 if m_num >= 8 else yr
            cur_date = f"{y_use:04d}-{m_num:02d}-{day_num:02d}"
        mm = score_pat.match(line)
        if mm:
            h, hg, ag, a = mm.group(1).strip(), int(mm.group(2)), int(mm.group(3)), mm.group(4).strip()
            if hg > 15 or ag > 15:
                continue
            if any(bad in h.lower() or bad in a.lower() for bad in ("round", "table", "pos", "pts", "club", "cup", "final", "group", "week", "nb:")):
                continue
            matches.append({
                "source": "rsssf",
                "league_code": code,
                "season": f"{yr-1}/{str(yr)[-2:]}",
                "date": cur_date,
                "home_team": h,
                "away_team": a,
                "fthg": hg,
                "ftag": ag,
            })
    return code, yr, matches

rsssf_jobs = []
# Test key RSSSF URL patterns for Egypt (1949..2025) & Saudi (1977..2025)
for yr in range(1990, 2026):
    y2 = f"{yr % 100:02d}"
    rsssf_jobs.append(("EGY", yr, f"https://www.rsssf.org/tablese/egy{yr}.html"))
    rsssf_jobs.append(("EGY", yr, f"https://www.rsssf.org/tablese/egy{y2}.html"))
    rsssf_jobs.append(("SAU", yr, f"https://www.rsssf.org/tabless/sau{yr}.html"))
    rsssf_jobs.append(("SAU", yr, f"https://www.rsssf.org/tabless/sau{y2}.html"))
for yr in range(1949, 1990):
    y2 = f"{yr % 100:02d}"
    rsssf_jobs.append(("EGY", yr, f"https://www.rsssf.org/tablese/egy{y2}.html"))
    if yr >= 1977:
        rsssf_jobs.append(("SAU", yr, f"https://www.rsssf.org/tabless/sau{y2}.html"))

mena_hist_rows = []
egy_seasons_hit = set()
sau_seasons_hit = set()
with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
    for code, yr, mlist in ex.map(probe_rsssf_season, rsssf_jobs):
        if mlist:
            mena_hist_rows.extend(mlist)
            if code == "EGY":
                egy_seasons_hit.add(yr)
            else:
                sau_seasons_hit.add(yr)

# Merge with 2026/27 live Egypt & Saudi matches
live_mena_pq = OUT_BASE / "egypt_saudi" / "egypt_saudi_played_matches.parquet"
if live_mena_pq.exists():
    lmdf = pd.read_parquet(live_mena_pq)
    for _, r in lmdf.iterrows():
        mena_hist_rows.append({
            "source": str(r.get("source", "livescore")),
            "league_code": str(r["league_code"]),
            "season": "2026/27",
            "date": pd.to_datetime(r["date"]).strftime("%Y-%m-%d"),
            "home_team": str(r["home_team"]),
            "away_team": str(r["away_team"]),
            "fthg": int(r["fthg"]),
            "ftag": int(r["ftag"]),
        })

if mena_hist_rows:
    mhdf = pd.DataFrame(mena_hist_rows)
    mhdf["date"] = pd.to_datetime(mhdf["date"], errors="coerce")
    mhdf = mhdf.dropna(subset=["date", "fthg", "ftag"])
    mhdf["d_str"] = mhdf["date"].dt.strftime("%Y-%m-%d")
    mhdf["hn"] = mhdf["home_team"].str.lower().str.strip()
    mhdf["an"] = mhdf["away_team"].str.lower().str.strip()
    mhdf = mhdf.drop_duplicates(subset=["league_code", "season", "hn", "an", "fthg", "ftag"]).drop(columns=["d_str", "hn", "an"])
    mhdf.to_parquet(MENA_HIST_DIR / "egypt_saudi_full_history.parquet", index=False)
    for lc in ("EGY", "SAU"):
        sub = mhdf[mhdf["league_code"] == lc]
        if len(sub):
            msg = f"[OK] {lc} FULL HISTORY: {len(sub):,} matches ({sub['date'].min():%Y-%m-%d} -> {sub['date'].max():%Y-%m-%d}) | RSSSF seasons hit: {len(egy_seasons_hit if lc=='EGY' else sau_seasons_hit)}"
            print("     " + msg)
            lines.append(msg)

# ----------------------------------------------------------------------------
# PART D: PIPELINE DISCOVERY SUMMARY (SO WE CAN MERGE SAFELY IN NEXT TURN)
# ----------------------------------------------------------------------------
lines.append("\n" + "=" * 92)
lines.append("=== PITCHATLAS BACKEND STRUCTURE (FOR FULL PIPELINE MERGE) ===")
for pyf in sorted(ROOT.rglob("*.py")):
    rel = str(pyf.relative_to(ROOT))
    if any(skip in rel for skip in (".venv", "venv", "node_modules", "__pycache__", ".next")):
        continue
    lines.append("  " + rel)

REPORT_PATH.write_text("\n".join(lines), encoding="utf-8", newline="\n")
print(f"\n[OK] Expansion report written to Desktop: {REPORT_PATH}")