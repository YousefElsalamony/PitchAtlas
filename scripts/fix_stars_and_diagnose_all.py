from __future__ import annotations

import datetime as dt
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

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
NATIONS_DIR = PUB / "badges" / "nations"
PLAYERS_DIR = PUB / "players"
MANIFEST_PATH = PLAYERS_DIR / "manifest.json"
CACHE_PATH = PLAYERS_DIR / "_365_sync_cache.json"
DIAG_OUT = ROOT / "artifacts" / "overkill_diag.txt"
BACKUP_DIR = ROOT / "artifacts" / "backups"

UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
UA_WIKI = "PitchAtlasLocalSync/1.3 (https://github.com/YousefElsalamony/PitchAtlas; local-dev) Python-urllib/3.12"

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def http_get(url: str, ua: str = UA_BROWSER, timeout: int = 10, accept: str = "*/*", retries: int = 1) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(0.5 * (attempt + 1))
    raise last_err if last_err else RuntimeError("http_get failed")

def http_json(url: str, ua: str = UA_BROWSER, timeout: int = 10) -> tuple[int, object]:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return resp.status, json.loads(raw.decode("utf-8", errors="replace"))

def search_365(query: str) -> dict:
    u = (
        "https://webws.365scores.com/web/search/?appTypeId=5&langId=1"
        "&timezoneName=Africa/Cairo&userCountryId=21&query="
        + urllib.parse.quote(query)
    )
    try:
        _, obj = http_json(u, ua=UA_BROWSER, timeout=9)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def download_365_athlete(aid: int, image_version=None) -> bytes | None:
    urls = []
    if image_version not in (None, "", 0, "0"):
        urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v{image_version}/Athletes/{aid}")
    urls.extend([
        f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v1/Athletes/{aid}",
        f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/Athletes/{aid}",
    ])
    for u in urls:
        try:
            raw = http_get(u, ua=UA_BROWSER, timeout=8, accept="image/png,image/*")
            if len(raw) > 1500:
                return raw
        except Exception:
            continue
    return None

def render_studio_white_square(raw: bytes, dest: Path, canvas_size: int = 320, require_studio: bool = True) -> tuple[bool, str]:
    try:
        with Image.open(io.BytesIO(raw)) as src_im:
            rgba = src_im.convert("RGBA")
            w, h = rgba.size
            if w < 80 or h < 80:
                return False, f"tiny {w}x{h}"
            corners = [
                rgba.getpixel((2, 2)),
                rgba.getpixel((w - 3, 2)),
                rgba.getpixel((2, max(2, h // 5))),
                rgba.getpixel((w - 3, max(2, h // 5))),
            ]
            studio_hits = sum(1 for (r, g, b, a) in corners if a < 25 or (r >= 240 and g >= 240 and b >= 240))
            if require_studio and studio_hits < 3:
                return False, f"non-studio corners ({studio_hits}/4)"
            has_alpha = any(c[3] < 25 for c in corners)
            bbox = rgba.split()[3].getbbox() if has_alpha else (0, 0, w, h)
            if not bbox:
                return False, "empty alpha"
            cropped = rgba.crop(bbox)
            cw, ch = cropped.size
            scale = min((canvas_size * 0.94) / cw, (canvas_size * 0.92) / ch)
            nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
            resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (canvas_size, canvas_size), (255, 255, 255))
            canvas.paste(resized.convert("RGB"), ((canvas_size - nw) // 2, canvas_size - nh), mask=resized.split()[3])
            dest.parent.mkdir(parents=True, exist_ok=True)
            canvas.save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h}->{canvas_size} c={studio_hits}/4 ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, str(e)

def save_png(raw: bytes, dest: Path) -> tuple[bool, str]:
    with Image.open(io.BytesIO(raw)) as im:
        rgba = im.convert("RGBA")
        dest.parent.mkdir(parents=True, exist_ok=True)
        rgba.save(dest, format="PNG")
        return True, f"{rgba.size[0]}x{rgba.size[1]} ({dest.stat().st_size:,} B)"

def mtime_str(p: Path) -> str:
    return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")

# =============================================================================
# [1/5] Move *.bak files out of frontend/src/ + fix Menorca flag
# =============================================================================
print("=== [1/5] Hygiene: move .bak files out of src/ + fetch Menorca flag ===")
moved_baks = 0
for bak in list(SRC.rglob("*.bak")):
    rel = bak.relative_to(ROOT)
    dst = BACKUP_DIR / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(bak), str(dst))
    moved_baks += 1
    print(f"  [MOVED] {rel.as_posix()} -> {dst.relative_to(ROOT).as_posix()}")
print(f"  Total .bak moved: {moved_baks}")

bm_path = SRC / "lib" / "badgeManifest.ts"
bm_txt = bm_path.read_text(encoding="utf-8")
m_nat = re.search(r"export const NATION_BADGE_MAP: Record<string, string> = (\{[\s\S]*?\});", bm_txt)
nation_map: dict[str, str] = json.loads(m_nat.group(1)) if m_nat else {}
if "menorca" not in nation_map:
    men_ok = False
    for title in ("Menorca", "Bandera_de_Menorca"):
        try:
            u = (
                "https://en.wikipedia.org/w/api.php?action=query&titles="
                + urllib.parse.quote(title)
                + "&prop=pageimages&piprop=thumbnail&pithumbsize=120&redirects=1&format=json"
            )
            _, d = http_json(u, ua=UA_WIKI, timeout=10)
            time.sleep(0.75)
            for pg in (((d or {}).get("query") or {}).get("pages") or {}).values():
                src = ((pg.get("thumbnail") or {}).get("source") or "").strip()
                if src:
                    raw = http_get(src, ua=UA_WIKI, timeout=10, accept="image/*")
                    ok, info = save_png(raw, NATIONS_DIR / "menorca.png")
                    if ok:
                        nation_map["menorca"] = "/badges/nations/menorca.png"
                        bm_clean = re.sub(r"\n*export const NATION_BADGE_MAP: Record<string, string> = \{[\s\S]*?\};\s*", "\n", bm_txt).rstrip() + "\n"
                        bm_path.write_text(
                            bm_clean + "\nexport const NATION_BADGE_MAP: Record<string, string> = "
                            + json.dumps(dict(sorted(nation_map.items())), indent=2, ensure_ascii=False) + ";\n",
                            encoding="utf-8", newline="\n",
                        )
                        print(f"  [OK] Menorca flag saved from Wiki ({title}): {info} (NATION_BADGE_MAP={len(nation_map)} keys)")
                        men_ok = True
                        break
            if men_ok:
                break
        except Exception as e:
            print(f"  [WARN] Menorca ({title}): {e}")
    if not men_ok:
        print("  [MISS] Menorca flag still unavailable")

# =============================================================================
# [2/5] Fix Rodri (FC Barcelona, 2026) & Bruno Duarte (Vasco da Gama, 2026)
#       + inspect david-villa (131 vs 126276) & franz-beckenbauer-1 (58634)
# =============================================================================
print("\n=== [2/5] Fixing Rodri (Barcelona) + Bruno Duarte (Vasco) + legend audit ===")
manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_canon: dict[str, str] = manifest.get("by_player_canonical") or {}
by_season: dict[str, dict] = manifest.get("by_player_season") or {}
cache: dict[str, dict] = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}

def apply_fix(pid: str, raw: bytes, tier: str, club: str, src_id, require_studio: bool = True) -> tuple[bool, str]:
    dest = PLAYERS_DIR / pid / "studio_365.jpg"
    ok, info = render_studio_white_square(raw, dest, require_studio=require_studio)
    if not ok:
        return False, info
    url = f"/players/{pid}/studio_365.jpg"
    by_canon[pid] = url
    for sk, sinfo in list(by_season.items()):
        if sk.split("::", 1)[0] == pid and sinfo.get("era") != "vintage" and int(sinfo.get("year") or 9999) >= 1995:
            by_season[sk] = {**sinfo, "url": url, "tier": tier}
    cache[pid] = {"status": "OK", "id": src_id, "url": url, "club": club, "source": tier}
    return True, info

def try_365_player(pid: str, queries: list[str], club_tokens: tuple[str, ...], name_tokens: tuple[str, ...]) -> tuple[bool, str]:
    seen_cands = []
    for q in queries:
        d = search_365(q)
        time.sleep(0.15)
        for a in (d.get("athletes") or []):
            if a.get("sportId") not in (None, 1):
                continue
            nm = norm_key(str(a.get("name") or ""))
            cl = norm_key(str(a.get("clubName") or ""))
            seen_cands.append((a.get("id"), a.get("name"), a.get("clubName"), a.get("imageVersion")))
            if not any(nt in nm for nt in name_tokens):
                continue
            if not any(ct in cl for ct in club_tokens):
                continue
            raw = download_365_athlete(int(a["id"]), a.get("imageVersion"))
            if raw:
                ok, info = apply_fix(pid, raw, "studio_365", str(a.get("clubName") or ""), int(a["id"]))
                if ok:
                    return True, f"id={a['id']} {a.get('name')} ({a.get('clubName')}) | {info}"
    return False, f"no match; cands={seen_cands[:8]}"

def try_espn_player(pid: str, query: str, club_hint: tuple[str, ...]) -> tuple[bool, str]:
    try:
        u = "https://site.api.espn.com/apis/common/v3/search?query=" + urllib.parse.quote(query) + "&type=player&sport=soccer&limit=8"
        _, d = http_json(u, ua=UA_BROWSER, timeout=9)
        cands = (d or {}).get("items") or []
        for it in cands:
            dn = norm_key(str(it.get("displayName") or ""))
            desc = norm_key(json.dumps(it, ensure_ascii=False))
            eid = str(it.get("id") or "")
            if not eid.isdigit():
                continue
            if club_hint and not any(ch in desc for ch in club_hint) and len(cands) > 1:
                continue
            h_url = f"https://a.espncdn.com/i/headshots/soccer/players/full/{eid}.png"
            try:
                raw = http_get(h_url, ua=UA_BROWSER, timeout=8, accept="image/png,image/*")
                if len(raw) > 2500:
                    ok, info = apply_fix(pid, raw, "studio_espn", str(club_hint[0] if club_hint else ""), f"espn:{eid}", require_studio=False)
                    if ok:
                        return True, f"ESPN id={eid} {it.get('displayName')} | {info}"
            except Exception:
                continue
        return False, f"ESPN no hit ({[(x.get('id'), x.get('displayName')) for x in cands[:5]]})"
    except Exception as e:
        return False, f"ESPN err: {e}"

# Rodri -> FC Barcelona (2026)
r_ok, r_msg = try_365_player("rodri", ["Rodri Barcelona", "Rodrigo Hernandez Barcelona", "Rodri", "Rodrigo"], ("barcelona", "barca", "manchester city", "man city"), ("rodri", "rodrigo"))
if not r_ok:
    print(f"  [RODRI 365] miss -> {r_msg}")
    r_ok, r_msg = try_espn_player("rodri", "Rodri", ("barcelona", "manchester city", "spain"))
print(f"  [RODRI] ok={r_ok} | {r_msg}")
if not r_ok:
    cache["rodri"] = {"status": "UNLINKED", "reason": "verified Barcelona/Man City cutout not matched yet"}

# Bruno Duarte -> Vasco da Gama (2026)
b_ok, b_msg = try_365_player("bruno-duarte", ["Bruno Duarte Vasco", "Bruno Duarte", "Bruno Duarte da Silva"], ("vasco", "red star", "crvena", "zvezda", "farense"), ("bruno duarte", "duarte"))
if not b_ok:
    print(f"  [BRUNO DUARTE 365] miss -> {b_msg}")
    b_ok, b_msg = try_espn_player("bruno-duarte", "Bruno Duarte", ("vasco", "red star"))
print(f"  [BRUNO DUARTE] ok={b_ok} | {b_msg}")
if not b_ok:
    cache["bruno-duarte"] = {"status": "UNLINKED", "reason": "verified Vasco/Red Star cutout not matched yet"}

# Audit franz-beckenbauer-1 & david-villa IDs
for q_nm in ("Franz Beckenbauer", "David Villa"):
    d = search_365(q_nm)
    print(f"  [365 AUDIT {q_nm}]:", [(a.get("id"), a.get("name"), a.get("clubName"), a.get("imageVersion")) for a in (d.get("athletes") or [])[:5]])
try:
    _, ath_d = http_json("https://webws.365scores.com/web/athletes/?appTypeId=5&langId=1&athletes=131,126276,58634", ua=UA_BROWSER, timeout=8)
    print("  [365 ATHLETES DETAIL]:", [(a.get("id"), a.get("name"), a.get("clubId"), a.get("birthDate"), a.get("countryId")) for a in (ath_d or {}).get("athletes") or []])
except Exception as e:
    print(f"  [365 ATHLETES DETAIL] skipped: {e}")

# Double check if franz-beckenbauer-1 has vintage commons portrait to restore instead of modern 365Scores
fb_folder = PLAYERS_DIR / "franz-beckenbauer-1"
if fb_folder.exists():
    print("  [franz-beckenbauer-1 files]:", sorted(p.name for p in fb_folder.iterdir()))

MANIFEST_PATH.write_text(
    json.dumps({"by_player_season": dict(sorted(by_season.items())), "by_player_canonical": dict(sorted(by_canon.items()))}, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8", newline="\n",
)
CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

# =============================================================================
# [3/5] Probe ALL local FastAPI endpoints (Live Twins / Arena / Research / Report / History)
# =============================================================================
print("\n=== [3/5] Probing FastAPI endpoints on 127.0.0.1:8000 ===")
diag: list[str] = ["=== FASTAPI ENDPOINT PROBES ==="]
def probe(ep: str) -> None:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:8000{ep}", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read()
            txt = raw.decode("utf-8", errors="replace")
            info = f"  [{resp.status}] {ep:34s} ({len(raw):7,d} B)"
            try:
                j = json.loads(txt)
                if isinstance(j, dict):
                    ks = list(j.keys())[:10]
                    extra = []
                    for k in ("standings", "table", "rows", "clubs", "teams", "leagues", "fixtures", "leverage_matches"):
                        if isinstance(j.get(k), list):
                            extra.append(f"{k}={len(j[k])}")
                    for k in ("as_of", "updated_at", "season", "league", "n_clubs", "total_matches"):
                        if j.get(k) not in (None, ""):
                            extra.append(f"{k}={j[k]!r}")
                    info += f" | keys={ks} | {', '.join(extra)}"
                elif isinstance(j, list):
                    info += f" | list len={len(j)}"
            except Exception:
                info += f" | text={txt[:80]!r}"
            print(info)
            diag.append(info)
    except Exception as e:
        info = f"  [ERR] {ep:34s} -> {e}"
        print(info)
        diag.append(info)

for ep in (
    "/simulation/live",
    "/simulation/live/SP1",
    "/simulation/live/E0",
    "/simulation/live/D1",
    "/simulation/live/I1",
    "/simulation/live/F1",
    "/simulation/live/N1",
    "/simulation/live/P1",
    "/simulation/live/T1",
    "/simulation/live/E1",
    "/simulation/live/EGY",
    "/simulation/live/SAU",
    "/arena/summary",
    "/research/summary",
    "/report",
    "/history/awards",
    "/history/awards/ballon-dor",
    "/history/awards/ballon_dor",
):
    probe(ep)

# =============================================================================
# [4/5] Inventory artifacts/, scripts/, app/*routes*.py & frontend pages
# =============================================================================
print("\n=== [4/5] Artifacts, scripts, FastAPI routes & frontend page wiring ===")
diag.append("\n=== SCRIPTS INVENTORY ===")
scripts_dir = ROOT / "scripts"
if scripts_dir.exists():
    for f in sorted(scripts_dir.rglob("*.py")):
        if any(w in f.name.lower() for w in ("live", "sim", "twin", "arena", "research", "report", "sync", "build", "fetch", "pipeline", "hist")):
            line = f"  {f.relative_to(ROOT).as_posix():55s} ({f.stat().st_size:8,d} B, {mtime_str(f)})"
            print(line)
            diag.append(line)

diag.append("\n=== ARTIFACTS DIRECTORY (TOP 2 LEVELS + LIVE TWINS) ===")
art_dir = ROOT / "artifacts"
if art_dir.exists():
    for p in sorted(art_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(art_dir).as_posix()
        if any(seg in rel.lower() for seg in ("backup", "cache", "tmp", "__pycache__")):
            continue
        if rel.count("/") <= 2 or any(k in rel.lower() for k in ("live", "arena", "research", "report", "twin", "sim")):
            line = f"  artifacts/{rel:58s} ({p.stat().st_size:10,d} B, {mtime_str(p)})"
            diag.append(line)
    # Print summary counts per subfolder + all live simulation files
    counts: dict[str, int] = {}
    for p in art_dir.rglob("*"):
        if p.is_file():
            top = p.relative_to(art_dir).parts[0]
            counts[top] = counts.get(top, 0) + 1
    print("  artifacts/ subfolder file counts:", counts)
    live_files = sorted(p for p in art_dir.rglob("*") if p.is_file() and any(k in p.as_posix().lower() for k in ("live", "twin", "simulation", "arena", "report")))
    for lf in live_files[:40]:
        print(f"    {lf.relative_to(ROOT).as_posix():62s} ({lf.stat().st_size:9,d} B, {mtime_str(lf)})")

# Inspect frontend/public/data/
print("  frontend/public/data/ files:")
if (PUB / "data").exists():
    for df in sorted((PUB / "data").rglob("*")):
        if df.is_file():
            print(f"    {df.relative_to(ROOT).as_posix():62s} ({df.stat().st_size:9,d} B, {mtime_str(df)})")

# List all FastAPI routes under app/
print("\n  FastAPI route decorators under app/:")
app_dir = ROOT / "app"
route_rx = re.compile(r'@(?:app|router)\.(?:get|post)\(\s*["\']([^"\']+)["\']')
if app_dir.exists():
    for pyf in sorted(app_dir.rglob("*.py")):
        txt = pyf.read_text(encoding="utf-8", errors="ignore")
        routes = route_rx.findall(txt)
        if routes:
            print(f"    {pyf.relative_to(ROOT).as_posix()}: {routes}")
            diag.append(f"  ROUTES {pyf.relative_to(ROOT).as_posix()}: {routes}")

# Extract fetch calls & report metadata mismatches from frontend pages
print("\n  Frontend API/data fetches & key lines:")
api_rx = re.compile(r'["\'](?:/api/|/data/|/simulation|/arena|/research|/report|/history)[^"\']*["\']|`(?:/api/|/data/|/simulation|/arena|/research|/report|/history)[^`]*`')
for rel in (
    "src/app/simulation/live/page.tsx",
    "src/app/simulation/live/[league]/page.tsx",
    "src/app/arena/page.tsx",
    "src/app/research/page.tsx",
    "src/app/report/page.tsx",
):
    fp = FE / rel
    if not fp.exists():
        continue
    txt = fp.read_text(encoding="utf-8", errors="ignore")
    lines = txt.splitlines()
    hits = sorted(set(api_rx.findall(txt)))
    print(f"    {rel} ({len(lines)} lines) -> endpoints={hits}")
    diag.append(f"\nFILE {rel} ({len(lines)} lines) -> endpoints={hits}")
    if "report/page.tsx" in rel:
        for i, ln in enumerate(lines, 1):
            if any(tok in ln for tok in ("72ch", "1993", "1995", "38 ", "FORMAT", "SCOPE", "DATA POLICY", "Generated", "report.md")):
                print(f"      L{i:3d}: {ln.strip()[:140]}")
    if "[league]/page.tsx" in rel:
        for i, ln in enumerate(lines, 1):
            if any(tok in ln for tok in ("fetch", "getLive", "standings", "table", "updated_at", "as_of", "AUT", "EXTRA", "LEAGUES", "title_fav", "n_clubs", "leverage")):
                print(f"      L{i:3d}: {ln.strip()[:140]}")

DIAG_OUT.parent.mkdir(parents=True, exist_ok=True)
DIAG_OUT.write_text("\n".join(diag) + "\n", encoding="utf-8", newline="\n")
print(f"\n  [OK] Full diagnostic saved to {DIAG_OUT.relative_to(ROOT).as_posix()}")

# =============================================================================
# [5/5] TypeScript check
# =============================================================================
print("\n=== [5/5] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("  [OK] npx tsc --noEmit passed (0 errors)" if tsc.returncode == 0 else (tsc.stdout + tsc.stderr)[:1200])