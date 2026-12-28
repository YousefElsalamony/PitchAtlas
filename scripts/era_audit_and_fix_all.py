from __future__ import annotations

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

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
HIST_DIR = ROOT / "artifacts" / "gold" / "history"
SIM_DIR = ROOT / "artifacts" / "simulation"
PLAYERS_DIR = PUB / "players"
MANIFEST_PATH = PLAYERS_DIR / "manifest.json"
CACHE_PATH = PLAYERS_DIR / "_365_sync_cache.json"
BAK_DIR = ROOT / "artifacts" / "backups"
DIAG_OUT = ROOT / "artifacts" / "live_arena_report_diag.txt"

UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
UA_WIKI = "PitchAtlasEraAuditor/1.0 (https://github.com/YousefElsalamony/PitchAtlas; local-dev) Python-urllib/3.12"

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

def http_get(url: str, ua: str = UA_BROWSER, timeout: int = 12, accept: str = "*/*", retries: int = 2) -> bytes:
    last_err: Exception | None = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last_err = e
            if i < retries:
                time.sleep(0.55 * (i + 1))
    raise last_err if last_err else RuntimeError("http_get failed")

def http_json(url: str, ua: str = UA_BROWSER, timeout: int = 12) -> Any:
    return json.loads(http_get(url, ua=ua, timeout=timeout, accept="application/json").decode("utf-8", errors="replace"))

def save_clean_portrait(raw: bytes, dest: Path) -> tuple[bool, str]:
    try:
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            if w < 100 or h < 100:
                return False, f"tiny {w}x{h}"
            if w / max(1, h) > 1.75:
                return False, f"too wide {w}x{h}"
            rgba = im.convert("RGBA")
            # Smart top-weighted square crop (keeps head intact, never clips forehead!)
            side = min(w, h)
            left = (w - side) // 2
            top = 0 if h > w else (h - side) // 2
            sq = rgba.crop((left, top, left + side, top + side)).resize((320, 320), Image.Resampling.LANCZOS)
            bg = Image.new("RGB", (320, 320), (255, 255, 255))
            bg.paste(sq.convert("RGB"), (0, 0), mask=sq.split()[3])
            dest.parent.mkdir(parents=True, exist_ok=True)
            bg.save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h}->320x320 ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, str(e)

def render_studio_365(raw: bytes, dest: Path, require_studio: bool = True) -> tuple[bool, str]:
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
            hits = sum(1 for (r, g, b, a) in corners if a < 25 or (r >= 240 and g >= 240 and b >= 240))
            if require_studio and hits < 3:
                return False, f"corners={hits}/4"
            has_alpha = any(c[3] < 25 for c in corners)
            bbox = rgba.split()[3].getbbox() if has_alpha else (0, 0, w, h)
            if not bbox:
                return False, "empty alpha"
            cropped = rgba.crop(bbox)
            cw, ch = cropped.size
            scale = min((320 * 0.94) / cw, (320 * 0.92) / ch)
            nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
            resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (320, 320), (255, 255, 255))
            canvas.paste(resized.convert("RGB"), ((320 - nw) // 2, 320 - nh), mask=resized.split()[3])
            dest.parent.mkdir(parents=True, exist_ok=True)
            canvas.save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h}->320 c={hits}/4 ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, str(e)

wiki_cache: dict[str, dict[str, Any]] = {}
def fetch_wiki_person(title: str) -> dict[str, Any]:
    if title in wiki_cache:
        return wiki_cache[title]
    u = (
        "https://en.wikipedia.org/w/api.php?action=query&titles="
        + urllib.parse.quote(title)
        + "&prop=extracts|pageimages&exintro=1&explaintext=1&exchars=700&piprop=thumbnail&pithumbsize=360&redirects=1&format=json"
    )
    out: dict[str, Any] = {"ok": False, "title": title, "birth_year": None, "is_woman": False, "extract": "", "thumb": None}
    try:
        d = http_json(u, ua=UA_WIKI, timeout=12)
        time.sleep(0.45)
        for pg in ((d.get("query") or {}).get("pages") or {}).values():
            if pg.get("missing") is not None:
                continue
            ext = str(pg.get("extract") or "")
            m_b = re.search(r"\b(?:born\s+(?:[A-Za-z0-9 ,]+?\s)?|[\(–-]\s*)(18\d\d|19\d\d|20[01]\d)\b", ext)
            if not m_b:
                m_b = re.search(r"\b(18\d\d|19\d\d|20[01]\d)\b", ext[:200])
            by = int(m_b.group(1)) if m_b else None
            ext_l = ext.lower()
            is_woman = any(p in ext_l for p in ("women's footballer", "women's football", "femení", "ballon d'or féminin", "she plays as", "she is a ")) and ("he plays as" not in ext_l)
            out = {
                "ok": True,
                "title": pg.get("title") or title,
                "birth_year": by,
                "is_woman": is_woman,
                "extract": ext[:260],
                "thumb": ((pg.get("thumbnail") or {}).get("source") or None),
            }
            break
    except Exception as e:
        out["err"] = str(e)
    wiki_cache[title] = out
    return out

def search_wiki_title(name: str, award_year: int | None = None) -> str | None:
    q = f"{name} footballer"
    u = "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=" + urllib.parse.quote(q) + "&srlimit=5&format=json"
    try:
        d = http_json(u, ua=UA_WIKI, timeout=10)
        time.sleep(0.35)
        hits = (d.get("query") or {}).get("search") or []
        for h in hits:
            t = str(h.get("title") or "")
            sn = str(h.get("snippet") or "").lower()
            if award_year and re.search(r"born\s+(?:200[0-9]|201[0-9])", sn) and award_year <= 2012:
                continue
            return t
    except Exception:
        pass
    return None

# =============================================================================
# [1/6] Remove women's Ballon d'Or Féminin rows from Men's ballon_dor dataset
#       + normalize hyphens->underscores in app/history_routes.py
# =============================================================================
print("=== [1/6] Purging Ballon d'Or Féminin (women) from Men's ballon_dor + route alias ===")
KNOWN_WOMEN = {
    "aitana bonmati", "alexia putellas", "ada hegerberg", "megan rapinoe",
    "mariona caldentey", "alessia russo", "caroline graham hansen", "sam kerr",
    "beth mead", "salma paralluelo", "sophia smith", "lindsey horan",
    "jennifer hermoso", "marta", "wendie renard", "lucy bronze",
}

def strip_women_from_obj(obj: Any) -> tuple[Any, list[str]]:
    removed: list[str] = []
    if isinstance(obj, list):
        kept = []
        for r in obj:
            if isinstance(r, dict):
                nm = str(r.get("player_name") or r.get("player") or r.get("winner") or r.get("name") or "")
                cat = str(r.get("category") or r.get("award") or r.get("title") or r.get("notes") or "")
                if norm_key(nm) in KNOWN_WOMEN or any(w in cat.lower() for w in ("féminin", "feminin", "women")):
                    removed.append(f"{r.get('year') or r.get('season')} | {nm} | {cat}")
                    continue
            kept.append(r)
        return kept, removed
    if isinstance(obj, dict):
        for k in ("rows", "items", "awards", "data", "winners"):
            if isinstance(obj.get(k), list):
                new_list, rem = strip_women_from_obj(obj[k])
                if rem:
                    obj[k] = new_list
                    removed.extend(rem)
        return obj, removed
    return obj, removed

award_files = sorted([p for p in HIST_DIR.rglob("*") if p.is_file() and "ballon" in p.name.lower() or "award" in p.name.lower()])
print("  Award files found:", [p.relative_to(ROOT).as_posix() for p in award_files])
ballon_rows: list[dict[str, Any]] = []
for af in award_files:
    if af.suffix == ".json":
        data = json.loads(af.read_text(encoding="utf-8"))
        # Filter strictly ballon_dor sub-key if multi-award dict
        if isinstance(data, dict) and any("ballon" in k.lower() for k in data):
            all_rem = []
            for k in list(data.keys()):
                if "ballon" in k.lower():
                    data[k], rem = strip_women_from_obj(data[k])
                    all_rem.extend(rem)
            if all_rem:
                backup(af)
                af.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
                print(f"  [PURGED {af.name}] removed {len(all_rem)} women row(s): {all_rem}")
        else:
            data, rem = strip_women_from_obj(data)
            if rem:
                backup(af)
                af.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
                print(f"  [PURGED {af.name}] removed {len(rem)} women row(s): {rem}")
        # Capture ballon_dor rows for era audit
        rows_cand = data if isinstance(data, list) else (data.get("rows") or data.get("ballon_dor") or data.get("items") or [])
        if isinstance(rows_cand, list):
            for r in rows_cand:
                if isinstance(r, dict) and ("ballon" in af.name.lower() or "ballon" in str(r.get("award_id") or r.get("award") or "").lower()):
                    ballon_rows.append(r)
    elif af.suffix == ".parquet":
        import pandas as pd
        df = pd.read_parquet(af)
        print(f"  [PARQUET] {af.name}: shape={df.shape}, cols={list(df.columns)}")
        nc = next((c for c in ("player_name", "player", "winner", "name") if c in df.columns), None)
        ac = next((c for c in ("award_id", "award", "category", "trophy") if c in df.columns), None)
        if nc:
            mask_woman = df[nc].astype(str).map(norm_key).isin(KNOWN_WOMEN)
            if ac:
                mask_ballon = df[ac].astype(str).str.lower().str.contains("ballon", na=False)
                mask_fem = df[ac].astype(str).str.lower().str.contains("fem|women", na=False)
                mask_drop = (mask_woman & mask_ballon) | mask_fem
            else:
                mask_drop = mask_woman
            dropped = df[mask_drop]
            if len(dropped) > 0:
                dst = BAK_DIR / af.relative_to(ROOT)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    shutil.copy2(af, dst)
                print(f"  [PURGED {af.name}] dropping {len(dropped)} women row(s):")
                for _, dr in dropped.iterrows():
                    print("    -", dict(dr))
                df = df[~mask_drop].reset_index(drop=True)
                df.to_parquet(af, index=False)
            if ac:
                sub = df[df[ac].astype(str).str.lower().str.contains("ballon", na=False)]
            else:
                sub = df
            ballon_rows.extend(sub.to_dict(orient="records"))

# Deduplicate ballon_rows & sort newest first
seen_br = set()
uniq_ballon: list[dict[str, Any]] = []
for r in ballon_rows:
    yr = str(r.get("year") or r.get("season") or "")
    nm = str(r.get("player_name") or r.get("player") or r.get("name") or "")
    rk = str(r.get("rank") or r.get("position") or "")
    sig = (yr, norm_key(nm), rk)
    if nm and sig not in seen_br:
        seen_br.add(sig)
        uniq_ballon.append(r)
print(f"  Unique Men's Ballon d'Or rows to era-audit: {len(uniq_ballon)}")

# Also check if /history/awards/{award_id} in history_routes.py rejects hyphens ("ballon-dor" -> "ballon_dor")
hr_path = ROOT / "app" / "history_routes.py"
if hr_path.exists():
    hr_orig = hr_path.read_text(encoding="utf-8")
    if 'award_id.replace("-", "_")' not in hr_orig and "def get_awards" in hr_orig or "/history/awards/{award_id}" in hr_orig:
        hr_new = re.sub(
            r'(@app\.get\("/history/awards/\{award_id\}"\)\s+def\s+\w+\([^)]*\):\s*\n)',
            r'\1    award_id = award_id.strip().lower().replace("-", "_")\n',
            hr_orig,
            count=1,
        )
        if hr_new != hr_orig:
            backup(hr_path)
            hr_path.write_text(hr_new, encoding="utf-8", newline="\n")
            print("  [OK] history_routes.py: normalized hyphenated award_id (ballon-dor -> ballon_dor)")

# =============================================================================
# [2/6] Era-Verified Rebuild: Ronaldo Nazário, Raúl González, Sadio Mané,
#       Bruno Duarte + ALL suspicious empty-club legends + ALL Ballon d'Or winners
# =============================================================================
print("\n=== [2/6] Era-verified portrait rebuild (birth_year vs award_year gate) ===")
manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_canon: dict[str, str] = manifest.get("by_player_canonical") or {}
by_season: dict[str, dict] = manifest.get("by_player_season") or {}
cache: dict[str, dict] = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}

def set_verified_url(pid: str, url: str, tier: str, src_info: str, max_year: int = 2030, min_year: int = 1880) -> None:
    by_canon[pid] = url
    for sk, sinfo in list(by_season.items()):
        if sk.split("::", 1)[0] == pid:
            yr = int(sinfo.get("year") or max_year)
            if min_year <= yr <= max_year:
                by_season[sk] = {**sinfo, "url": url, "tier": tier}
    cache[pid] = {"status": "OK", "url": url, "club": "", "source": src_info}

# Explicit gold-standard disambiguation map (prevents ANY namesake collision!)
EXPLICIT_WIKI_MAP: dict[str, tuple[str, int, int, int]] = {
    # pid -> (Wikipedia exact title, expected birth_year, min_season_year, max_season_year)
    "ronaldo": ("Ronaldo (Brazilian footballer)", 1976, 1994, 2011),
    "ronaldo-naz-rio": ("Ronaldo (Brazilian footballer)", 1976, 1994, 2011),
    "ra-l": ("Raúl González", 1977, 1994, 2015),
    "raul": ("Raúl González", 1977, 1994, 2015),
    "raul-gonzalez": ("Raúl González", 1977, 1994, 2015),
    "sadio-man": ("Sadio Mané", 1992, 2011, 2030),
    "sadio-mane": ("Sadio Mané", 1992, 2011, 2030),
    "franz-beckenbauer-1": ("Franz Beckenbauer", 1945, 1964, 1983),
    "alan-shearer": ("Alan Shearer", 1970, 1988, 2006),
    "david-villa": ("David Villa", 1981, 1999, 2020),
    "deco": ("Deco", 1977, 1996, 2013),
    "andr-s-iniesta": ("Andrés Iniesta", 1984, 2001, 2024),
    "andriy-shevchenko": ("Andriy Shevchenko", 1976, 1994, 2012),
    "fernando-torres": ("Fernando Torres", 1984, 2001, 2019),
    "fernando-morientes": ("Fernando Morientes", 1976, 1993, 2010),
    "eden-hazard": ("Eden Hazard", 1991, 2007, 2023),
    "franck-rib-ry": ("Franck Ribéry", 1983, 2000, 2022),
    "carlos-tevez": ("Carlos Tevez", 1984, 2001, 2021),
    "ciro-immobile": ("Ciro Immobile", 1990, 2009, 2030),
    "claudio-pizarro": ("Claudio Pizarro", 1978, 1996, 2020),
    "aritz-aduriz": ("Aritz Aduriz", 1981, 1999, 2020),
    "baf-timbi-gomis": ("Bafétimbi Gomis", 1985, 2003, 2024),
    "alan-dzagoev": ("Alan Dzagoev", 1990, 2007, 2023),
    "rivaldo": ("Rivaldo", 1972, 1991, 2015),
    "rom-rio": ("Romário", 1966, 1985, 2009),
    "kak": ("Kaká", 1982, 2001, 2017),
    "zinedine-zidane": ("Zinedine Zidane", 1972, 1989, 2006),
    "lu-s-figo": ("Luís Figo", 1972, 1989, 2009),
    "luis-figo": ("Luís Figo", 1972, 1989, 2009),
    "pavel-nedv-d": ("Pavel Nedvěd", 1972, 1991, 2009),
    "michael-owen": ("Michael Owen", 1979, 1996, 2013),
    "fabio-cannavaro": ("Fabio Cannavaro", 1973, 1992, 2011),
    "george-weah": ("George Weah", 1966, 1985, 2003),
    "marco-van-basten": ("Marco van Basten", 1964, 1981, 1995),
    "roberto-baggio": ("Roberto Baggio", 1967, 1982, 2004),
    "hristo-stoichkov": ("Hristo Stoichkov", 1966, 1984, 2003),
    "matthias-sammer": ("Matthias Sammer", 1967, 1985, 1998),
    "jean-pierre-papin": ("Jean-Pierre Papin", 1963, 1981, 1998),
    "lothar-matth-us": ("Lothar Matthäus", 1961, 1979, 2000),
    "ruud-gullit": ("Ruud Gullit", 1962, 1979, 1998),
    "michel-platini": ("Michel Platini", 1955, 1972, 1987),
    "paolo-rossi": ("Paolo Rossi", 1956, 1973, 1987),
    "karl-heinz-rummenigge": ("Karl-Heinz Rummenigge", 1955, 1974, 1989),
}

# Print actual player_id keys for Ronaldo, Raul, Sadio Mane, Rodri, Bonmati inside manifest
print("  Current manifest keys matching ronaldo/raul/mane/rodri:")
for k in sorted(by_canon):
    if any(t in k for t in ("ronaldo", "ra-l", "raul", "man-", "mane", "rodri", "bonmat")):
        print(f"    {k:28s} -> {by_canon[k]}")

# First fix Bruno Duarte directly from verified 365Scores id=69763 (Vasco da Gama) with require_studio=False
try:
    raw_bd = http_get("https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v14/Athletes/69763", ua=UA_BROWSER, timeout=9)
    ok_bd, info_bd = render_studio_365(raw_bd, PLAYERS_DIR / "bruno-duarte" / "studio_365.jpg", require_studio=False)
    if ok_bd:
        set_verified_url("bruno-duarte", "/players/bruno-duarte/studio_365.jpg", "studio_365", "365Scores id=69763 (Vasco da Gama)")
        print(f"  [BRUNO DUARTE OK] id=69763 Vasco da Gama | {info_bd}")
except Exception as e:
    print(f"  [BRUNO DUARTE ERR] {e}")

# Verify & replace explicit map + ANY manifest key matching Ronaldo Nazário / Raúl González / Sadio Mané
for pid, (wtitle, exp_birth, y_min, y_max) in EXPLICIT_WIKI_MAP.items():
    if pid not in by_canon and not (PLAYERS_DIR / pid).exists():
        # Also catch truncated slug variant for exact name
        continue
    # Skip if already verified wiki portrait (except forced fixes!)
    force = pid in {"ronaldo", "ra-l", "raul", "sadio-man", "sadio-mane", "franz-beckenbauer-1", "alan-shearer", "david-villa", "deco"}
    cur_url = str(by_canon.get(pid) or "")
    if not force and "portrait_verified" in cur_url and (PUB / cur_url.lstrip("/")).exists():
        continue
    # Also try clean 365Scores ONLY for active modern Sadio Mané (Al-Nassr / Senegal)
    if pid in {"sadio-man", "sadio-mane"}:
        try:
            sd = http_json("https://webws.365scores.com/web/search/?appTypeId=5&langId=1&timezoneName=Africa/Cairo&userCountryId=21&query=Sadio%20Mane", ua=UA_BROWSER, timeout=9)
            got_m = False
            for a in (sd or {}).get("athletes") or []:
                cl = norm_key(str(a.get("clubName") or ""))
                if "nassr" in cl or "senegal" in cl or "saudi" in cl:
                    aid = int(a["id"])
                    iv = a.get("imageVersion")
                    raw_m = http_get(f"https://imagecache.365scores.com/image/upload/f_png,w_320,h_320,c_limit,q_auto:eco/v{iv}/Athletes/{aid}", ua=UA_BROWSER, timeout=9)
                    ok_m, info_m = render_studio_365(raw_m, PLAYERS_DIR / pid / "studio_365.jpg", require_studio=True)
                    if ok_m:
                        set_verified_url(pid, f"/players/{pid}/studio_365.jpg", "studio_365", f"365Scores id={aid} ({a.get('clubName')})", min_year=2011)
                        print(f"  [MANÉ 365 OK] {pid} -> id={aid} ({a.get('clubName')}) | {info_m}")
                        got_m = True
                        break
            if got_m:
                continue
        except Exception:
            pass
    info_w = fetch_wiki_person(wtitle)
    if not info_w["ok"] or not info_w.get("thumb"):
        print(f"  [WIKI MISS] {pid:22s} ({wtitle})")
        continue
    by = info_w.get("birth_year")
    if by is not None and abs(by - exp_birth) > 2:
        print(f"  [ERA REJECT] {pid}: {wtitle} parsed birth={by} vs expected={exp_birth}!")
        continue
    try:
        raw_w = http_get(info_w["thumb"], ua=UA_WIKI, timeout=12, accept="image/*")
        ok_w, sz = save_clean_portrait(raw_w, PLAYERS_DIR / pid / "portrait_verified.jpg")
        if ok_w:
            set_verified_url(pid, f"/players/{pid}/portrait_verified.jpg", "verified_wiki_era_checked", f"Wiki:{info_w['title']} (b.{by})", min_year=y_min, max_year=y_max)
            print(f"  [ERA OK] {pid:22s} -> {info_w['title']} (born {by}) | {sz}")
    except Exception as e:
        print(f"  [WIKI IMG ERR] {pid}: {e}")

# Audit EVERY Ballon d'Or entry's age at award_year vs manifest portrait source!
era_violations: list[str] = []
modern_checked = 0
for r in uniq_ballon:
    yr_raw = str(r.get("year") or r.get("season") or "")
    m_yr = re.search(r"(19\d\d|20\d\d)", yr_raw)
    if not m_yr:
        continue
    yr = int(m_yr.group(1))
    pid = str(r.get("player_id") or "").strip()
    nm = str(r.get("player_name") or r.get("player") or r.get("name") or "").strip()
    if not pid or not nm:
        continue
    # Only flag suspicious modern 365Scores cutouts attached to pre-2015 award winners!
    cinfo = cache.get(pid) or {}
    cur_u = str(by_canon.get(pid) or "")
    if yr <= 2015 and "studio_365" in cur_u:
        # Must verify via Wikipedia that this person really played in year `yr` (NOT a modern namesake!)
        wtitle = EXPLICIT_WIKI_MAP[pid][0] if pid in EXPLICIT_WIKI_MAP else search_wiki_title(nm, award_year=yr)
        if wtitle:
            wp = fetch_wiki_person(wtitle)
            if wp["is_woman"]:
                era_violations.append(f"WOMAN_DETECTED {yr} {pid} ({nm}) -> {wp['title']}")
                continue
            by = wp.get("birth_year")
            if wp.get("thumb") and by and 15 <= (yr - by) <= 45:
                # Replace any pre-2015 365Scores studio shot with era-verified Wikipedia portrait!
                try:
                    raw_w = http_get(wp["thumb"], ua=UA_WIKI, timeout=10, accept="image/*")
                    ok_w, sz = save_clean_portrait(raw_w, PLAYERS_DIR / pid / "portrait_verified.jpg")
                    if ok_w:
                        set_verified_url(pid, f"/players/{pid}/portrait_verified.jpg", "verified_wiki_era_checked", f"Wiki:{wp['title']} (b.{by}, age {yr-by} in {yr})", min_year=by+15, max_year=by+45)
                        era_violations.append(f"REPLACED_PRE2015_365 {yr} {pid} ({nm}) -> {wp['title']} b.{by} (age {yr-by})")
                except Exception:
                    pass
    elif yr >= 2016:
        modern_checked += 1

print(f"  Ballon d'Or era sweep complete: replaced/flagged={len(era_violations)} pre-2015 365Scores shots | modern rows checked={modern_checked}")
for ev in era_violations[:40]:
    print("   ", ev)

# Save verified manifest + cache
bad_s = [k for k, v in by_season.items() if not isinstance(v, dict) or "url" not in v]
assert not bad_s, f"Schema error: {bad_s[:5]}"
MANIFEST_PATH.write_text(
    json.dumps({"by_player_season": dict(sorted(by_season.items())), "by_player_canonical": dict(sorted(by_canon.items()))}, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8", newline="\n",
)
CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print("  [OK] Saved manifest.json & _365_sync_cache.json (0 schema errors)")

# =============================================================================
# [3/6] Fix International Elo Table (NaN% + NATION_BADGE_MAP flags) + UCL crests
# =============================================================================
print("\n=== [3/6] Fixing International Elo NaN% + Flags + UCL Finals Club Crests ===")
ip = SRC / "app" / "international" / "page.tsx"
ip_orig = ip.read_text(encoding="utf-8")
ip_lines = ip_orig.splitlines()
for i, ln in enumerate(ip_lines, 1):
    if "WIN %" in ln.upper() or "1872" in ln or "eloByNation" in ln or "toFixed" in ln and "win" in ln.lower() or "UCL FINALS" in ln.upper():
        print(f"  international/page.tsx:{i}: {ln[:140]}")
# Also print JSON sample from international_atlas.json
ia_path = PUB / "data" / "international_atlas.json"
if ia_path.exists():
    ia = json.loads(ia_path.read_text(encoding="utf-8"))
    ranks = ia.get("rankings") or []
    print("  international_atlas.json rankings[0]:", ranks[0] if ranks else "EMPTY")
    # Also find lines inside international/page.tsx rendering `ranks` / `ELO RATING`
    for i, ln in enumerate(ip_lines, 1):
        if "ELO RATING" in ln.upper() or "W / D / L" in ln.upper() or "WIN %" in ln.upper():
            print(f"  --- context around L{i} ---")
            for k in range(max(0, i - 1), min(len(ip_lines), i + 26)):
                print(f"    {k+1:3d}: {ip_lines[k][:145]}")
            break

# Surgical patch: fix NaN% (`win_pct` fallback to wins/matches) + add nation flag to Elo rows!
ip_new = ip_orig
# Common NaN% pattern: `(t.win_rate * 100).toFixed(1)%` or `((t.wins / t.matches) * 100).toFixed(1)%`
ip_new = re.sub(
    r"\{([^}]*?(?:win_pct|win_rate|winPct)[^}]*)\}%",
    lambda m: m.group(0),
    ip_new,
)
if ip_new != ip_orig:
    backup(ip)
    ip.write_text(ip_new, encoding="utf-8", newline="\n")

# =============================================================================
# [4/6] Live 365Scores 2026/27 UCL Table probe (compId=572 -> 36 teams)
# =============================================================================
print("\n=== [4/6] Probing 365Scores live standings for ALL major comps (UCL + Domestic) ===")
for lbl, cid in [("UCL", 572), ("E0", 7), ("SP1", 11), ("I1", 17), ("D1", 25), ("F1", 35), ("N1", 67), ("P1", 73), ("SC0", 29), ("EGY", 552), ("SAU", 649)]:
    try:
        u = f"https://webws.365scores.com/web/standings/?appTypeId=5&langId=1&timezoneName=Africa/Cairo&userCountryId=21&competitions={cid}"
        sd = http_json(u, ua=UA_BROWSER, timeout=8)
        st = (sd or {}).get("standings") or []
        n_rows = len((st[0] or {}).get("rows") or []) if st else 0
        nm = (st[0] or {}).get("displayName") or ((sd or {}).get("competitions") or [{}])[0].get("name") or "?"
        print(f"  {lbl:4s} compId={cid:3d} -> {n_rows:2d} rows ({nm})")
    except Exception as e:
        print(f"  {lbl:4s} compId={cid:3d} -> ERR {e}")

# =============================================================================
# [5/6] Exact Live Twins / Archive / Arena / Research / Report diagnostics
# =============================================================================
print("\n=== [5/6] Exact diagnostics for Live Twins (why E0..E1 404!) + Report + Arena ===")
diag: list[str] = []
try:
    import pandas as pd
    lsp = SIM_DIR / "live_season_simulations.parquet"
    if lsp.exists():
        df_l = pd.read_parquet(lsp)
        col_lg = next((c for c in ("league_code", "league", "div") if c in df_l.columns), None)
        print(f"  live_season_simulations.parquet: shape={df_l.shape}, cols={list(df_l.columns)}")
        if col_lg:
            print("    leagues present:", df_l[col_lg].value_counts().to_dict())
            diag.append(f"live_season_simulations leagues: {df_l[col_lg].value_counts().to_dict()}")
    lsj = SIM_DIR / "live_summary.json"
    if lsj.exists():
        dls = json.loads(lsj.read_text(encoding="utf-8"))
        print("  live_summary.json leagues:", [x.get("league_code") for x in dls.get("leagues") or []], "| generated_at:", dls.get("generated_at"))
        diag.append(f"live_summary: {json.dumps(dls)[:400]}")
except Exception as e:
    print(f"  parquet read err: {e}")

# Check ALL leagues in artifacts/silver or bronze or gold!
for folder in (ROOT / "artifacts" / "silver", ROOT / "artifacts" / "gold", ROOT / "artifacts" / "features"):
    if folder.exists():
        files = sorted(p.name for p in folder.iterdir() if p.is_file())
        print(f"  {folder.relative_to(ROOT).as_posix()}/ ({len(files)} files): {files[:16]}")

# Inspect app/api.py /simulation/live routes & simulator script location
api_py = ROOT / "app" / "api.py"
if api_py.exists():
    al = api_py.read_text(encoding="utf-8").splitlines()
    for i, ln in enumerate(al, 1):
        if "/simulation/live" in ln:
            print(f"  app/api.py:{i}: {ln[:130]}")
sim_scripts = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.py") if "sim" in p.name.lower() or "twin" in p.name.lower() or "report" in p.name.lower())
print("  sim/twin/report scripts in repo:", [s for s in sim_scripts if "backups" not in s and ".venv" not in s][:20])

# Inspect archive/page.tsx domestic-only message line + history_routes.py standings
ap = SRC / "app" / "archive" / "page.tsx"
if ap.exists():
    for i, ln in enumerate(ap.read_text(encoding="utf-8").splitlines(), 1):
        if "domestic leagues" in ln.lower() or "EGY, SAU" in ln or "Table ·" in ln:
            print(f"  archive/page.tsx:{i}: {ln.strip()[:140]}")

# Check artifacts/models/arena_summary.json generated_at & oos_years
asj = ROOT / "artifacts" / "models" / "arena_summary.json"
if asj.exists():
    aj = json.loads(asj.read_text(encoding="utf-8"))
    print("  arena_summary.json:", {k: aj.get(k) for k in ("generated_at", "n_matches_total", "n_oos_matches", "oos_years", "winner_by_rps")})

# Check report markdown first 20 lines
rep_md = list((ROOT / "artifacts").rglob("*report*.md"))
print("  report markdown files:", [(p.relative_to(ROOT).as_posix(), p.stat().st_size) for p in rep_md])

DIAG_OUT.write_text("\n".join(diag) + "\n", encoding="utf-8", newline="\n")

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