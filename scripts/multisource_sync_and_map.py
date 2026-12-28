from __future__ import annotations

import csv
import io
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
BRONZE_LIVE = ROOT / "artifacts" / "bronze" / "live_2026_27"
SIM_DIR = ROOT / "artifacts" / "simulation"
BAK_DIR = ROOT / "artifacts" / "backups"
MANIFEST_PATH = PUB / "players" / "manifest.json"
CACHE_PATH = PUB / "players" / "_365_sync_cache.json"
LIVE_TABLES_PATH = DATA_DIR / "live_tables_2026_27.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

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

def http_get(url: str, timeout: int = 12, accept: str = "*/*") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def http_json(url: str, timeout: int = 12) -> Any:
    return json.loads(http_get(url, timeout=timeout, accept="application/json").decode("utf-8", errors="replace"))

# =============================================================================
# [1/6] Wire CLUB_BADGE_MAP crests into UCL Finals + fix report/page.tsx 1993->1995
# =============================================================================
print("=== [1/6] UCL Finals Club Crests + report/page.tsx scope fix ===")
ip = SRC / "app" / "international" / "page.tsx"
ip_orig = ip.read_text(encoding="utf-8")
ip_new = ip_orig

club_helper = """
const lookupClubCrest = (name?: string | null): string | null => {
  if (!name) return null;
  const k = normalizeKey(name);
  return (
    CLUB_BADGE_MAP[k] ??
    CLUB_BADGE_MAP[k.replace(/\\b(fc|cf|ac|sc|afc|club)\\b/g, "").replace(/\\s+/g, " ").trim()] ??
    null
  );
};
"""
if "lookupClubCrest" not in ip_new and "const eloByNation =" in ip_new:
    ip_new = ip_new.replace("  const eloByNation =", club_helper + "\n  const eloByNation =", 1)

ucl_rx = re.compile(
    r'(<td className="px-3 py-2 font-semibold text-text-primary">)\{f\.winner\}(</td>\s*'
    r'<td className="num px-3 py-2 font-mono text-text-secondary">\{f\.score \|\| "[^"]*"\}</td>\s*'
    r'<td className="px-3 py-2 text-text-secondary">)\{f\.runner_up\}(</td>)'
)
ucl_repl = (
    r'\1<span className="inline-flex items-center gap-1.5">'
    r'{lookupClubCrest(f.winner) && (<img src={lookupClubCrest(f.winner)!} alt={f.winner} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}'
    r'<span>{f.winner}</span></span>\2'
    r'<span className="inline-flex items-center gap-1.5">'
    r'{lookupClubCrest(f.runner_up) && (<img src={lookupClubCrest(f.runner_up)!} alt={f.runner_up} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}'
    r'<span>{f.runner_up}</span></span>\3'
)
ip_new, n_ucl = ucl_rx.subn(ucl_repl, ip_new, count=1)
if ip_new != ip_orig:
    backup(ip)
    ip.write_text(ip_new, encoding="utf-8", newline="\n")
    print(f"  [OK] international/page.tsx: UCL Finals crests wired={n_ucl}")
else:
    print("  [SKIP] UCL Finals crests pattern not matched or already wired")

rep_pg = SRC / "app" / "report" / "page.tsx"
if rep_pg.exists():
    rp_orig = rep_pg.read_text(encoding="utf-8")
    rp_new = rp_orig.replace("1993 to 2026/27", "1995 to 2026/27")
    if rp_new != rp_orig:
        backup(rep_pg)
        rep_pg.write_text(rp_new, encoding="utf-8", newline="\n")
        print("  [OK] report/page.tsx: fixed Scope label 1993 -> 1995 to match silver/matches.parquet")

# =============================================================================
# [2/6] Multi-Source Live 2026/27 Match CSVs: football-data.co.uk (ALL 38 leagues!)
# =============================================================================
print("\n=== [2/6] Downloading LIVE 2026/27 match CSVs from football-data.co.uk ===")
BRONZE_LIVE.mkdir(parents=True, exist_ok=True)
EU_CODES = ["E0", "E1", "E2", "E3", "EC", "SP1", "SP2", "I1", "I2", "D1", "D2", "F1", "F2", "N1", "B1", "P1", "SC0", "SC1", "SC2", "SC3", "G1", "T1"]
EXTRA_CODES = ["AUT", "DNK", "SWZ", "POL", "ROU", "RUS", "JPN", "MEX", "BRA", "ARG", "USA", "NOR", "SWE", "CHN", "FIN", "IRL"]

fd_ok: dict[str, dict[str, Any]] = {}
for code in EU_CODES:
    u = f"https://www.football-data.co.uk/mmz4281/2627/{code}.csv"
    try:
        raw = http_get(u, timeout=12, accept="text/csv,*/*")
        txt = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(txt)))
        played = [r for r in rows if (r.get("HomeTeam") or "").strip() and (r.get("FTHG") or "").strip() != ""]
        if played:
            out_f = BRONZE_LIVE / f"fd_2627_{code}.csv"
            out_f.write_bytes(raw)
            dates = [r.get("Date", "") for r in played if r.get("Date")]
            fd_ok[code] = {"source": "football-data.co.uk/2627", "n": len(played), "first": dates[0] if dates else "", "last": dates[-1] if dates else ""}
            print(f"  [FD 26/27] {code:4s}: {len(played):4d} played | {dates[0] if dates else '?'} -> {dates[-1] if dates else '?'}")
        else:
            print(f"  [FD EMPTY] {code:4s}: {len(rows)} rows, 0 played")
    except Exception as e:
        print(f"  [FD MISS]  {code:4s}: {e}")

for code in EXTRA_CODES:
    u = f"https://www.football-data.co.uk/new/{code}.csv"
    try:
        raw = http_get(u, timeout=14, accept="text/csv,*/*")
        txt = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(txt)))
        latest_2026 = [r for r in rows if any(y in str(r.get("Season") or "") for y in ("2026", "2027")) or str(r.get("Date") or "").endswith(("2026", "26", "2027", "27"))]
        if latest_2026:
            out_f = BRONZE_LIVE / f"fd_extra_{code}.csv"
            out_f.write_bytes(raw)
            d_last = latest_2026[-1].get("Date", "")
            fd_ok[code] = {"source": "football-data.co.uk/new", "n_2026": len(latest_2026), "last": d_last, "seasons": sorted(set(str(r.get("Season") or "") for r in latest_2026))[-3:]}
            print(f"  [FD EXTRA] {code:4s}: {len(latest_2026):4d} rows in 2026/27 | last={d_last} | seasons={fd_ok[code]['seasons']}")
        else:
            print(f"  [FD EXTRA] {code:4s}: {len(rows)} total rows, no 2026/27 slice")
    except Exception as e:
        print(f"  [FD EXTRA MISS] {code:4s}: {e}")

# Also grab football-data.co.uk upcoming weekend fixtures (if available)
try:
    fx_raw = http_get("https://www.football-data.co.uk/fixtures.csv", timeout=10, accept="text/csv,*/*")
    fx_rows = list(csv.DictReader(io.StringIO(fx_raw.decode("utf-8-sig", errors="replace"))))
    (BRONZE_LIVE / "fd_fixtures.csv").write_bytes(fx_raw)
    print(f"  [FD FIXTURES] {len(fx_rows)} upcoming fixtures saved -> artifacts/bronze/live_2026_27/fd_fixtures.csv")
except Exception as e:
    print(f"  [FD FIXTURES] skipped: {e}")

# =============================================================================
# [3/6] Backfill ALL missing live tables via ESPN Standings API + 365Scores!
# =============================================================================
print("\n=== [3/6] Multi-source backfill for missing live tables (ESPN -> 365Scores) ===")
bundle = json.loads(LIVE_TABLES_PATH.read_text(encoding="utf-8")) if LIVE_TABLES_PATH.exists() else {"competitions": {}}
comps: dict[str, Any] = bundle.setdefault("competitions", {})

ESPN_SLUGS: dict[str, tuple[str, str]] = {
    "T1": ("tur.1", "Turkish Süper Lig"),
    "E1": ("eng.2", "EFL Championship"),
    "E2": ("eng.3", "EFL League One"),
    "E3": ("eng.4", "EFL League Two"),
    "EC": ("eng.5", "National League"),
    "SP2": ("esp.2", "LaLiga 2"),
    "I2": ("ita.2", "Serie B"),
    "D2": ("ger.2", "2. Bundesliga"),
    "F2": ("fra.2", "Ligue 2"),
    "SC1": ("sco.2", "Scottish Championship"),
    "G1": ("gre.1", "Greek Super League"),
    "AUT": ("aut.1", "Austrian Bundesliga"),
    "DNK": ("den.1", "Danish Superliga"),
    "SWZ": ("sui.1", "Swiss Super League"),
    "ROU": ("rou.1", "Romanian SuperLiga"),
    "RUS": ("rus.1", "Russian Premier League"),
    "ARG": ("arg.1", "Liga Profesional Argentina"),
    "NOR": ("nor.1", "Eliteserien"),
    "SWE": ("swe.1", "Allsvenskan"),
    "CHN": ("chn.1", "Chinese Super League"),
    "IRL": ("irl.1", "League of Ireland Premier"),
    "CAF": ("caf.champions", "CAF Champions League"),
    "LIB": ("conmebol.libertadores", "CONMEBOL Libertadores"),
    "SUD": ("conmebol.sudamericana", "CONMEBOL Sudamericana"),
    "FIN": ("fin.1", "Veikkausliiga"),
}

def parse_espn_standings(d: dict[str, Any]) -> list[dict[str, Any]]:
    rows_out: list[dict[str, Any]] = []
    children = d.get("children") or [d]
    for ch in children:
        gname = str(ch.get("name") or "")
        st = ch.get("standings") or {}
        entries = st.get("entries") or []
        for idx, ent in enumerate(entries, 1):
            team_obj = ent.get("team") or {}
            stats_map: dict[str, Any] = {}
            for s in ent.get("stats") or []:
                nm = str(s.get("name") or s.get("abbreviation") or "")
                stats_map[nm] = s.get("value")
            rows_out.append({
                "group": gname if len(children) > 1 else "",
                "pos": int(stats_map.get("rank") or idx),
                "team": str(team_obj.get("displayName") or team_obj.get("name") or ""),
                "played": int(stats_map["gamesPlayed"]) if stats_map.get("gamesPlayed") is not None else None,
                "won": int(stats_map["wins"]) if stats_map.get("wins") is not None else None,
                "drawn": int(stats_map["ties"]) if stats_map.get("ties") is not None else None,
                "lost": int(stats_map["losses"]) if stats_map.get("losses") is not None else None,
                "gf": int(stats_map["pointsFor"]) if stats_map.get("pointsFor") is not None else None,
                "ga": int(stats_map["pointsAgainst"]) if stats_map.get("pointsAgainst") is not None else None,
                "gd": int(stats_map["pointDifferential"]) if stats_map.get("pointDifferential") is not None else None,
                "points": int(stats_map["points"]) if stats_map.get("points") is not None else None,
            })
    return rows_out

espn_added = 0
for code, (slug, label) in ESPN_SLUGS.items():
    existing = comps.get(code)
    if existing and int(existing.get("n_rows") or 0) > 0:
        continue
    u = f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
    try:
        sd = http_json(u, timeout=10)
        time.sleep(0.08)
        rows = parse_espn_standings(sd)
        if rows:
            comps[code] = {
                "code": code,
                "source": f"espn:{slug}",
                "name": str(sd.get("name") or label),
                "n_tables": len(sd.get("children") or [1]),
                "n_rows": len(rows),
                "rows": rows,
            }
            espn_added += 1
            print(f"  [ESPN OK]  {code:5s} ({slug:22s}) -> {len(rows):3d} rows | {comps[code]['name']}")
        else:
            print(f"  [ESPN 0]   {code:5s} ({slug:22s}) -> 0 rows")
    except Exception as e:
        print(f"  [ESPN ERR] {code:5s} ({slug:22s}) -> {e}")

bundle["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
LIVE_TABLES_PATH.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
filled = sum(1 for v in comps.values() if int(v.get("n_rows") or 0) > 0)
print(f"  [OK] live_tables_2026_27.json now has {filled}/{len(comps)} competitions with LIVE rows (+{espn_added} from ESPN)")

# =============================================================================
# [4/6] Audit Luis Suárez separation + Ronaldo/CR7 duplicate keys + manifest stats
# =============================================================================
print("\n=== [4/6] Player manifest final sanity audit ===")
man = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_c = man.get("by_player_canonical") or {}
by_s = man.get("by_player_season") or {}
tier_counts: dict[str, int] = {}
for sv in by_s.values():
    t = str(sv.get("tier") or "none")
    tier_counts[t] = tier_counts.get(t, 0) + 1
print("  by_player_season tier breakdown:", dict(sorted(tier_counts.items(), key=lambda x: -x[1])))
print("  Luis Suárez separation check:")
print("    canonical['luis-su-rez'] =", by_c.get("luis-su-rez"))
for sk, sv in sorted(by_s.items()):
    if "su-rez" in sk or "suarez" in sk:
        print(f"    {sk:36s} -> y={sv.get('year')} club={sv.get('club')!r} | {sv.get('url')}")
print("  Empty canonical URLs:", sum(1 for v in by_c.values() if not v))
# Check remaining modern Ballon d'Or winners/podiums (>= 2016) in awards_history.parquet
try:
    import pandas as pd
    adf = pd.read_parquet(ROOT / "artifacts" / "gold" / "history" / "awards_history.parquet")
    bd = adf[(adf["award_id"].astype(str).str.upper() == "BALLON_DOR") & (adf["year"].astype(int) >= 2016)].sort_values(["year", "rank"], ascending=[False, True])
    cache = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
    print(f"  Ballon d'Or >= 2016 rows ({len(bd)}):")
    for _, r in bd.head(20).iterrows():
        pid = str(r["player_id"])
        ci = cache.get(pid) or {}
        print(f"    {r['year']} #{r['rank']} {r['player_name']:22s} | pid={pid:20s} | club={str(ci.get('club') or ''):20s} | url={by_c.get(pid)}")
except Exception as e:
    print("  Ballon d'Or check err:", e)

# =============================================================================
# [5/6] Dump exact code/schema needed to run ALL-LEAGUE Live Twins + Archive + Report
# =============================================================================
print("\n=== [5/6] Reading exact code/schemas for final overkill rebuild ===")
for label, rel, start, end in [
    ("app/api.py (/simulation/live*)", "app/api.py", 865, 955),
    ("app/history_routes.py (/standings)", "app/history_routes.py", 86, 114),
    ("src/pitchatlas/simulation/season_twin.py", "src/pitchatlas/simulation/season_twin.py", 130, 221),
    ("src/pitchatlas/reporting/report.py (top)", "src/pitchatlas/reporting/report.py", 1, 110),
    ("frontend/src/app/archive/page.tsx (tables)", "frontend/src/app/archive/page.tsx", 120, 190),
    ("frontend/src/app/archive/page.tsx (tabs)", "frontend/src/app/archive/page.tsx", 240, 305),
]:
    p = ROOT / rel
    if not p.exists():
        continue
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n--- {label} ({rel}:{start}-{min(end, len(lines))}) ---")
    for i in range(max(0, start - 1), min(len(lines), end)):
        print(f"  {i+1:4d}: {lines[i][:145]}")

# List all pipeline scripts under src/pitchatlas/
pa_py = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "pitchatlas").rglob("*.py"))
print("\n--- src/pitchatlas/ modules ---")
print(" ", pa_py)
# Check live_summary.json & simulation parquet schemas
lsj = json.loads((SIM_DIR / "live_summary.json").read_text(encoding="utf-8"))
print("\n--- live_summary.json keys & league[0] ---")
print("  top keys:", list(lsj.keys()))
if lsj.get("leagues"):
    print("  leagues[0]:", json.dumps(lsj["leagues"][0], indent=2))
try:
    import pandas as pd
    for nm in ("live_season_simulations", "live_at_stake", "live_position_distributions", "live_dc_params", "live_remaining_fixtures"):
        df = pd.read_parquet(SIM_DIR / f"{nm}.parquet")
        print(f"  {nm}.parquet: shape={df.shape}, cols={list(df.columns)}")
except Exception as e:
    print("  parquet schema err:", e)

# =============================================================================
# [6/6] TypeScript verification
# =============================================================================
print("\n=== [6/6] TypeScript verification ===")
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