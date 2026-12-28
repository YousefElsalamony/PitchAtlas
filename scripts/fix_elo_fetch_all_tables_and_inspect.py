from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
DATA_DIR = PUB / "data"
PLAYERS_DIR = PUB / "players"
MANIFEST_PATH = PLAYERS_DIR / "manifest.json"
BAK_DIR = ROOT / "artifacts" / "backups"
LIVE_TABLES_OUT = DATA_DIR / "live_tables_2026_27.json"

UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

ts_backups: dict[Path, str] = {}
def backup(p: Path) -> None:
    if p.exists() and p not in ts_backups:
        ts_backups[p] = p.read_text(encoding="utf-8")
        dst = BAK_DIR / p.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(p, dst)

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def http_json(url: str, timeout: int = 10) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA_BROWSER, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))

# =============================================================================
# [1/5] Fix international/page.tsx: NaN% WIN % + Flags on 119-nation Elo table
#       + inspect UCL Finals lines for club crest wiring
# =============================================================================
print("=== [1/5] Fixing international/page.tsx Elo table (WIN % NaN + Flags) ===")
ip = SRC / "app" / "international" / "page.tsx"
ip_orig = ip.read_text(encoding="utf-8")
ip_new = ip_orig
edits = 0

old_team_td = '<td className="px-3 py-2 font-semibold text-text-primary">{n.team}</td>'
new_team_td = (
    '<td className="px-3 py-2 font-semibold text-text-primary">'
    '<span className="inline-flex items-center gap-2">'
    '{NATION_BADGE_MAP[normalizeKey(n.team)] && ('
    '<img src={NATION_BADGE_MAP[normalizeKey(n.team)]} alt={n.team} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />'
    ')}'
    '<span>{n.team}</span></span></td>'
)
if old_team_td in ip_new:
    ip_new = ip_new.replace(old_team_td, new_team_td, 1)
    edits += 1

old_win = "{(n.win_rate * 100).toFixed(1)}%"
new_win = '{((typeof n.win_rate === "number" && Number.isFinite(n.win_rate) ? n.win_rate : n.matches > 0 ? n.wins / n.matches : 0) * 100).toFixed(1)}%'
if old_win in ip_new:
    ip_new = ip_new.replace(old_win, new_win, 1)
    edits += 1

if ip_new != ip_orig:
    backup(ip)
    ip.write_text(ip_new, encoding="utf-8", newline="\n")
    print(f"  [OK] international/page.tsx updated ({edits} edit(s))")
else:
    print("  [SKIP] international/page.tsx already patched")

# Print UCL Finals History snippet so next pass wires CLUB_BADGE_MAP cleanly
ip_lines = ip_new.splitlines()
for i, ln in enumerate(ip_lines, 1):
    if "UEFA CHAMPIONS LEAGUE FINALS HISTORY" in ln.upper():
        print(f"  UCL Finals JSX around L{i}:")
        for k in range(i - 1, min(len(ip_lines), i + 32)):
            print(f"    {k+1:3d}: {ip_lines[k][:145]}")
        break

# =============================================================================
# [2/5] Manifest hygiene: remove aitana-bonmat & inspect duplicate Ronaldo keys
# =============================================================================
print("\n=== [2/5] Manifest hygiene (Bonmatí + duplicate Ronaldo/CR7 keys) ===")
man = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_c: dict[str, str] = man.get("by_player_canonical") or {}
by_s: dict[str, dict] = man.get("by_player_season") or {}
removed_c = [k for k in list(by_c) if "bonmat" in k]
removed_s = [k for k in list(by_s) if "bonmat" in k]
for k in removed_c:
    del by_c[k]
for k in removed_s:
    del by_s[k]
print(f"  Removed Bonmatí keys: canonical={removed_c}, season={removed_s}")
print("  Ronaldo/CR7 season entries:")
for sk, sv in sorted(by_s.items()):
    if "ronaldo" in sk:
        print(f"    {sk:36s} -> {sv.get('year')} | {sv.get('tier'):26s} | {sv.get('url')}")
missing_files = [
    u for u in list(by_c.values()) + [v.get("url", "") for v in by_s.values()]
    if isinstance(u, str) and u.startswith("/players/") and not (PUB / u.lstrip("/")).exists()
]
print(f"  Missing disk files referenced by manifest.json: {len(missing_files)}")
MANIFEST_PATH.write_text(
    json.dumps({"by_player_season": dict(sorted(by_s.items())), "by_player_canonical": dict(sorted(by_c.items()))}, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8", newline="\n",
)

# =============================================================================
# [3/5] Dynamically verify 365Scores competition IDs & fetch ALL live 2026/27 tables
# =============================================================================
print("\n=== [3/5] Discovering & fetching ALL live 2026/27 tables from 365Scores ===")
# Already-verified IDs from last run:
VERIFIED_IDS: dict[str, tuple[int, str]] = {
    "UCL": (572, "UEFA Champions League"),
    "E0": (7, "Premier League"),
    "SP1": (11, "LaLiga"),
    "I1": (17, "Serie A"),
    "D1": (25, "Bundesliga"),
    "F1": (35, "Ligue 1"),
    "P1": (73, "Liga Portugal"),
    "EGY": (552, "Egyptian Premier League"),
    "SAU": (649, "Saudi Pro League"),
}

# Search 365Scores dynamically for every other league/cup — verify name & country!
SEARCH_TARGETS: list[tuple[str, str, tuple[str, ...]]] = [
    ("N1", "Eredivisie", ("eredivisie",)),
    ("SC0", "Scottish Premiership", ("premiership", "scottish")),
    ("T1", "Super Lig Turkey", ("super lig", "trendyol")),
    ("E1", "Championship England", ("championship",)),
    ("B1", "Belgian Pro League", ("pro league", "jupiler")),
    ("G1", "Super League Greece", ("super league",)),
    ("AUT", "Austrian Bundesliga", ("bundesliga",)),
    ("DNK", "Danish Superliga", ("superliga",)),
    ("SWZ", "Swiss Super League", ("super league",)),
    ("POL", "Ekstraklasa", ("ekstraklasa",)),
    ("ROU", "SuperLiga Romania", ("superliga", "liga 1")),
    ("RUS", "Russian Premier League", ("premier league",)),
    ("JPN", "J1 League", ("j1 league", "j league")),
    ("MEX", "Liga MX", ("liga mx",)),
    ("BRA", "Brasileirao Serie A", ("serie a", "brasileirao")),
    ("ARG", "Liga Profesional Argentina", ("liga profesional", "primera division")),
    ("USA", "MLS", ("mls", "major league")),
    ("UEL", "UEFA Europa League", ("europa league",)),
    ("UECL", "UEFA Conference League", ("conference league",)),
    ("LIB", "Copa Libertadores", ("libertadores",)),
    ("CAF", "CAF Champions League", ("caf champions",)),
    ("AFC", "AFC Champions League", ("afc champions",)),
]

for code, query, must_any in SEARCH_TARGETS:
    try:
        u = (
            "https://webws.365scores.com/web/search/?appTypeId=5&langId=1"
            "&timezoneName=Africa/Cairo&userCountryId=21&query=" + urllib.parse.quote(query)
        )
        sd = http_json(u, timeout=9)
        time.sleep(0.1)
        picked = None
        for comp in (sd or {}).get("competitions") or []:
            if comp.get("sportId") not in (None, 1):
                continue
            cn = norm_key(str(comp.get("name") or ""))
            if any(b in cn for b in ("women", "u19", "u21", "u20", "u17", "youth", "reserves", "futsal", "beach", "cup", "super cup", "qual")):
                continue
            if code == "E1" and str(comp.get("countryId")) != "1":
                continue
            if code == "AUT" and "austria" not in norm_key(str(comp.get("countryName") or query)) and int(comp.get("id") or 0) == 25:
                continue
            if code == "RUS" and str(comp.get("id")) in ("7", "552"):
                continue
            if code == "BRA" and str(comp.get("id")) == "17":
                continue
            if any(norm_key(m) in cn for m in must_any):
                picked = (int(comp["id"]), str(comp.get("name") or ""))
                break
        if picked:
            VERIFIED_IDS[code] = picked
            print(f"  [FOUND] {code:5s} -> compId={picked[0]:4d} | {picked[1]}")
        else:
            cands = [(c.get("id"), c.get("name"), c.get("countryId")) for c in ((sd or {}).get("competitions") or [])[:4]]
            print(f"  [MISS]  {code:5s} ({query}) | cands={cands}")
    except Exception as e:
        print(f"  [ERR]   {code:5s}: {e}")

# Fetch standings JSON for every verified competition!
tables_bundle: dict[str, Any] = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "competitions": {}}
for code, (cid, expected_nm) in sorted(VERIFIED_IDS.items()):
    try:
        u = f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&timezoneName=Africa/Cairo&userCountryId=21&competitions={cid}"
        sd = http_json(u, timeout=10)
        time.sleep(0.1)
        st_list = (sd or {}).get("standings") or []
        all_rows = []
        actual_name = expected_nm
        if st_list:
            actual_name = str((st_list[0] or {}).get("displayName") or expected_nm)
            # Some cups (CAF/AFC/LIB) have multiple group tables — capture group name!
            for g in st_list:
                gname = str(g.get("name") or g.get("groupName") or "")
                for r in g.get("rows") or []:
                    comp = r.get("competitor") or {}
                    all_rows.append({
                        "group": gname,
                        "pos": r.get("position"),
                        "team": comp.get("name") or "",
                        "played": r.get("gamePlayed"),
                        "won": r.get("gamesWon"),
                        "drawn": r.get("gamesEven"),
                        "lost": r.get("gamesLost"),
                        "gf": r.get("for"),
                        "ga": r.get("against"),
                        "gd": r.get("ratio"),
                        "points": r.get("points"),
                    })
        tables_bundle["competitions"][code] = {
            "code": code,
            "comp_id_365": cid,
            "name": actual_name,
            "n_tables": len(st_list),
            "n_rows": len(all_rows),
            "rows": all_rows,
        }
        print(f"  [TABLE] {code:5s} id={cid:4d} | tables={len(st_list):2d} rows={len(all_rows):3d} | {actual_name}")
    except Exception as e:
        print(f"  [TBL ERR] {code:5s} id={cid}: {e}")

LIVE_TABLES_OUT.parent.mkdir(parents=True, exist_ok=True)
LIVE_TABLES_OUT.write_text(json.dumps(tables_bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print(f"  [OK] Saved {LIVE_TABLES_OUT.relative_to(ROOT).as_posix()} ({len(tables_bundle['competitions'])} competitions)")

# =============================================================================
# [4/5] Inspect matches.parquet leagues, season_twin.py, report.py & history_routes.py
# =============================================================================
print("\n=== [4/5] Inspecting matches.parquet + season_twin.py + report.py + history_routes.py ===")
try:
    import pandas as pd
    mp = ROOT / "artifacts" / "silver" / "matches.parquet"
    if mp.exists():
        df_m = pd.read_parquet(mp)
        print(f"  silver/matches.parquet: shape={df_m.shape}, cols={list(df_m.columns)}")
        lcol = next((c for c in ("league_code", "league", "div") if c in df_m.columns), None)
        dcol = next((c for c in ("date", "match_date", "utc_date") if c in df_m.columns), None)
        if lcol and dcol:
            df_m["_dt"] = pd.to_datetime(df_m[dcol], errors="coerce")
            grp = df_m.groupby(lcol).agg(n=(lcol, "size"), min_dt=("_dt", "min"), max_dt=("_dt", "max")).reset_index()
            print(f"  Total leagues in silver/matches.parquet: {len(grp)}")
            for _, row in grp.sort_values("max_dt", ascending=False).iterrows():
                print(f"    {str(row[lcol]):6s}: n={int(row['n']):6d} | {str(row['min_dt'])[:10]} -> {str(row['max_dt'])[:10]}")
    dcp = ROOT / "artifacts" / "simulation" / "live_dc_params.parquet"
    if dcp.exists():
        df_dc = pd.read_parquet(dcp)
        lc = next((c for c in ("league_code", "league") if c in df_dc.columns), None)
        print(f"  live_dc_params.parquet: shape={df_dc.shape}, leagues={sorted(df_dc[lc].unique().tolist()) if lc else list(df_dc.columns)}")
    trl = ROOT / "artifacts" / "gold" / "team_ratings_latest.parquet"
    if trl.exists():
        df_r = pd.read_parquet(trl)
        lc = next((c for c in ("league_code", "league") if c in df_r.columns), None)
        print(f"  team_ratings_latest.parquet: shape={df_r.shape}, cols={list(df_r.columns)[:12]}, n_leagues={df_r[lc].nunique() if lc else '?'}")
except Exception as e:
    print(f"  [PARQUET ERR] {e}")

# Show season_twin.py function signatures / league selection logic
st_py = ROOT / "src" / "pitchatlas" / "simulation" / "season_twin.py"
if st_py.exists():
    stl = st_py.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n  src/pitchatlas/simulation/season_twin.py ({len(stl)} lines) — defs & key config:")
    for i, ln in enumerate(stl, 1):
        if re.match(r"^(?:def |class |LIVE_|SEASON_|ACTIVE_)", ln) or "live_season_simulations" in ln or "as_of" in ln:
            print(f"    L{i:4d}: {ln[:130]}")

# Show report.py data dates / header
rp_py = ROOT / "src" / "pitchatlas" / "reporting" / "report.py"
if rp_py.exists():
    rpl = rp_py.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n  src/pitchatlas/reporting/report.py ({len(rpl)} lines) — key refs:")
    for i, ln in enumerate(rpl, 1):
        if any(k in ln for k in ("1995", "1993", "38 ", "def build", "def generate", "REPORT", "write_text", "live_summary", "arena_summary")):
            print(f"    L{i:4d}: {ln[:130]}")

# Show history_routes.py standings handler
hr_py = ROOT / "app" / "history_routes.py"
if hr_py.exists():
    hrl = hr_py.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n  app/history_routes.py ({len(hrl)} lines):")
    for i, ln in enumerate(hrl, 1):
        if "standings" in ln or "def " in ln or "@router" in ln or "@app" in ln:
            print(f"    L{i:4d}: {ln[:130]}")

# =============================================================================
# [5/5] TypeScript verification
# =============================================================================
print("\n=== [5/5] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1200])
        for p, orig in ts_backups.items():
            if p.suffix in (".ts", ".tsx", ".css"):
                p.write_text(orig, encoding="utf-8")