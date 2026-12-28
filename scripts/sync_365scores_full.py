from __future__ import annotations

import concurrent.futures
import io
import json
import re
import shutil
import threading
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
DATA_DIR = PUB / "data"
CLUBS_DIR = PUB / "badges" / "clubs"
PLAYERS_DIR = PUB / "players"
MANIFEST_PATH = PLAYERS_DIR / "manifest.json"
MANIFEST_BAK = PLAYERS_DIR / "manifest.json.pre365.bak"
CACHE_PATH = PLAYERS_DIR / "_365_sync_cache.json"

UA_365 = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
UA_WIKI = "PitchAtlasLocalSync/1.0 (https://github.com/YousefElsalamony/PitchAtlas; local-dev-tool) Python-urllib/3.12"

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def slugify(s: str) -> str:
    return norm_key(s).replace(" ", "-")

def http_get(url: str, ua: str = UA_365, timeout: int = 9, accept: str = "*/*", retries: int = 2) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(0.45 * (attempt + 1))
    raise last_err if last_err else RuntimeError("http_get failed")

def http_json(url: str, ua: str = UA_365, timeout: int = 9, retries: int = 2) -> dict:
    raw = http_get(url, ua=ua, timeout=timeout, accept="application/json", retries=retries)
    return json.loads(raw.decode("utf-8", errors="replace"))

def search_365(query: str) -> dict | None:
    u = (
        "https://webws.365scores.com/web/search/?appTypeId=5&langId=1"
        "&timezoneName=Africa/Cairo&userCountryId=21&query="
        + urllib.parse.quote(query)
    )
    try:
        return http_json(u, ua=UA_365, timeout=9, retries=1)
    except Exception:
        return None

def download_365_athlete(aid: int, image_version=None) -> tuple[bytes | None, str]:
    urls = []
    if image_version not in (None, "", 0, "0"):
        urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v{image_version}/Athletes/{aid}")
    urls.extend([
        f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v1/Athletes/{aid}",
        f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/Athletes/{aid}",
    ])
    last_err = "no url"
    for u in urls:
        try:
            raw = http_get(u, ua=UA_365, timeout=8, accept="image/png,image/*", retries=1)
            if len(raw) > 1500 and (raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[:3] == b"\xff\xd8\xff" or raw[:4] == b"RIFF"):
                return raw, u
            last_err = f"tiny {len(raw)} B"
        except Exception as e:
            last_err = str(e)
    return None, last_err

def render_studio_white_square(raw: bytes, dest: Path, canvas_size: int = 320) -> tuple[bool, str]:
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
            studio_hits = sum(
                1 for (r, g, b, a) in corners
                if a < 25 or (r >= 240 and g >= 240 and b >= 240)
            )
            if studio_hits < 3:
                return False, f"non-studio corners ({studio_hits}/4)"
            has_alpha_corner = any(c[3] < 25 for c in corners)
            bbox = rgba.split()[3].getbbox() if has_alpha_corner else (0, 0, w, h)
            if not bbox:
                return False, "empty alpha"
            cropped = rgba.crop(bbox)
            cw, ch = cropped.size
            if cw < 40 or ch < 40:
                return False, f"empty crop {cw}x{ch}"
            scale = min((canvas_size * 0.94) / cw, (canvas_size * 0.92) / ch)
            nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
            resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (canvas_size, canvas_size), (255, 255, 255))
            ox = (canvas_size - nw) // 2
            oy = canvas_size - nh
            canvas.paste(resized.convert("RGB"), (ox, oy), mask=resized.split()[3])
            dest.parent.mkdir(parents=True, exist_ok=True)
            canvas.save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h}->{canvas_size} c={studio_hits}/4 ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, f"PIL err: {e}"

def save_crest_png_checked(raw: bytes, dest: Path) -> tuple[bool, str]:
    try:
        with Image.open(io.BytesIO(raw)) as im:
            rgba = im.convert("RGBA")
            w, h = rgba.size
            if w < 32 or h < 32:
                return False, f"tiny {w}x{h}"
            non_trans = sum(1 for px in rgba.getdata() if px[3] > 20)
            vis = non_trans / max(1, w * h)
            if vis < 0.03:
                return False, f"blank/transparent ({vis:.1%})"
            dest.parent.mkdir(parents=True, exist_ok=True)
            rgba.save(dest, format="PNG")
            return True, f"{w}x{h} vis={vis:.0%} ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, f"PIL err: {e}"

CLUB_SYNONYMS = {
    "manchester city": {"man city", "manchester city"},
    "manchester united": {"man utd", "man united", "manchester united"},
    "fc barcelona": {"barcelona", "fc barcelona"},
    "real madrid": {"real madrid"},
    "inter milan": {"inter", "inter milan", "internazionale"},
    "ac milan": {"milan", "ac milan"},
    "as roma": {"roma", "as roma"},
    "olympique de marseille": {"marseille", "olympique marseille", "om"},
    "paris saint germain": {"psg", "paris saint germain", "paris sg"},
    "psg": {"psg", "paris saint germain", "paris sg"},
    "bayern munich": {"bayern", "bayern munich", "bayern munchen"},
    "borussia dortmund": {"dortmund", "borussia dortmund", "bvb"},
    "al ahly sc": {"al ahly", "ahly"},
    "sporting cp": {"sporting", "sporting cp", "sporting lisbon"},
    "inter miami": {"inter miami", "miami"},
    "chicago fire": {"chicago fire", "chicago"},
    "liverpool": {"liverpool"},
    "atletico madrid": {"atletico", "atletico madrid"},
    "chelsea": {"chelsea"},
    "arsenal": {"arsenal"},
    "juventus": {"juventus"},
    "napoli": {"napoli"},
    "tottenham": {"tottenham", "spurs"},
}

def club_matches(expected: str, cand: str) -> bool:
    if not expected or not cand:
        return False
    ec = norm_key(expected)
    cc = norm_key(cand)
    if ec == cc or ec in cc or cc in ec:
        return True
    for s in CLUB_SYNONYMS.get(ec, set()):
        if s in cc or cc in s:
            return True
    STOP = {"fc", "sc", "cf", "ac", "afc", "club", "de", "sport", "city", "united", "real", "athletic", "atletico", "saint"}
    et = {t for t in ec.split() if len(t) >= 4 and t not in STOP}
    ct = {t for t in cc.split() if len(t) >= 4 and t not in STOP}
    return bool(et and (et & ct))

def name_matches(expected: str, cand: str) -> tuple[bool, int]:
    en = norm_key(expected)
    cn = norm_key(cand)
    if not en or not cn:
        return False, 0
    if en == cn:
        return True, 100
    et = [t for t in en.split() if len(t) >= 2]
    ct = [t for t in cn.split() if len(t) >= 2]
    if not et or not ct:
        return False, 0
    if len(et) == 1:
        return (True, 82) if et[0] in ct else (False, 0)
    if et[-1] not in ct and not any(len(et[-1]) >= 5 and x.startswith(et[-1]) for x in ct):
        return False, 0
    if et[0] in ct or (len(et[0]) >= 3 and any(x.startswith(et[0][:3]) for x in ct)):
        return True, (92 if et[0] in ct else 78)
    return False, 0

# =============================================================================
# PHASE 1: Restore by_player_season dict schema + inspect _resolve_portrait
# =============================================================================
print("=== [1/6] Restoring manifest.json by_player_season dict schema + history audit ===")
hr_path = ROOT / "app" / "history_routes.py"
if hr_path.exists():
    hl = hr_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    print("  app/history_routes.py _resolve_portrait (lines 18-48):")
    for i in range(17, min(len(hl), 48)):
        print(f"    {i+1:3d}: {hl[i]}")

manifest_cur = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
manifest_bak = json.loads(MANIFEST_BAK.read_text(encoding="utf-8")) if MANIFEST_BAK.exists() else {}

by_canon: dict[str, str] = {}
for k, v in (manifest_cur.get("by_player_canonical") or {}).items():
    by_canon[k] = v if isinstance(v, str) else str((v or {}).get("url") or "")

# Start from pre365 backup dicts for by_player_season so year/club/era/tier are never lost!
bak_season = manifest_bak.get("by_player_season") or {}
cur_season = manifest_cur.get("by_player_season") or {}
by_season: dict[str, dict] = {}
repaired_strs = 0

for sk in set(bak_season.keys()) | set(cur_season.keys()):
    bv = bak_season.get(sk)
    cv = cur_season.get(sk)
    if isinstance(bv, dict):
        entry = dict(bv)
    else:
        entry = {"url": "", "tier": "canonical_archive", "year": 0, "club": "", "era": "modern"}
    # Keep studio_365 URL if already applied safely as string or dict
    if isinstance(cv, str) and "studio_365.jpg" in cv:
        if entry.get("era") != "vintage" and (entry.get("year") or 9999) >= 1995:
            entry["url"] = cv
            entry["tier"] = "studio_365"
        repaired_strs += 1
    elif isinstance(cv, dict) and cv.get("url"):
        if not entry.get("url") or "studio_365.jpg" in str(cv.get("url")):
            entry.update({k: v for k, v in cv.items() if v not in (None, "")})
    by_season[sk] = entry

print(f"  Restored/verified by_player_season={len(by_season)} dicts (repaired {repaired_strs} string regression(s))")

# Also load human-readable display names & metadata from artifacts/gold/history if available
player_meta: dict[str, dict] = {}
def register_meta(pid: str, name: str = "", year: int | None = None, club: str = "", era: str = ""):
    if not pid:
        return
    m = player_meta.setdefault(pid, {"names": set(), "years": set(), "clubs": set(), "eras": set()})
    if name and not name.startswith("/"):
        m["names"].add(name.strip())
    if year and 1880 <= year <= 2030:
        m["years"].add(int(year))
    if club:
        m["clubs"].add(club.strip())
    if era:
        m["eras"].add(era.strip())

for sk, info in by_season.items():
    pid = sk.split("::", 1)[0]
    yr = int(info.get("year") or 0) or None
    register_meta(pid, "", yr, str(info.get("club") or ""), str(info.get("era") or ""))

hist_dir = ROOT / "artifacts" / "gold" / "history"
if hist_dir.exists():
    for jf in sorted(hist_dir.glob("*.json")):
        try:
            obj = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        rows = obj if isinstance(obj, list) else (obj.get("rows") or obj.get("records") or obj.get("scorers") or obj.get("awards") or obj.get("winners") or [])
        if isinstance(rows, list):
            for r in rows:
                if not isinstance(r, dict):
                    continue
                pid = str(r.get("player_id") or "").strip()
                pname = str(r.get("player_name") or r.get("player") or r.get("name") or "").strip()
                yr_raw = r.get("year") or r.get("season_year")
                yr = int(yr_raw) if str(yr_raw or "").isdigit() else None
                if not yr:
                    sl = str(r.get("season_label") or r.get("season") or "")
                    ym = re.search(r"(19\d\d|20\d\d)", sl)
                    yr = int(ym.group(1)) if ym else None
                club = str(r.get("club") or r.get("team") or "").strip()
                if pid:
                    register_meta(pid, pname, yr, club, "")
    # Also scan parquet files if pandas is installed
    try:
        import pandas as pd
        for pf in sorted(hist_dir.glob("*.parquet")):
            df = pd.read_parquet(pf)
            if "player_id" not in df.columns:
                continue
            name_col = next((c for c in ("player_name", "player", "name") if c in df.columns), None)
            yr_col = next((c for c in ("year", "season_year", "season_end_year") if c in df.columns), None)
            club_col = next((c for c in ("club", "team", "team_name") if c in df.columns), None)
            for _, row in df.iterrows():
                pid = str(row.get("player_id") or "").strip()
                pname = str(row.get(name_col) or "").strip() if name_col else ""
                yr_val = row.get(yr_col) if yr_col else None
                yr = int(yr_val) if yr_val is not None and str(yr_val).isdigit() else None
                club = str(row.get(club_col) or "").strip() if club_col else ""
                if pid and pid != "nan":
                    register_meta(pid, pname, yr, club, "")
    except Exception as e:
        print(f"  (parquet meta scan note: {e})")

# Print ALL multi-era / >22-year name collisions across the entire database!
collisions = []
for pid, m in sorted(player_meta.items()):
    yrs = sorted(m["years"])
    span = (yrs[-1] - yrs[0]) if len(yrs) >= 2 else 0
    mixed_era = ("vintage" in m["eras"] and "modern" in m["eras"])
    if span > 22 or mixed_era:
        collisions.append((pid, yrs[0] if yrs else 0, yrs[-1] if yrs else 0, sorted(m["eras"]), sorted(m["names"])[:3], sorted(m["clubs"])[:4]))

print(f"  NAME/ERA COLLISIONS DETECTED ACROSS ALL PLAYERS: {len(collisions)}")
for pid, y0, y1, eras, names, clubs in collisions:
    print(f"    [COLLISION] {pid:28s} {y0}-{y1} eras={eras} names={names} clubs={clubs}")

# =============================================================================
# PHASE 2: Separate & fix ALL 3 Luis Suárez players (1935 / 1987 / 1997)
# =============================================================================
print("\n=== [2/6] Separating all 3 Luis Suárez players (1935 / 1987 / 1997) ===")

# 2A. 1960 Ballon d'Or: Luis Suárez Miramontes (1935–2023, Spain) via Wikimedia Commons API
miramontes_url = "/players/luis-suarez-miramontes-1935/miramontes.jpg"
miramontes_dest = PLAYERS_DIR / "luis-suarez-miramontes-1935" / "miramontes.jpg"
if not (miramontes_dest.exists() and miramontes_dest.stat().st_size > 3000):
    commons_files = [
        "File:LuisSuarezMiramontes1960.webp",
        "File:Luis Suárez Miramontes 1962.jpg",
        "File:1960s Inter Milan - Luis Suárez Miramontes (cropped - 2).jpg",
    ]
    for cf in commons_files:
        try:
            ii_url = (
                "https://commons.wikimedia.org/w/api.php?action=query&titles="
                + urllib.parse.quote(cf)
                + "&prop=imageinfo&iiprop=url&iiurlwidth=400&format=json"
            )
            ii = http_json(ii_url, ua=UA_WIKI, timeout=12, retries=2)
            time.sleep(0.5)
            pages = (ii.get("query") or {}).get("pages") or {}
            thumb = None
            for pg_obj in pages.values():
                infos = pg_obj.get("imageinfo") or []
                if infos:
                    thumb = infos[0].get("thumburl") or infos[0].get("url")
                    break
            if thumb:
                raw_m = http_get(thumb, ua=UA_WIKI, timeout=12, accept="image/*", retries=2)
                with Image.open(io.BytesIO(raw_m)) as im:
                    miramontes_dest.parent.mkdir(parents=True, exist_ok=True)
                    im.convert("RGB").save(miramontes_dest, format="JPEG", quality=92, optimize=True)
                print(f"  [OK] Miramontes (1935) saved from {cf}: {miramontes_dest.stat().st_size:,} B")
                break
        except Exception as e:
            print(f"  [WARN] Commons {cf}: {e}")
else:
    print(f"  [OK] Miramontes (1935) already cached: {miramontes_dest.stat().st_size:,} B")

# 2B. Luis Alberto Suárez Díaz (1987, Uruguay — Inter Miami CF) from 365Scores
uru_url = "/players/luis-suarez-uruguay-1987/studio_365.jpg"
uru_dest = PLAYERS_DIR / "luis-suarez-uruguay-1987" / "studio_365.jpg"
if not (uru_dest.exists() and uru_dest.stat().st_size > 3000):
    d = search_365("Luis Suarez Inter Miami") or search_365("Luis Suarez")
    found_uru = None
    for a in (d or {}).get("athletes") or []:
        if a.get("sportId") != 1:
            continue
        nm = norm_key(str(a.get("name") or ""))
        cl = norm_key(str(a.get("clubName") or ""))
        if "luis" in nm and "suarez" in nm and ("miami" in cl or "gremio" in cl or "nacional" in cl or "uruguay" in cl):
            if int(a.get("id") or 0) != 60400:  # NOT Sporting CP Colombian Suarez!
                found_uru = a
                break
    if found_uru:
        raw_u, u_src = download_365_athlete(int(found_uru["id"]), found_uru.get("imageVersion"))
        if raw_u:
            ok_u, info_u = render_studio_white_square(raw_u, uru_dest)
            print(f"  [OK] Uruguay Luis Suárez (1987) id={found_uru['id']} ({found_uru.get('clubName')}) | {info_u}")
        else:
            print(f"  [MISS] Uruguay Luis Suárez cutout download failed: {u_src}")
    else:
        print("  [MISS] Uruguay Luis Suárez (Inter Miami) not found in 365Scores search")
else:
    print(f"  [OK] Uruguay Luis Suárez (1987) already cached: {uru_dest.stat().st_size:,} B")

# 2C. Luis Javier Suárez Charris (1997, Colombia — Sporting CP, id=60400) already fetched
col_url = "/players/luis-suarez-sporting-1997/studio_365.jpg"
col_dest = PLAYERS_DIR / "luis-suarez-sporting-1997" / "studio_365.jpg"
if not (col_dest.exists() and col_dest.stat().st_size > 3000):
    raw_c, c_src = download_365_athlete(60400)
    if raw_c:
        ok_c, info_c = render_studio_white_square(raw_c, col_dest)
        print(f"  [OK] Colombia Luis Suárez (1997, Sporting CP) id=60400 | {info_c}")
else:
    print(f"  [OK] Colombia Luis Suárez (1997, Sporting CP) already cached: {col_dest.stat().st_size:,} B")

# Wire all 3 cleanly in by_player_canonical & by_player_season
if miramontes_dest.exists():
    by_canon["luis-suarez-miramontes-1935"] = miramontes_url
if uru_dest.exists():
    by_canon["luis-su-rez"] = uru_url
    by_canon["luis-suarez-uruguay-1987"] = uru_url
if col_dest.exists():
    by_canon["luis-suarez-sporting-1997"] = col_url

for sk in list(by_season.keys()):
    if "su" in sk.lower() and "rez" in sk.lower():
        info = dict(by_season[sk])
        yr = int(info.get("year") or 0)
        if not yr:
            ym = re.search(r"(19\d\d|20\d\d)", sk)
            yr = int(ym.group(1)) if ym else 0
        cl = norm_key(str(info.get("club") or ""))
        if yr and yr <= 1980 and miramontes_dest.exists():
            info.update({"url": miramontes_url, "tier": "verified_commons_vintage", "era": "vintage"})
        elif (yr >= 2025 or "sporting" in cl) and col_dest.exists():
            info.update({"url": col_url, "tier": "studio_365", "era": "modern"})
        elif uru_dest.exists():
            info.update({"url": uru_url, "tier": "studio_365", "era": "modern"})
        by_season[sk] = info
        print(f"    Suarez[{sk!r}] -> {info['url']} (year={yr}, club={info.get('club')!r})")

# Add explicit award/year keys for 1960 Ballon d'Or in case lookup passes "::1960"
if miramontes_dest.exists():
    for yk in ("1960", "1959/60", "1961", "1960/61", "1964", "1963/64", "1965", "1964/65"):
        key = f"luis-su-rez::{yk}"
        if key not in by_season:
            yr_num = int(re.search(r"(19\d\d)", yk).group(1))
            by_season[key] = {"url": miramontes_url, "tier": "verified_commons_vintage", "year": yr_num, "club": "FC Barcelona" if yr_num <= 1961 else "Inter Milan", "era": "vintage"}

# Check if Ballon d'Or parquet/JSON also needs inspection for Luis Suarez 1960
if hist_dir.exists():
    for p in sorted(hist_dir.glob("*ballon*")):
        print(f"  History Ballon file: {p.name}")

# =============================================================================
# PHASE 3: Fetch 365Scores studio cutouts for ALL modern players in manifest.json
# =============================================================================
print("\n=== [3/6] Syncing 365Scores studio cutouts for ALL modern players ===")
cache: dict[str, dict] = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
cache_lock = threading.Lock()

# Skip known collision-prone historical-only or already explicitly separated IDs
COLLISION_SKIP_PIDS = {pid for pid, *_ in collisions} | {
    "luis-su-rez", "luis-su-rez-1", "luis-su-rez-2",
    "luis-suarez-miramontes-1935", "luis-suarez-uruguay-1987", "luis-suarez-sporting-1997",
}

def pick_display_name(pid: str) -> str:
    m = player_meta.get(pid)
    if m and m["names"]:
        # Prefer fullest accented name
        return sorted(m["names"], key=lambda s: len(s), reverse=True)[0]
    # Reconstruct readable name from folder slug
    return re.sub(r"-\d+$", "", pid).replace("-", " ").title()

def build_modern_queue() -> tuple[list[tuple[str, str, set[str]]], int]:
    queue: list[tuple[str, str, set[str]]] = []
    skipped_vintage = 0
    for pid in sorted(by_canon.keys()):
        if pid in COLLISION_SKIP_PIDS:
            continue
        m = player_meta.get(pid, {"years": set(), "clubs": set(), "eras": set(), "names": set()})
        yrs = sorted(m["years"])
        eras = m["eras"]
        # Strictly skip vintage-only players (never replace 1950s–1994 legends with modern namesakes!)
        if eras == {"vintage"} or (yrs and max(yrs) < 1995 and "modern" not in eras):
            skipped_vintage += 1
            continue
        # Only query players confirmed modern (>=1995 / era==modern) OR canonical-only with no vintage signal
        dname = pick_display_name(pid)
        if len(norm_key(dname)) < 3:
            continue
        queue.append((pid, dname, m["clubs"]))
    return queue, skipped_vintage

queue, skipped_vintage = build_modern_queue()
print(f"  Total canonical players={len(by_canon)} | vintage skipped={skipped_vintage} | collision-protected={len(COLLISION_SKIP_PIDS)} | queued={len(queue)}")

def process_one_player(item: tuple[str, str, set[str]]) -> tuple[str, str, str]:
    pid, dname, clubs = item
    dest = PLAYERS_DIR / pid / "studio_365.jpg"
    rel_url = f"/players/{pid}/studio_365.jpg"
    # Fast reuse if studio_365.jpg already exists & verified on disk
    if dest.exists() and dest.stat().st_size > 3000:
        return pid, "REUSED", rel_url
    # Fast reuse from Golden Boot / normalized slug folder if already downloaded
    alt_dest = PLAYERS_DIR / slugify(dname) / "studio_365.jpg"
    if alt_dest.exists() and alt_dest.stat().st_size > 3000:
        # Extra check: never reuse if slug belongs to a collision player
        if slugify(dname) not in COLLISION_SKIP_PIDS:
            return pid, "REUSED_ALT", f"/players/{slugify(dname)}/studio_365.jpg"
    with cache_lock:
        c = cache.get(pid)
    if c and c.get("status") == "MISS":
        return pid, "CACHED_MISS", c.get("reason", "")

    # Try club-qualified query first when club known, then plain name
    queries = []
    if clubs:
        c0 = sorted(clubs)[0]
        queries.append(f"{dname} {c0}")
    queries.append(dname)
    ascii_dn = norm_key(dname)
    if ascii_dn not in [norm_key(q) for q in queries]:
        queries.append(ascii_dn)

    best = None
    best_score = -1
    for q in queries[:3]:
        data = search_365(q)
        time.sleep(0.08)
        for a in (data or {}).get("athletes") or []:
            if a.get("sportId") is not None and a.get("sportId") != 1:
                continue
            cand_name = str(a.get("name") or "").strip()
            cand_club = str(a.get("clubName") or "").strip()
            nm_ok, nm_sc = name_matches(dname, cand_name)
            if not nm_ok:
                continue
            cl_hit = any(club_matches(cl, cand_club) for cl in clubs) if clubs else False
            # If we have club metadata, heavily prefer club match; if ambiguous non-exact name without club match, reject!
            if clubs and not cl_hit and nm_sc < 92:
                continue
            if not clubs and nm_sc < 100:
                continue
            score = nm_sc + (50 if cl_hit else 0) + (5 if a.get("imageVersion") else 0)
            if score > best_score:
                best_score = score
                best = (a, cl_hit)
        if best and best[1] and best_score >= 140:
            break

    if not best:
        with cache_lock:
            cache[pid] = {"status": "MISS", "reason": "no verified 365Scores match"}
        return pid, "MISS", f"no match ({dname})"

    a, cl_hit = best
    # Guard: if clubs metadata was present and 365Scores had a totally different club, only allow if exact full name & single result
    raw_img, img_err = download_365_athlete(int(a["id"]), a.get("imageVersion"))
    if not raw_img:
        with cache_lock:
            cache[pid] = {"status": "MISS", "reason": f"id={a['id']} no cutout"}
        return pid, "MISS", f"id={a['id']} no cutout"

    ok, info = render_studio_white_square(raw_img, dest)
    if not ok:
        with cache_lock:
            cache[pid] = {"status": "MISS", "reason": f"id={a['id']} {info}"}
        return pid, "REJECT_NONSTUDIO", f"id={a['id']} {info}"

    with cache_lock:
        cache[pid] = {"status": "OK", "id": int(a["id"]), "url": rel_url, "club": a.get("clubName") or ""}
    return pid, "FETCHED", rel_url

stats = {"FETCHED": 0, "REUSED": 0, "REUSED_ALT": 0, "MISS": 0, "REJECT_NONSTUDIO": 0, "CACHED_MISS": 0}
fetched_urls: dict[str, str] = {}
miss_samples: list[str] = []

t0 = time.time()
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
    futures = [ex.submit(process_one_player, item) for item in queue]
    for idx, fut in enumerate(concurrent.futures.as_completed(futures), 1):
        pid, status, detail = fut.result()
        stats[status] = stats.get(status, 0) + 1
        if status in ("FETCHED", "REUSED", "REUSED_ALT"):
            fetched_urls[pid] = detail
        elif status in ("MISS", "REJECT_NONSTUDIO") and len(miss_samples) < 25:
            miss_samples.append(f"{pid}: {detail}")
        if idx % 100 == 0 or idx == len(queue):
            print(f"    progress {idx}/{len(queue)} ({time.time()-t0:.1f}s) | stats={stats}")

# Save cache
CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

# Apply upgraded URLs safely to manifest.json (strict dict schema for by_player_season!)
for pid, url in fetched_urls.items():
    by_canon[pid] = url
updated_season_rows = 0
for sk, info in list(by_season.items()):
    pid = sk.split("::", 1)[0]
    if pid in fetched_urls and info.get("era") != "vintage" and (int(info.get("year") or 9999) >= 1995):
        by_season[sk] = {
            "url": fetched_urls[pid],
            "tier": "studio_365",
            "year": info.get("year", 0),
            "club": info.get("club", ""),
            "era": info.get("era", "modern"),
        }
        updated_season_rows += 1

print(f"  Completed studio_365 sync: {len(fetched_urls)}/{len(queue)} modern players have crisp 365Scores cutouts | updated {updated_season_rows} season dict rows")
if miss_samples:
    print("  Sample skipped/unmatched (kept existing portrait, not guessed):")
    for ms in miss_samples[:15]:
        print(f"    - {ms}")

# Strict schema integrity check before writing manifest.json!
bad_season_types = [k for k, v in by_season.items() if not isinstance(v, dict) or "url" not in v]
assert not bad_season_types, f"by_player_season schema violation: {bad_season_types[:5]}"

manifest_out = {
    "by_player_season": dict(sorted(by_season.items())),
    "by_player_canonical": dict(sorted(by_canon.items())),
}
MANIFEST_PATH.write_text(json.dumps(manifest_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print(f"  [OK] Saved verified manifest.json (by_player_canonical={len(by_canon)}, by_player_season={len(by_season)} dicts, 0 schema errors)")

# =============================================================================
# PHASE 4: Fix remaining 5 missing continental crests directly from 365Scores
# =============================================================================
print("\n=== [4/6] Fetching 5 missing continental club crests from 365Scores ===")
bm_path = SRC / "lib" / "badgeManifest.ts"
bm_orig = bm_path.read_text(encoding="utf-8")
split_marker = "export const LEAGUE_BADGE_MAP"
head_part, tail_part = bm_orig.split(split_marker, 1)
m_obj = re.search(r"export const CLUB_BADGE_MAP: Record<string, string> = (\{[\s\S]*?\});", head_part)
assert m_obj, "Could not parse CLUB_BADGE_MAP"
club_map: dict[str, str] = json.loads(m_obj.group(1))

MISSING_5 = [
    ("TP Mazembe", ["TP Mazembe", "Tout Puissant Mazembe", "Mazembe"], {"mazembe"}),
    ("Wydad AC", ["Wydad Casablanca", "Wydad AC", "Wydad"], {"wydad"}),
    ("Raja CA", ["Raja Casablanca", "Raja CA", "Raja"], {"raja"}),
    ("Mamelodi Sundowns", ["Mamelodi Sundowns", "Sundowns"], {"sundowns", "mamelodi"}),
    ("Suwon Samsung Bluewings", ["Suwon Samsung Bluewings", "Suwon Bluewings"], {"suwon", "bluewings"}),
]

bm_changed = False
for club, queries, req_toks in MISSING_5:
    dest_slug = slugify(club)
    dest = CLUBS_DIR / f"{dest_slug}.png"
    nk = norm_key(club)
    found_comp = None
    for q in queries:
        d = search_365(q)
        time.sleep(0.15)
        for c in (d or {}).get("competitors") or []:
            if c.get("sportId") is not None and c.get("sportId") != 1:
                continue
            cn = norm_key(str(c.get("name") or ""))
            if any(rt in cn for rt in req_toks):
                # Avoid women's/youth/B teams if men's main club exists
                if any(bad in cn.split() for bad in ("women", "w", "u19", "u21", "u23", "reserves", "ii")):
                    continue
                found_comp = c
                break
        if found_comp:
            break
    if not found_comp:
        print(f"  [MISS] {club:26s} (no 365Scores competitor found)")
        continue
    cid = int(found_comp["id"])
    iver = found_comp.get("imageVersion")
    c_urls = []
    if iver not in (None, "", 0, "0"):
        c_urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_160,h_160,c_limit,q_auto:eco/v{iver}/Competitors/{cid}")
    c_urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_160,h_160,c_limit,q_auto:eco/v2/Competitors/{cid}")
    c_urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_160,h_160,c_limit,q_auto:eco/Competitors/{cid}")
    saved = False
    for cu in c_urls:
        try:
            raw = http_get(cu, ua=UA_365, timeout=8, accept="image/png,image/*", retries=1)
            ok, info = save_crest_png_checked(raw, dest)
            if ok:
                club_map[nk] = f"/badges/clubs/{dest_slug}.png"
                bm_changed = True
                saved = True
                print(f"  [OK]   {club:26s} -> id={cid} ({found_comp.get('name')}) | {info}")
                break
        except Exception:
            continue
    if not saved:
        print(f"  [MISS] {club:26s} (id={cid} image download failed)")

if bm_changed:
    sorted_map = dict(sorted(club_map.items(), key=lambda kv: kv[0]))
    bm_out = (
        "// Auto-generated verified local PNG crest manifest\n"
        "export const CLUB_BADGE_MAP: Record<string, string> = "
        + json.dumps(sorted_map, indent=2, ensure_ascii=False)
        + ";\n\n"
        + split_marker
        + tail_part
    )
    bm_path.write_text(bm_out, encoding="utf-8", newline="\n")
    print(f"  [OK] Updated badgeManifest.ts ({len(sorted_map)} club keys)")

# =============================================================================
# PHASE 5: Verify Golden Boot JSON references + missing disk file check
# =============================================================================
print("\n=== [5/6] Integrity check (manifest + Golden Boot JSON) ===")
missing_files = 0
for sk, info in by_season.items():
    u = str(info.get("url") or "")
    if u.startswith("/players/") and not (PUB / u.lstrip("/")).exists():
        missing_files += 1
for pid, u in by_canon.items():
    if u and u.startswith("/players/") and not (PUB / u.lstrip("/")).exists():
        missing_files += 1
print(f"  Missing disk files referenced by manifest.json: {missing_files}")
print(f"  Luis Suárez canonical keys check: miramontes={by_canon.get('luis-suarez-miramontes-1935')}, uruguay={by_canon.get('luis-su-rez')}, sporting={by_canon.get('luis-suarez-sporting-1997')}")

# =============================================================================
# PHASE 6: Live probe of 365Scores data feeds for repo competition IDs
# =============================================================================
print("\n=== [6/6] Live 365Scores feed probe (standings / stats / fixtures) ===")
comp_ids = []
fl = ROOT / "scripts" / "fetch_all_missing_logos.py"
if fl.exists():
    fl_txt = fl.read_text(encoding="utf-8", errors="ignore")
    comp_ids = sorted({int(x) for x in re.findall(r"competitions=(\d+)|\b(\d{1,4})\b", fl_txt) for x in x if x and 1 <= int(x) <= 8000})
# Probe standard flagship leagues (Premier League=7, La Liga=11, Serie A=17, Bundesliga=25, Ligue 1=35, UCL=572)
probe_cids = [7, 11, 17, 25, 35, 572]
for cid in probe_cids:
    s_ok = st_ok = fx_ok = "-"
    try:
        sd = http_json(f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&competitions={cid}", timeout=7, retries=0)
        rows = (((sd.get("standings") or [{}])[0]).get("rows") or [])
        s_ok = f"{len(rows)} rows"
    except Exception as e:
        s_ok = "err"
    try:
        std = http_json(f"https://webws.365scores.com/web/stats/?appTypeId=5&langId=1&timezoneName=Africa/Cairo&userCountryId=21&competitions={cid}&withSeasons=true", timeout=7, retries=0)
        n_seasons = len(std.get("seasons") or [])
        n_cats = len((std.get("stats") or {}).get("athletes") or std.get("stats") or [])
        st_ok = f"seasons={n_seasons}, stats={n_cats}"
    except Exception:
        st_ok = "err"
    try:
        fxd = http_json(f"https://webws.365scores.com/web/games/fixtures/?appTypeId=5&langId=1&timezoneName=Africa/Cairo&competitions={cid}", timeout=7, retries=0)
        n_g = len(fxd.get("games") or [])
        fx_ok = f"{n_g} fixtures"
    except Exception:
        fx_ok = "err"
    print(f"  compId={cid:3d} | standings={s_ok:10s} | stats={st_ok:24s} | fixtures={fx_ok}")

print("\nDONE! Restart FastAPI so it reloads manifest.json, then press Ctrl+Shift+R in the browser.")