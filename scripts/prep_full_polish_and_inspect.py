from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
BAK = ROOT / "artifacts" / "backups"

backups: dict[Path, str] = {}
def save_edit(p: Path, new_txt: str) -> bool:
    orig = p.read_text(encoding="utf-8")
    if new_txt == orig:
        return False
    if p not in backups:
        backups[p] = orig
        dst = BAK / p.relative_to(ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(p, dst)
    p.write_text(new_txt, encoding="utf-8", newline="\n")
    return True

# [1/3] Apply 100%-verified safe hygiene fixes right now
print("=== [1/3] Applying safe verified hygiene fixes ===")
for rel, reps in [
    ("frontend/src/app/archive/page.tsx", [("divide-[#222]", "divide-border-subtle"), ("rounded-2xl", "rounded-xl")]),
    ("frontend/src/components/SeasonLeaderboardCard.tsx", [("rounded-2xl", "rounded-xl")]),
]:
    p = ROOT / rel
    if p.exists():
        t = p.read_text(encoding="utf-8")
        for a, b in reps:
            t = t.replace(a, b)
        if save_edit(p, t):
            print(f"  [OK] {rel}: updated tokens/radii")
        else:
            print(f"  [SKIP] {rel}: already clean")

fm_src = ROOT / "reports" / "figures_manifest.json"
if fm_src.exists():
    fm_dst = PUB / "report-figures" / "figures_manifest.json"
    fm_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(fm_src, fm_dst)
    fm = json.loads(fm_src.read_text(encoding="utf-8"))
    print(f"  [OK] Staged figures_manifest.json ({len(fm) if isinstance(fm, list) else len(fm.get('figures', []))} entries)")

# Badge manifest counts + sample keys
bm = SRC / "lib" / "badgeManifest.ts"
if bm.exists():
    bt = bm.read_text(encoding="utf-8", errors="ignore")
    for name in ("CLUB_BADGE_MAP", "LEAGUE_BADGE_MAP", "NATION_BADGE_MAP"):
        m = re.search(rf"export const {name}[^=]*=\s*\{{([\s\S]*?)\n\}};", bt)
        cnt = len(re.findall(r':\s*"/', m.group(1))) if m else 0
        print(f"  [MANIFEST] {name}: {cnt} entries")

# [2/3] Print compact slices of target components for the surgical badge/UI patch
def show_full(rel: str, max_lines: int = 160) -> None:
    p = ROOT / rel
    if not p.exists():
        print(f"\n--- {rel} (MISSING) ---")
        return
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n--- {rel} ({len(lines)}L) ---")
    for i, ln in enumerate(lines[:max_lines], 1):
        print(f"  {i:3d}: {ln[:150]}")
    if len(lines) > max_lines:
        print(f"  ... ({len(lines) - max_lines} more lines)")

def show_hits(rel: str, terms: tuple[str, ...], ctx: int = 2, max_hits: int = 14) -> None:
    p = ROOT / rel
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n--- HITS {rel} ({len(lines)}L) ---")
    shown = 0
    used: set[int] = set()
    for i, ln in enumerate(lines):
        if any(t in ln for t in terms) and i not in used:
            lo, hi = max(0, i - ctx), min(len(lines), i + ctx + 1)
            for k in range(lo, hi):
                if k not in used:
                    used.add(k)
                    print(f"  {k+1:4d}: {lines[k][:145]}")
            print("  --")
            shown += 1
            if shown >= max_hits:
                break

print("\n=== [2/3] Compact component slices ===")
show_full("frontend/src/components/SportsBadges.tsx", 130)
show_full("frontend/src/app/simulation/live/[league]/page.tsx", 130)
show_hits("frontend/src/components/LeagueTwinDesk.tsx", ("interface ", "current_points", "base_points", "pointsOption", "color", "borderRadius", "<td", "<ChartCard", "as_of", "rounded-"), ctx=2, max_hits=18)
show_hits("frontend/src/components/ReportReader.tsx", ("<img", "src=", "figures", "url", "table", "<table", "th ", "td ", "lightbox", "selected", "markdown", "replace"), ctx=2, max_hits=18)
show_hits("frontend/src/components/DataTableChartDesk.tsx", ("interface ", "Column", "accessor", "render", "<td", "<tr", "club", "team", "home_team"), ctx=2, max_hits=12)
show_hits("frontend/src/components/LiveSimulationDesk.tsx", ("<td", "team", "home_team", "favourite", "league_code", "current_points", "base_points", "ChartCard"), ctx=1, max_hits=12)
show_hits("frontend/src/components/LeaguesDixonLab.tsx", ("<td", "team", "league_code", "home_team", "border-"), ctx=1, max_hits=10)
show_hits("frontend/src/components/InternationalClient.tsx", ("<td", "nation", "team", "winner", "runner_up", "flag"), ctx=1, max_hits=10)
show_hits("frontend/src/app/simulation/counterfactuals/page.tsx", ("columns", "team", "league", "DataTable"), ctx=1, max_hits=8)
show_hits("frontend/src/app/research/referee/page.tsx", ("columns", "team", "league", "DataTable"), ctx=1, max_hits=8)
show_hits("frontend/src/components/StudioUI.tsx", ("export function", "rounded-"), ctx=1, max_hits=10)

# [3/3] TypeScript verification
print("\n=== [3/3] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting!")
        print((tsc.stdout + tsc.stderr)[:1000])
        for p, orig in backups.items():
            p.write_text(orig, encoding="utf-8")