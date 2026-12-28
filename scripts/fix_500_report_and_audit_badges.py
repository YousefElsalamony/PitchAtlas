from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
SIM_DIR = ROOT / "artifacts" / "simulation"
SIM_BAK = ROOT / "artifacts" / "backups" / "artifacts" / "simulation"

# =============================================================================
# [1/6] Fix live_summary.json fixture_construction dict (kills 500 error!)
# =============================================================================
print("=== [1/6] Fixing live_summary.json fixture_construction schema ===")
live_sum_path = SIM_DIR / "live_summary.json"
bak_sum_path = SIM_BAK / "live_summary.json"

cur_sum = json.loads(live_sum_path.read_text(encoding="utf-8"))
bak_sum = json.loads(bak_sum_path.read_text(encoding="utf-8")) if bak_sum_path.exists() else {}

print(f"  Current fixture_construction type={type(cur_sum.get('fixture_construction')).__name__} val={cur_sum.get('fixture_construction')!r}")
if "fixture_construction" in bak_sum:
    print(f"  Backup  fixture_construction type={type(bak_sum.get('fixture_construction')).__name__} val={bak_sum.get('fixture_construction')!r}")

fc_bak = bak_sum.get("fixture_construction")
if isinstance(fc_bak, dict):
    fc_fixed = dict(fc_bak)
    # Refresh any matching count keys if present while preserving exact dict type/keys
    if "n_leagues" in fc_fixed:
        fc_fixed["n_leagues"] = len(cur_sum.get("leagues") or [])
    if "leagues" in fc_fixed and isinstance(fc_fixed["leagues"], list):
        fc_fixed["leagues"] = [m.get("league_code") for m in (cur_sum.get("leagues") or [])]
    if "note" in fc_fixed and isinstance(cur_sum.get("fixture_construction_note"), str):
        fc_fixed["note"] = cur_sum["fixture_construction_note"]
else:
    fc_fixed = {
        "method": "exact_unplayed_round_robin_plus_live_tables",
        "n_leagues": len(cur_sum.get("leagues") or []),
    }

cur_sum["fixture_construction"] = fc_fixed
# Also check for any other top-level key type mismatch vs backup
for k, bv in bak_sum.items():
    if k in cur_sum and type(cur_sum[k]) is not type(bv):
        print(f"  [TYPE DIFF] {k}: cur={type(cur_sum[k]).__name__} vs bak={type(bv).__name__}")

tmp_sum = SIM_DIR / "live_summary.json.tmp"
tmp_sum.write_text(json.dumps(cur_sum, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
json.loads(tmp_sum.read_text(encoding="utf-8"))
os.replace(tmp_sum, live_sum_path)
print(f"  [OK] Restored fixture_construction as dict: keys={list(fc_fixed.keys())}")

# Inspect LiveSummaryResponse & LiveTableRow definitions in app/api.py (or schemas)
for rel in ("app/api.py", "app/schemas.py"):
    p = ROOT / rel
    if not p.exists():
        continue
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    for i, ln in enumerate(lines, 1):
        if re.match(r"^class (LiveSummaryResponse|LiveTableRow|LiveLeagueMeta)", ln):
            print(f"\n  --- {rel}:{i} ---")
            for k in range(i - 1, min(len(lines), i + 28)):
                print(f"    {k+1:4d}: {lines[k]}")

# =============================================================================
# [2/6] Locate & stage ALL Report figure PNGs into frontend/public/report-figures/
# =============================================================================
print("\n=== [2/6] Locating & staging Report figures + inspecting report/page.tsx ===")
rep_md_cands = list(ROOT.glob("reports/PITCHATLAS_RESEARCH_REPORT.md")) + list(ROOT.rglob("PITCHATLAS_RESEARCH_REPORT.md"))
rep_md = next((p for p in rep_md_cands if "backups" not in p.parts), None)
fig_stage = PUB / "report-figures"
fig_stage.mkdir(parents=True, exist_ok=True)

all_figs_on_disk: dict[str, Path] = {}
for base in (ROOT / "reports", ROOT / "artifacts", PUB):
    if not base.exists():
        continue
    for fp in base.rglob("*"):
        if fp.is_file() and fp.suffix.lower() in (".png", ".svg", ".webp", ".jpg") and "backups" not in fp.parts and "players" not in fp.parts:
            all_figs_on_disk.setdefault(fp.name, fp)

print(f"  Non-player image files found on disk: {len(all_figs_on_disk)}")
fig_samples = [p.relative_to(ROOT).as_posix() for n, p in sorted(all_figs_on_disk.items()) if "fig" in n.lower() or "report" in p.as_posix().lower()]
for s in fig_samples[:20]:
    print(f"    disk: {s}")

if rep_md:
    md_txt = rep_md.read_text(encoding="utf-8", errors="ignore")
    refs = re.findall(r"!\[([^\]]*)\]\(([^)]+)\)", md_txt)
    print(f"\n  Report MD: {rep_md.relative_to(ROOT).as_posix()} ({len(refs)} image reference(s)):")
    copied = 0
    for alt, raw_src in refs:
        fname = Path(raw_src.strip().split("?")[0]).name
        src_fp = (rep_md.parent / raw_src.strip()).resolve()
        if not src_fp.exists():
            src_fp = all_figs_on_disk.get(fname, Path("__missing__"))
        if src_fp.exists():
            dst = fig_stage / fname
            shutil.copy2(src_fp, dst)
            copied += 1
            print(f"    [STAGED] {alt:28s} | md={raw_src!r:42s} <- {src_fp.relative_to(ROOT).as_posix()}")
        else:
            print(f"    [MISS]   {alt:28s} | md={raw_src!r}")
    print(f"  Staged {copied}/{len(refs)} report figure(s) -> frontend/public/report-figures/")
else:
    print("  [WARN] PITCHATLAS_RESEARCH_REPORT.md not found")

# Inspect report/page.tsx image & markdown rendering
rep_pg = SRC / "app" / "report" / "page.tsx"
if rep_pg.exists():
    rlines = rep_pg.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n  --- frontend/src/app/report/page.tsx ({len(rlines)} lines) ---")
    for i, ln in enumerate(rlines, 1):
        print(f"    {i:3d}: {ln[:150]}")

# =============================================================================
# [3/6] Independent FastAPI TestClient Smoke Test across ALL 27+ endpoints
# =============================================================================
print("\n=== [3/6] Smoke-testing ALL 27 FastAPI endpoints (isolated per route) ===")
ENDPOINTS = [
    "/simulation/live",
    "/simulation/live/table/E0",
    "/simulation/live/table/SP1",
    "/simulation/live/table/D1",
    "/simulation/live/table/I1",
    "/simulation/live/table/F1",
    "/simulation/live/table/N1",
    "/simulation/live/table/P1",
    "/simulation/live/table/T1",
    "/simulation/live/table/E1",
    "/simulation/live/table/EGY",
    "/simulation/live/table/SAU",
    "/simulation/live/table/AUT",
    "/simulation/live/at-stake?league_code=E0&limit=5",
    "/history/competitions",
    "/history/standings/UCL",
    "/history/standings/UEL",
    "/history/standings/UECL",
    "/history/standings/CAF",
    "/history/standings/AFC",
    "/history/standings/LIB",
    "/history/standings/E0",
    "/history/standings/SWZ",
    "/history/standings/ROU",
    "/history/standings/EGY",
    "/history/standings/SAU",
    "/history/awards/ballon_dor",
    "/history/awards/ballon-dor",
]
try:
    from fastapi.testclient import TestClient
    api_mod = importlib.import_module("app.api")
    client = TestClient(api_mod.app, raise_server_exceptions=False)
    passed = 0
    for ep in ENDPOINTS:
        try:
            r = client.get(ep)
            ok = r.status_code == 200
            info = ""
            if ok:
                j = r.json()
                if isinstance(j, list):
                    info = f"len={len(j)}"
                    if ep == "/simulation/live/table/SP1" and j:
                        info += f" | row0_keys={list(j[0].keys())[:10]} | barca_bp={j[0].get('base_points')}"
                    if "ballon" in ep:
                        has_aitana = any("bonmat" in str(x.get("player_name", "")).lower() for x in j)
                        r26 = [x.get("rank") for x in j if x.get("year") == 2026]
                        info += f" | aitana={has_aitana} | 2026_ranks={r26}"
                        if has_aitana or r26 != [1, 2, 3]:
                            ok = False
                elif isinstance(j, dict):
                    if "leagues" in j:
                        info = f"leagues={len(j['leagues'])} | sample={j['leagues'][0].get('league_code')}:{j['leagues'][0].get('title_favourite')}"
                    elif "rows" in j:
                        info = f"season={j.get('season_label')} rows={len(j['rows'])}"
                        if len(j["rows"]) == 0:
                            ok = False
            else:
                info = r.text[:140].replace("\n", " ")
            if ok:
                passed += 1
            print(f"  [{'OK' if ok else 'FAIL':4s}] {r.status_code} {ep:48s} {info}")
        except Exception as e_ep:
            print(f"  [ERR ] --- {ep:48s} {e_ep}")
    print(f"  Smoke test total: {passed}/{len(ENDPOINTS)} passed")
except Exception as e:
    print(f"  [WARN] TestClient init error: {e}")

# Also inspect any /report API routes in app/
for p in sorted((ROOT / "app").glob("*.py")):
    txt = p.read_text(encoding="utf-8", errors="ignore")
    for i, ln in enumerate(txt.splitlines(), 1):
        if "report" in ln.lower() and ("@app." in ln or "StaticFiles" in ln or "figures" in ln.lower()):
            print(f"  [API REPORT REF] {p.name}:{i}: {ln[:130]}")

# =============================================================================
# [4/6] Inspect Live Twins JSX (CUR PTS, Ladder bars, stray circle, badges)
# =============================================================================
print("\n=== [4/6] Inspecting Live Twins frontend code ===")
lt_files = []
for f in sorted(SRC.rglob("*.tsx")):
    t = f.read_text(encoding="utf-8", errors="ignore")
    if "Expected Points Ladder" in t or "Projected Final Standings" in t:
        lt_files.append(f)
        print(f"  Match: {f.relative_to(ROOT).as_posix()} ({len(t.splitlines())} lines)")
        lines = t.splitlines()
        for idx, ln in enumerate(lines, 1):
            if any(k in ln for k in ("CUR PTS", "cur_pts", "base_points", "current_points", "as_of_date", "updated as of", "Emerald: title contenders", "Expected Points Ladder", "animate-spin", "rounded-full border", "TITLE FAVOURITE", "RUNNER-UP", "PROGRESS")):
                lo, hi = max(0, idx - 2), min(len(lines), idx + 4)
                print(f"    @L{idx}:")
                for k in range(lo, hi):
                    print(f"      {k+1:4d}: {lines[k][:145]}")

# =============================================================================
# [5/6] Full Repo Badge Maps + All Pages + Visual Consistency Audit
# =============================================================================
print("\n=== [5/6] Full Repo Badge Maps + Every Route + Visual Consistency Audit ===")

# Find public asset folders
print("  frontend/public/ subdirs:")
for d in sorted(PUB.iterdir()):
    if d.is_dir():
        cnt = sum(1 for _ in d.rglob("*") if _.is_file())
        print(f"    public/{d.name:20s}: {cnt:5d} files")

# Find badge map exports
print("\n  Badge / Crest map definitions in frontend/src/:")
for f in sorted(SRC.rglob("*.ts*")):
    t = f.read_text(encoding="utf-8", errors="ignore")
    for m in re.finditer(r"export (?:const|function|default function) (\w*(?:BADGE|CREST|FLAG|LOGO|Badge|Crest|Flag|Logo|normalizeKey)\w*)", t):
        print(f"    {f.relative_to(ROOT).as_posix():50s} -> {m.group(1)}")

# Audit every page.tsx and key component
print("\n  All page.tsx routes & badge usage:")
for pg in sorted((SRC / "app").rglob("page.tsx")):
    t = pg.read_text(encoding="utf-8", errors="ignore")
    n_lines = len(t.splitlines())
    uses_club = bool(re.search(r"CLUB_BADGE|ClubBadge|crest|badges/clubs|/clubs/", t))
    uses_nation = bool(re.search(r"NATION_BADGE|NationBadge|FLAG_MAP|flag|/flags/|/nations/", t))
    uses_league = bool(re.search(r"LEAGUE_BADGE|LeagueBadge|/leagues/", t))
    has_team_words = bool(re.search(r"home_team|away_team|club_name|team_name|favourite|\.team\b|nation\b", t))
    radii = sorted(set(re.findall(r"rounded-(?:none|sm|md|lg|xl|2xl|3xl|full)", t)))
    hex_dark = sorted(set(re.findall(r"(?:bg|border|divide|text)-\[#[0-9a-fA-F]{3,6}\]", t)))
    print(f"    {pg.relative_to(SRC / 'app').as_posix():36s} | {n_lines:4d}L | teamData={str(has_team_words):5s} | club={str(uses_club):5s} nat={str(uses_nation):5s} lg={str(uses_league):5s} | radii={radii} | hex={hex_dark[:5]}")

# Shared components inventory
print("\n  frontend/src/components/:")
comp_dir = SRC / "components"
if comp_dir.exists():
    for c in sorted(comp_dir.rglob("*.tsx")):
        t = c.read_text(encoding="utf-8", errors="ignore")
        uses_b = bool(re.search(r"BADGE|Badge|CREST|FLAG|LOGO", t))
        radii = sorted(set(re.findall(r"rounded-(?:none|sm|md|lg|xl|2xl|3xl|full)", t)))
        print(f"    {c.relative_to(comp_dir).as_posix():36s} | {len(t.splitlines()):4d}L | badge={str(uses_b):5s} | radii={radii}")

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
        print("  [ERR] tsc failed!")
        print((tsc.stdout + tsc.stderr)[:1200])