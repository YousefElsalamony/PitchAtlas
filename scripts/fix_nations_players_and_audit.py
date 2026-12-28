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

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
DATA_DIR = PUB / "data"
NATIONS_DIR = PUB / "badges" / "nations"
PLAYERS_DIR = PUB / "players"
MANIFEST_PATH = PLAYERS_DIR / "manifest.json"
CACHE_PATH = PLAYERS_DIR / "_365_sync_cache.json"
AUDIT_OUT = ROOT / "artifacts" / "frontend_full_audit.txt"

UA_365 = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
UA_WIKI = "PitchAtlasLocalSync/1.1 (https://github.com/YousefElsalamony/PitchAtlas; local-dev) Python-urllib/3.12"

backups: dict[Path, str] = {}
def backup(p: Path) -> None:
    if p.exists() and p not in backups:
        backups[p] = p.read_text(encoding="utf-8")

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def slugify(s: str) -> str:
    return norm_key(s).replace(" ", "-")

def http_get(url: str, ua: str = UA_365, timeout: int = 10, accept: str = "*/*", retries: int = 2) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(0.55 * (attempt + 1))
    raise last_err if last_err else RuntimeError("http_get failed")

def http_json(url: str, ua: str = UA_365, timeout: int = 10, retries: int = 2) -> dict:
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
            if cw < 40 or ch < 40:
                return False, f"empty crop {cw}x{ch}"
            scale = min((canvas_size * 0.94) / cw, (canvas_size * 0.92) / ch)
            nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
            resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (canvas_size, canvas_size), (255, 255, 255))
            canvas.paste(resized.convert("RGB"), ((canvas_size - nw) // 2, canvas_size - nh), mask=resized.split()[3])
            dest.parent.mkdir(parents=True, exist_ok=True)
            canvas.save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h}->{canvas_size} c={studio_hits}/4 ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, f"PIL err: {e}"

def save_png_checked(raw: bytes, dest: Path) -> tuple[bool, str]:
    try:
        with Image.open(io.BytesIO(raw)) as im:
            rgba = im.convert("RGBA")
            w, h = rgba.size
            if w < 24 or h < 16:
                return False, f"tiny {w}x{h}"
            non_trans = sum(1 for px in rgba.getdata() if px[3] > 20)
            vis = non_trans / max(1, w * h)
            if vis < 0.05:
                return False, f"blank ({vis:.1%})"
            dest.parent.mkdir(parents=True, exist_ok=True)
            rgba.save(dest, format="PNG")
            return True, f"{w}x{h} vis={vis:.0%} ({dest.stat().st_size:,} B)"
    except Exception as e:
        return False, f"PIL err: {e}"

# =============================================================================
# [1/6] Fix ArenaDesk.tsx duplicate React keys + inspect Arena lines
# =============================================================================
print("=== [1/6] Fix ArenaDesk.tsx:683 duplicate React key ===")
arena_desk = SRC / "components" / "ArenaDesk.tsx"
if arena_desk.exists():
    ad_orig = arena_desk.read_text(encoding="utf-8")
    old_k = 'key={`${c.model}-${c.alpha ?? idx}`}'
    new_k = 'key={`${c.model}-${c.alpha != null ? Number(c.alpha).toFixed(4) : "na"}-${idx}`}'
    if old_k in ad_orig:
        backup(arena_desk)
        arena_desk.write_text(ad_orig.replace(old_k, new_k), encoding="utf-8", newline="\n")
        print(f"  [OK] Replaced duplicate key in ArenaDesk.tsx ({ad_orig.count(old_k)} occurrence(s))")
    else:
        print("  [SKIP] Exact duplicate key already replaced")
    adl = arena_desk.read_text(encoding="utf-8").splitlines()
    print("  ArenaDesk.tsx lines 672-706:")
    for i in range(671, min(len(adl), 706)):
        print(f"    {i+1:3d}: {adl[i][:145]}")

# =============================================================================
# [2/6] Inspect World Cup FINAL SCORE bug + continental club keys
# =============================================================================
print("\n=== [2/6] World Cup FINAL SCORE & CAF/AFC/Libertadores key audit ===")
enc_path = DATA_DIR / "world_football_encyclopedia.json"
enc = json.loads(enc_path.read_text(encoding="utf-8"))
wc = enc.get("world_cup") or {}
print("  world_cup keys:", list(wc.keys()))
finals = wc.get("finals") or wc.get("editions") or wc.get("history") or []
print(f"  world_cup finals count: {len(finals)}")
for row in finals[:6]:
    print("    sample:", json.dumps(row, ensure_ascii=False))

# Check international/page.tsx lines rendering FINAL SCORE & FIFA table & World Cup Champions
ip = SRC / "app" / "international" / "page.tsx"
ipl = ip.read_text(encoding="utf-8").splitlines()
for marker in ("FINAL SCORE", "EVERY FIFA WORLD CUP FINAL", "ALL-TIME WORLD CUP CHAMPIONS", "OFFICIAL FIFA RANKING", "CAF · AFC"):
    for i, ln in enumerate(ipl, 1):
        if marker.lower() in ln.lower():
            print(f"  international/page.tsx:{i} ({marker}):")
            for k in range(max(0, i - 1), min(len(ipl), i + 18)):
                print(f"    {k+1:3d}: {ipl[k][:145]}")
            break

# Verify continental club keys inside badgeManifest.ts
bm_path = SRC / "lib" / "badgeManifest.ts"
bm_txt = bm_path.read_text(encoding="utf-8")
m_club = re.search(r"export const CLUB_BADGE_MAP: Record<string, string> = (\{[\s\S]*?\});", bm_txt)
club_map: dict[str, str] = json.loads(m_club.group(1)) if m_club else {}
for check_c in ("TP Mazembe", "Wydad AC", "Raja CA", "Mamelodi Sundowns", "Suwon Samsung Bluewings", "Man City", "Man United", "Arsenal"):
    nk = norm_key(check_c)
    print(f"  CLUB_BADGE_MAP[{nk!r}] -> {club_map.get(nk)}")

# =============================================================================
# [3/6] Fetch ALL National Team logos (365Scores first -> flagcdn fallback)
# =============================================================================
print("\n=== [3/6] Fetching ALL national team logos -> public/badges/nations/ ===")
nations: set[str] = set()

def collect_nations_from_json(obj, key_hints=("nation", "team", "champion", "runner_up", "country", "host")):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and v.strip() and k.lower() in key_hints:
                for part in re.split(r"\s*/\s*", v.strip()):
                    if 2 <= len(part) <= 32 and not re.search(r"\d", part):
                        nations.add(part.strip())
            else:
                collect_nations_from_json(v, key_hints)
    elif isinstance(obj, list):
        for it in obj:
            collect_nations_from_json(it, key_hints)

collect_nations_from_json(enc.get("fifa_world_ranking") or [])
collect_nations_from_json(wc)

# Also pull all nations from international Elo atlas JSON(s) if on disk
for jf in sorted(list(DATA_DIR.glob("*intl*.json")) + list(DATA_DIR.glob("*international*.json")) + list((ROOT / "artifacts").rglob("*intl*.json"))):
    if jf.stat().st_size < 5_000_000:
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("rankings"), list):
                for r in d["rankings"]:
                    t = str((r or {}).get("team") or "").strip()
                    if t:
                        nations.add(t)
        except Exception:
            pass

# Clean non-nation artifacts (e.g., "South Korea Japan" -> split)
clean_nations: list[str] = []
for n in sorted(nations):
    if n == "South Korea Japan":
        clean_nations.extend(["South Korea", "Japan"])
    elif n in {"TBD", "Unknown", "FIFA", "None"}:
        continue
    else:
        clean_nations.append(n)
clean_nations = sorted(set(clean_nations))
print(f"  Total unique nations collected: {len(clean_nations)}")

# Probe Spain competitor structure from 365Scores once
sp_probe = search_365("Spain")
if sp_probe and sp_probe.get("competitors"):
    print("  365Scores competitor sample (Spain):", json.dumps(sp_probe["competitors"][:3], ensure_ascii=False)[:420])

# ISO2 map for clean flagcdn.com fallback (handles historical & UK home nations!)
NATION_ISO2: dict[str, str] = {
    "afghanistan": "af", "albania": "al", "algeria": "dz", "andorra": "ad", "angola": "ao",
    "argentina": "ar", "armenia": "am", "australia": "au", "austria": "at", "azerbaijan": "az",
    "bahrain": "bh", "bangladesh": "bd", "belarus": "by", "belgium": "be", "benin": "bj",
    "bolivia": "bo", "bosnia and herzegovina": "ba", "bosnia herzegovina": "ba", "botswana": "bw",
    "brazil": "br", "bulgaria": "bg", "burkina faso": "bf", "burundi": "bi", "cabo verde": "cv",
    "cape verde": "cv", "cameroon": "cm", "canada": "ca", "chile": "cl", "china": "cn",
    "china pr": "cn", "colombia": "co", "comoros": "km", "congo": "cg", "congo dr": "cd",
    "dr congo": "cd", "costa rica": "cr", "cote d ivoire": "ci", "ivory coast": "ci",
    "croatia": "hr", "cuba": "cu", "curacao": "cw", "cyprus": "cy", "czechia": "cz",
    "czech republic": "cz", "czechoslovakia": "cz", "denmark": "dk", "ecuador": "ec",
    "egypt": "eg", "el salvador": "sv", "england": "gb-eng", "equatorial guinea": "gq",
    "estonia": "ee", "ethiopia": "et", "faroe islands": "fo", "finland": "fi", "france": "fr",
    "gabon": "ga", "gambia": "gm", "georgia": "ge", "germany": "de", "west germany": "de",
    "east germany": "de", "ghana": "gh", "greece": "gr", "guatemala": "gt", "guinea": "gn",
    "guinea bissau": "gw", "haiti": "ht", "honduras": "hn", "hungary": "hu", "iceland": "is",
    "india": "in", "indonesia": "id", "iran": "ir", "ir iran": "ir", "iraq": "iq",
    "ireland": "ie", "republic of ireland": "ie", "italy": "it", "jamaica": "jm", "japan": "jp",
    "jordan": "jo", "kazakhstan": "kz", "kenya": "ke", "korea republic": "kr", "south korea": "kr",
    "korea dpr": "kp", "north korea": "kp", "kosovo": "xk", "kuwait": "kw", "kyrgyz republic": "kg",
    "latvia": "lv", "lebanon": "lb", "libya": "ly", "lithuania": "lt", "luxembourg": "lu",
    "madagascar": "mg", "malawi": "mw", "malaysia": "my", "mali": "ml", "malta": "mt",
    "mauritania": "mr", "mexico": "mx", "moldova": "md", "montenegro": "me", "morocco": "ma",
    "mozambique": "mz", "namibia": "na", "netherlands": "nl", "new zealand": "nz",
    "nicaragua": "ni", "niger": "ne", "nigeria": "ng", "north macedonia": "mk",
    "northern ireland": "gb-nir", "norway": "no", "oman": "om", "palestine": "ps",
    "panama": "pa", "paraguay": "py", "peru": "pe", "philippines": "ph", "poland": "pl",
    "portugal": "pt", "qatar": "qa", "romania": "ro", "russia": "ru", "soviet union": "ru",
    "rwanda": "rw", "saudi arabia": "sa", "scotland": "gb-sct", "senegal": "sn", "serbia": "rs",
    "yugoslavia": "rs", "sierra leone": "sl", "slovakia": "sk", "slovenia": "si",
    "south africa": "za", "spain": "es", "sudan": "sd", "suriname": "sr", "sweden": "se",
    "switzerland": "ch", "syria": "sy", "tanzania": "tz", "thailand": "th", "togo": "tg",
    "trinidad and tobago": "tt", "tunisia": "tn", "turkey": "tr", "turkiye": "tr",
    "uganda": "ug", "ukraine": "ua", "united arab emirates": "ae", "uae": "ae",
    "united states": "us", "usa": "us", "uruguay": "uy", "uzbekistan": "uz",
    "venezuela": "ve", "vietnam": "vn", "wales": "gb-wls", "yemen": "ye", "zambia": "zm",
    "zimbabwe": "zw", "dutch east indies": "id", "zaire": "cd", "german dr": "de",
    "federal republic of germany": "de", "serbia and montenegro": "rs",
}

nation_map: dict[str, str] = {}
NATIONS_DIR.mkdir(parents=True, exist_ok=True)
n_365 = n_flag = n_miss = 0
HISTORIC_FLAG_ONLY = {"west germany", "east germany", "soviet union", "czechoslovakia", "yugoslavia", "dutch east indies", "zaire", "serbia and montenegro"}

for nat in clean_nations:
    nk = norm_key(nat)
    sl = slugify(nat)
    dest = NATIONS_DIR / f"{sl}.png"
    rel = f"/badges/nations/{sl}.png"
    if dest.exists() and dest.stat().st_size > 400:
        nation_map[nk] = rel
        n_365 += 1
        continue

    saved = False
    # 1) Try 365Scores official national team crest/flag first (skip historic dissolved nations)
    if nk not in HISTORIC_FLAG_ONLY:
        query_nat = {"usa": "USA", "united states": "USA", "korea republic": "South Korea", "cote d ivoire": "Ivory Coast", "ir iran": "Iran", "turkiye": "Turkey", "czechia": "Czech Republic", "dr congo": "DR Congo", "congo dr": "DR Congo"}.get(nk, nat)
        d = search_365(query_nat)
        time.sleep(0.08)
        best_c = None
        for c in (d or {}).get("competitors") or []:
            if c.get("sportId") is not None and c.get("sportId") != 1:
                continue
            cn = norm_key(str(c.get("name") or ""))
            # Must match exact nation name (reject clubs/women/youth/beach/futsal!)
            if any(b in cn.split() for b in ("women", "w", "u17", "u19", "u20", "u21", "u23", "youth", "futsal", "beach", "olympic", "fc", "sc", "cf", "ac", "united", "city", "sporting")):
                continue
            if cn == nk or cn == norm_key(query_nat):
                # Prefer competitor whose type == 2 (national) or popularityRank lowest
                best_c = c
                if c.get("type") in (2, "national") or c.get("competitorType") == 2 or c.get("isNational") is True:
                    break
        if best_c:
            cid = int(best_c["id"])
            iver = best_c.get("imageVersion")
            c_urls = []
            if iver not in (None, "", 0, "0"):
                c_urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_128,h_128,c_limit,q_auto:eco/v{iver}/Competitors/{cid}")
            c_urls.append(f"https://imagecache.365scores.com/image/upload/f_png,w_128,h_128,c_limit,q_auto:eco/Competitors/{cid}")
            for cu in c_urls:
                try:
                    raw = http_get(cu, ua=UA_365, timeout=8, accept="image/png,image/*", retries=1)
                    ok, _ = save_png_checked(raw, dest)
                    if ok:
                        nation_map[nk] = rel
                        n_365 += 1
                        saved = True
                        break
                except Exception:
                    continue

    # 2) Crisp flagcdn.com fallback (80px PNG, saved locally)
    if not saved and nk in NATION_ISO2:
        iso = NATION_ISO2[nk]
        try:
            raw = http_get(f"https://flagcdn.com/w80/{iso}.png", ua=UA_365, timeout=8, accept="image/png,image/*", retries=1)
            ok, _ = save_png_checked(raw, dest)
            if ok:
                nation_map[nk] = rel
                n_flag += 1
                saved = True
        except Exception:
            pass

    if not saved:
        n_miss += 1
        print(f"    [MISS NATION] {nat} (norm={nk!r})")

# Add handy synonym keys pointing to verified saved files
NAT_ALIASES = {
    "usa": "united states",
    "us": "united states",
    "united states": "usa",
    "south korea": "korea republic",
    "korea republic": "south korea",
    "ivory coast": "cote d ivoire",
    "turkey": "turkiye",
    "czech republic": "czechia",
    "dr congo": "congo dr",
    "ir iran": "iran",
    "bosnia and herzegovina": "bosnia herzegovina",
    "cape verde": "cabo verde",
    "holland": "netherlands",
    "republic of ireland": "ireland",
    "uae": "united arab emirates",
}
for k_alias, k_target in NAT_ALIASES.items():
    if k_alias not in nation_map and k_target in nation_map:
        nation_map[k_alias] = nation_map[k_target]

print(f"  National team logos resolved: 365Scores/cached={n_365}, flagcdn={n_flag}, missing={n_miss} | map keys={len(nation_map)}")

# Write/update NATION_BADGE_MAP cleanly inside badgeManifest.ts (idempotent)
bm_orig = bm_path.read_text(encoding="utf-8")
bm_clean = re.sub(r"\n*export const NATION_BADGE_MAP: Record<string, string> = \{[\s\S]*?\};\s*", "\n", bm_orig).rstrip() + "\n"
bm_new = (
    bm_clean
    + "\nexport const NATION_BADGE_MAP: Record<string, string> = "
    + json.dumps(dict(sorted(nation_map.items())), indent=2, ensure_ascii=False)
    + ";\n"
)
backup(bm_path)
bm_path.write_text(bm_new, encoding="utf-8", newline="\n")
print("  [OK] Updated frontend/src/lib/badgeManifest.ts with NATION_BADGE_MAP")

# =============================================================================
# [4/6] Fix ALL players: Rodri audit, Uruguay Suarez, Cruyff 1973, truncated slugs,
#       Havertz, Dembele, Ronaldinho, Lampard, Henry + ALL remaining misses!
# =============================================================================
print("\n=== [4/6] Deep player portrait audit & repair (365Scores + vintage wiki) ===")
manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_canon: dict[str, str] = manifest.get("by_player_canonical") or {}
by_season: dict[str, dict] = manifest.get("by_player_season") or {}
cache: dict[str, dict] = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}

# 4A) Audit key stars in _365_sync_cache.json (check for wrong namesake like Rodri!)
print("  Cache audit for flagship stars:")
for star in ("rodri", "rodrigo-hernandez", "vitinha", "lamine-yamal", "erling-haaland", "kylian-mbapp", "bruno-fernandes", "kai-havertz", "ousmane-demb-l", "jude-bellingham"):
    hits = [(k, cache[k]) for k in cache if star in k]
    for k, v in hits[:3]:
        print(f"    {k:24s} -> {v}")

# Verify Rodri is Man City / Spain (not Rodri Sanchez / Betis / etc.)!
def refetch_exact_365(pid: str, queries: list[str], req_clubs: set[str], exclude_ids: set[int] | None = None, require_studio: bool = True) -> tuple[bool, str]:
    exclude_ids = exclude_ids or set()
    for q in queries:
        d = search_365(q)
        time.sleep(0.15)
        for a in (d or {}).get("athletes") or []:
            if a.get("sportId") is not None and a.get("sportId") != 1:
                continue
            aid = int(a.get("id") or 0)
            if not aid or aid in exclude_ids:
                continue
            cl = norm_key(str(a.get("clubName") or ""))
            nm = norm_key(str(a.get("name") or ""))
            if req_clubs and not any(rc in cl for rc in req_clubs):
                continue
            raw_img, err = download_365_athlete(aid, a.get("imageVersion"))
            if not raw_img:
                continue
            dest = PLAYERS_DIR / pid / "studio_365.jpg"
            ok, info = render_studio_white_square(raw_img, dest, require_studio=require_studio)
            if ok:
                url = f"/players/{pid}/studio_365.jpg"
                by_canon[pid] = url
                for sk, sinfo in list(by_season.items()):
                    if sk.split("::", 1)[0] == pid and sinfo.get("era") != "vintage" and int(sinfo.get("year") or 9999) >= 1995:
                        by_season[sk] = {**sinfo, "url": url, "tier": "studio_365"}
                cache[pid] = {"status": "OK", "id": aid, "url": url, "club": a.get("clubName") or "", "name": a.get("name") or ""}
                return True, f"id={aid} {a.get('name')} ({a.get('clubName')}) | {info}"
    return False, "no verified studio cutout"

# Check Rodri specifically!
for rkey in [k for k in by_canon if k in ("rodri", "rodrigo-hern-ndez", "rodrigo-hernandez")]:
    rc = cache.get(rkey) or {}
    rclub = norm_key(str(rc.get("club") or ""))
    if "manchester city" not in rclub and "man city" not in rclub and "spain" not in rclub:
        ok, msg = refetch_exact_365(rkey, ["Rodri Manchester City", "Rodrigo Hernandez"], {"manchester city", "man city", "spain"})
        print(f"  [RODRI CHECK] {rkey}: old_club={rclub!r} -> fixed={ok} | {msg}")

# 4B) Explicit targeted fixes for Kai Havertz, Ousmane Dembélé, Alexander Sørloth, Albert Guðmundsson, Ahmed Yasser Rayan
EXPLICIT_365_TARGETS: dict[str, tuple[list[str], set[str]]] = {
    "kai-havertz": (["Kai Havertz Arsenal", "Kai Havertz"], {"arsenal"}),
    "ousmane-demb-l": (["Ousmane Dembele PSG", "Ousmane Dembélé", "Dembele Paris"], {"paris", "psg"}),
    "ousmane-dembele": (["Ousmane Dembele PSG", "Ousmane Dembélé"], {"paris", "psg"}),
    "alexander-s-rloth": (["Alexander Sorloth Atletico", "Alexander Sørloth"], {"atletico", "villarreal"}),
    "albert-gu-mundsson": (["Albert Gudmundsson Fiorentina", "Albert Guðmundsson"], {"fiorentina", "genoa"}),
    "ahmed-yasser-rayyan": (["Ahmed Yasser Rayan", "Ahmed Rayan National Bank"], {"national bank", "bank", "ceramica", "ahly"}),
    "bruno-duarte": (["Bruno Duarte"], set()),
}
for pid, (qs, req_c) in EXPLICIT_365_TARGETS.items():
    if pid in by_canon or (PLAYERS_DIR / pid).exists():
        # Reuse already downloaded studio_365.jpg if folder exists from Golden Boot
        if pid == "ahmed-yasser-rayyan" and (PLAYERS_DIR / "ahmed-yasser-rayan" / "studio_365.jpg").exists():
            u = "/players/ahmed-yasser-rayan/studio_365.jpg"
            by_canon[pid] = u
            for sk, sinfo in list(by_season.items()):
                if sk.split("::", 1)[0] == pid:
                    by_season[sk] = {**sinfo, "url": u, "tier": "studio_365"}
            print(f"  [REUSE] {pid} -> {u}")
            continue
        ok, msg = refetch_exact_365(pid, qs, req_c)
        print(f"  [TARGET] {pid:22s} -> ok={ok} | {msg}")

# 4C) Uruguay Luis Suárez (1987) — print ALL 365Scores candidates & bind exact ID != 60400
d_suarez = search_365("Luis Suarez") or {}
s_cands = [a for a in (d_suarez.get("athletes") or []) if a.get("sportId") == 1 and "suarez" in norm_key(str(a.get("name") or ""))]
print("  365Scores Luis Suárez candidates:")
for sc in s_cands[:8]:
    print(f"    id={sc.get('id')} name={sc.get('name')!r} club={sc.get('clubName')!r} imgVer={sc.get('imageVersion')}")
# Try Inter Miami / Uruguay / Gremio / Nacional
uru_ok, uru_msg = refetch_exact_365(
    "luis-suarez-uruguay-1987",
    ["Luis Alberto Suarez", "Luis Suarez Miami", "Luis Suarez"],
    {"miami", "gremio", "nacional", "uruguay", "barcelona", "atletico", "liverpool"},
    exclude_ids={60400},
)
print(f"  [URU SUAREZ 1987] ok={uru_ok} | {uru_msg}")
if uru_ok:
    u1987 = "/players/luis-suarez-uruguay-1987/studio_365.jpg"
    by_canon["luis-su-rez"] = u1987
    for sk, sinfo in list(by_season.items()):
        if "su" in sk.lower() and "rez" in sk.lower():
            yr = int(sinfo.get("year") or 0)
            if 1995 <= yr <= 2024 and "sporting" not in norm_key(str(sinfo.get("club") or "")):
                by_season[sk] = {**sinfo, "url": u1987, "tier": "studio_365"}

# 4D) Fix 1973 Johan Cruyff (old-man photo -> young 1974 portrait!) + inspect ALL Cruyff keys
print("  Johan Cruyff manifest entries:")
cruyff_1974_url = None
for sk, sinfo in sorted(by_season.items()):
    if "cruyff" in sk:
        print(f"    {sk!r} -> {sinfo}")
        if "1974" in sk and sinfo.get("url"):
            cruyff_1974_url = sinfo["url"]
if cruyff_1974_url:
    by_canon["johan-cruyff"] = cruyff_1974_url
    for sk, sinfo in list(by_season.items()):
        if "cruyff" in sk:
            yr = int(sinfo.get("year") or 0)
            if 1965 <= yr <= 1984:
                by_season[sk] = {**sinfo, "url": cruyff_1974_url, "tier": "verified_commons_vintage"}
                print(f"    [FIX] {sk!r} -> {cruyff_1974_url}")

# 4E) Fix confirmed-bad retired legends (Ronaldinho, Frank Lampard, Thierry Henry) via 365Scores -> Wikimedia verified portrait
def fetch_wiki_portrait(pid: str, titles: list[str], must_contain: tuple[str, ...]) -> tuple[bool, str]:
    for wt in titles:
        try:
            sm_u = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(wt.replace(" ", "_"))
            sm = http_json(sm_u, ua=UA_WIKI, timeout=12, retries=2)
            time.sleep(0.85)
            desc = (str(sm.get("description") or "") + " " + str(sm.get("extract") or "")).lower()
            if not all(mc in desc for mc in must_contain):
                continue
            thumb = (sm.get("thumbnail") or {}).get("source")
            if not thumb:
                continue
            # Request clean 360px portrait thumbnail
            thumb = re.sub(r"/\d+px-", "/360px-", thumb)
            raw = http_get(thumb, ua=UA_WIKI, timeout=12, accept="image/*", retries=2)
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
                if w < 120 or h < 120 or w / max(1, h) > 1.5:
                    continue
                dest = PLAYERS_DIR / pid / "portrait_verified.jpg"
                dest.parent.mkdir(parents=True, exist_ok=True)
                im.convert("RGB").save(dest, format="JPEG", quality=92, optimize=True)
            url = f"/players/{pid}/portrait_verified.jpg"
            by_canon[pid] = url
            for sk, sinfo in list(by_season.items()):
                if sk.split("::", 1)[0] == pid:
                    by_season[sk] = {**sinfo, "url": url, "tier": "verified_wiki_portrait"}
            return True, f"Wikipedia ({wt}) {w}x{h} ({dest.stat().st_size:,} B)"
        except Exception as e:
            last = str(e)
    return False, "wiki failed"

LEGEND_FIXES = [
    ("ronaldinho", ["Ronaldinho"], ("brazil", "football")),
    ("frank-lampard", ["Frank Lampard"], ("english", "football")),
    ("thierry-henry", ["Thierry Henry"], ("french", "football")),
]
for pid, titles, mc in LEGEND_FIXES:
    if pid in by_canon or (PLAYERS_DIR / pid).exists():
        ok, msg = fetch_wiki_portrait(pid, titles, mc)
        print(f"  [LEGEND] {pid:18s} -> ok={ok} | {msg}")

# 4F) Retry ALL missed modern players whose real name can be recovered from history JSON/parquet!
real_names: dict[str, tuple[str, set[str]]] = {}
hist_dir = ROOT / "artifacts" / "gold" / "history"
if hist_dir.exists():
    for jf in sorted(hist_dir.glob("*.json")):
        try:
            obj = json.loads(jf.read_text(encoding="utf-8"))
            rows = obj if isinstance(obj, list) else (obj.get("rows") or obj.get("scorers") or obj.get("awards") or [])
            if isinstance(rows, list):
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    p_id = str(r.get("player_id") or "").strip()
                    p_nm = str(r.get("player_name") or r.get("player") or r.get("name") or "").strip()
                    cl = str(r.get("club") or r.get("team") or "").strip()
                    if p_id and p_nm:
                        nm0, cl0 = real_names.get(p_id, (p_nm, set()))
                        if len(p_nm) > len(nm0):
                            nm0 = p_nm
                        if cl:
                            cl0.add(cl)
                        real_names[p_id] = (nm0, cl0)
        except Exception:
            pass
    try:
        import pandas as pd
        for pf in sorted(hist_dir.glob("*.parquet")):
            df = pd.read_parquet(pf)
            if "player_id" not in df.columns:
                continue
            nc = next((c for c in ("player_name", "player", "name") if c in df.columns), None)
            cc = next((c for c in ("club", "team", "team_name") if c in df.columns), None)
            if not nc:
                continue
            for _, row in df.iterrows():
                p_id = str(row.get("player_id") or "").strip()
                p_nm = str(row.get(nc) or "").strip()
                cl = str(row.get(cc) or "").strip() if cc else ""
                if p_id and p_nm and p_id != "nan":
                    nm0, cl0 = real_names.get(p_id, (p_nm, set()))
                    if len(p_nm) > len(nm0):
                        nm0 = p_nm
                    if cl and cl != "nan":
                        cl0.add(cl)
                    real_names[p_id] = (nm0, cl0)
    except Exception:
        pass

missed_pids = [pid for pid, c in sorted(cache.items()) if c.get("status") == "MISS" and pid in by_canon and pid not in {"luis-su-rez", "luis-su-rez-1", "luis-su-rez-2"}]
retried_ok = 0
print(f"  Retrying {len(missed_pids)} previously missed modern player(s) with recovered real names:")
for pid in missed_pids:
    rn, clubs = real_names.get(pid, ("", set()))
    if not rn:
        continue
    # Skip clearly truncated slug retries only if no full name recovered
    qs = [f"{rn} {sorted(clubs)[0]}"] if clubs else []
    qs.append(rn)
    ascii_rn = norm_key(rn)
    if ascii_rn != norm_key(qs[-1]):
        qs.append(ascii_rn)
    d_found = False
    for q in qs:
        d = search_365(q)
        time.sleep(0.1)
        for a in (d or {}).get("athletes") or []:
            if a.get("sportId") is not None and a.get("sportId") != 1:
                continue
            an = norm_key(str(a.get("name") or ""))
            en = norm_key(rn)
            et = en.split()
            at = an.split()
            if not et or not at:
                continue
            # Exact or strong first+last match
            if an != en and not (len(et) >= 2 and et[-1] in at and et[0][:3] in [t[:3] for t in at]):
                continue
            raw_img, _ = download_365_athlete(int(a["id"]), a.get("imageVersion"))
            if not raw_img:
                continue
            dest = PLAYERS_DIR / pid / "studio_365.jpg"
            ok, info = render_studio_white_square(raw_img, dest, require_studio=True)
            if ok:
                u = f"/players/{pid}/studio_365.jpg"
                by_canon[pid] = u
                for sk, sinfo in list(by_season.items()):
                    if sk.split("::", 1)[0] == pid and sinfo.get("era") != "vintage" and int(sinfo.get("year") or 9999) >= 1995:
                        by_season[sk] = {**sinfo, "url": u, "tier": "studio_365"}
                cache[pid] = {"status": "OK", "id": int(a["id"]), "url": u, "club": a.get("clubName") or ""}
                print(f"    [RECOVERED] {pid:26s} ({rn}) -> id={a['id']} ({a.get('clubName')}) | {info}")
                retried_ok += 1
                d_found = True
                break
        if d_found:
            break
print(f"  Recovered {retried_ok}/{len(missed_pids)} missed modern players from 365Scores")

# Strict integrity checks before saving manifest.json!
bad_dicts = [k for k, v in by_season.items() if not isinstance(v, dict) or "url" not in v]
assert not bad_dicts, f"Schema error in by_player_season: {bad_dicts[:5]}"
missing_disk = [
    u for u in list(by_canon.values()) + [v.get("url", "") for v in by_season.values()]
    if isinstance(u, str) and u.startswith("/players/") and not (PUB / u.lstrip("/")).exists()
]
print(f"  Missing disk files referenced by manifest.json: {len(missing_disk)}")

MANIFEST_PATH.write_text(
    json.dumps({"by_player_season": dict(sorted(by_season.items())), "by_player_canonical": dict(sorted(by_canon.items()))}, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8", newline="\n",
)
CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

# =============================================================================
# [5/6] Deep Audit: Archive, Arena, Live Twins, Research, Report, World & Cups
# =============================================================================
print("\n=== [5/6] Full code audit (contrast, keys, badges, raw floats) ===")
AUDIT_TARGETS = []
for rel in (
    "src/app/archive",
    "src/app/arena",
    "src/app/simulation/live",
    "src/app/research",
    "src/app/report",
    "src/app/international",
    "src/components/ArenaDesk.tsx",
    "src/components/SeasonLeaderboardCard.tsx",
    "src/components/PlayerPortrait.tsx",
):
    p = FE / rel
    if p.is_file():
        AUDIT_TARGETS.append(p)
    elif p.is_dir():
        AUDIT_TARGETS.extend(sorted(p.rglob("*.ts*")))

contrast_rx = re.compile(r"\b(?:text-black|text-white|text-zinc-[89]00|text-slate-[89]00|text-gray-[89]00|text-neutral-[89]00|bg-white\b|bg-black\b|bg-zinc-[89]00|bg-slate-[89]00|text-\[#|bg-\[#)")
float_rx = re.compile(r"\$\{[^}]*alpha[^}]*\}|\{[^}]*\.alpha\}")
dup_key_rx = re.compile(r"key=\{([^}]+)\}")

report_lines: list[str] = []
for f in AUDIT_TARGETS:
    rel = f.relative_to(ROOT).as_posix()
    lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
    hits_c, hits_k, hits_h, hits_b = [], [], [], []
    uses_club_badge = "CLUB_BADGE_MAP" in "\n".join(lines)
    uses_nation_badge = "NATION_BADGE_MAP" in "\n".join(lines)
    for i, ln in enumerate(lines, 1):
        if contrast_rx.search(ln) and "bg-accent" not in ln and "bg-emerald" not in ln:
            hits_c.append(f"  L{i:4d}: {ln.strip()[:145]}")
        if ("Table ·" in ln or "Top scorers" in ln or "Full Standings" in ln) and ("<h" in ln or "className" in ln):
            hits_h.append(f"  L{i:4d}: {ln.strip()[:145]}")
        km = dup_key_rx.search(ln)
        if km:
            kexpr = km.group(1)
            # Flag potentially non-unique keys (no idx/i and uses alpha/team/name/slug alone or paired with alpha)
            if "idx" not in kexpr and "alpha" in kexpr:
                hits_k.append(f"  L{i:4d}: key={{{kexpr[:100]}}}")
        if float_rx.search(ln):
            hits_k.append(f"  L{i:4d} [raw float?]: {ln.strip()[:130]}")
    if hits_c or hits_k or hits_h or not uses_club_badge:
        report_lines.append(f"\nFILE: {rel} | CLUB_BADGE={uses_club_badge} | NATION_BADGE={uses_nation_badge}")
        for h in hits_h[:8]:
            report_lines.append("  [HEADING] " + h)
        for k in hits_k[:8]:
            report_lines.append("  [KEY/FLT] " + k)
        for c in hits_c[:16]:
            report_lines.append("  [THEME]   " + c)

AUDIT_OUT.parent.mkdir(parents=True, exist_ok=True)
AUDIT_OUT.write_text("\n".join(report_lines) + "\n", encoding="utf-8", newline="\n")
print(f"  [OK] Full audit saved to {AUDIT_OUT.relative_to(ROOT).as_posix()} ({len(report_lines)} lines)")
for ln in report_lines[:65]:
    print(ln)

# =============================================================================
# [6/6] TypeScript verification (auto-revert TS/TSX on failure)
# =============================================================================
print("\n=== [6/6] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting modified TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1200])
        for p, orig_txt in backups.items():
            p.write_text(orig_txt, encoding="utf-8")
else:
    print("  [WARN] npx not found")