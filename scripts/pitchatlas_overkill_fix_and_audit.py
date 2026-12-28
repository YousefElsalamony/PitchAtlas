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
AUDIT_OUT = ROOT / "artifacts" / "frontend_deep_audit.txt"

UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
UA_WIKI = "PitchAtlasLocalSync/1.2 (https://github.com/YousefElsalamony/PitchAtlas; local-dev) Python-urllib/3.12"

backups: dict[Path, str] = {}
def backup(p: Path) -> None:
    if p.exists() and p not in backups:
        backups[p] = p.read_text(encoding="utf-8")
        bak = p.with_suffix(p.suffix + ".pre_overkill.bak")
        if not bak.exists():
            shutil.copy2(p, bak)

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def slugify(s: str) -> str:
    return norm_key(s).replace(" ", "-")

def http_get(url: str, ua: str = UA_BROWSER, timeout: int = 10, accept: str = "*/*", retries: int = 2) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(0.6 * (attempt + 1))
    raise last_err if last_err else RuntimeError("http_get failed")

def http_json(url: str, ua: str = UA_BROWSER, timeout: int = 10, retries: int = 2) -> dict:
    raw = http_get(url, ua=ua, timeout=timeout, accept="application/json", retries=retries)
    return json.loads(raw.decode("utf-8", errors="replace"))

def search_365(query: str) -> dict | None:
    u = (
        "https://webws.365scores.com/web/search/?appTypeId=5&langId=1"
        "&timezoneName=Africa/Cairo&userCountryId=21&query="
        + urllib.parse.quote(query)
    )
    try:
        return http_json(u, ua=UA_BROWSER, timeout=9, retries=1)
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
            raw = http_get(u, ua=UA_BROWSER, timeout=8, accept="image/png,image/*", retries=1)
            if len(raw) > 1500:
                return raw, u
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

def save_portrait_rgb(raw: bytes, dest: Path) -> tuple[bool, str]:
    try:
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            if w < 100 or h < 100:
                return False, f"tiny {w}x{h}"
            if w / max(1, h) > 1.8 or h / max(1, w) > 2.2:
                return False, f"bad aspect {w}x{h}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            im.convert("RGB").save(dest, format="JPEG", quality=92, optimize=True)
            return True, f"{w}x{h} ({dest.stat().st_size:,} B)"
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
# [1/7] Repair World Cup Finals `score` & host formatting in JSON
# =============================================================================
print("=== [1/7] Repairing World Cup Final scores in world_football_encyclopedia.json ===")
WC_SCORES: dict[int, str] = {
    1930: "4–2",
    1934: "2–1 (a.e.t.)",
    1938: "4–2",
    1950: "2–1 (final round)",
    1954: "3–2",
    1958: "5–2",
    1962: "3–1",
    1966: "4–2 (a.e.t.)",
    1970: "4–1",
    1974: "2–1",
    1978: "3–1 (a.e.t.)",
    1982: "3–1",
    1986: "3–2",
    1990: "1–0",
    1994: "0–0 (3–2 pen.)",
    1998: "3–0",
    2002: "2–0",
    2006: "1–1 (5–3 pen.)",
    2010: "1–0 (a.e.t.)",
    2014: "1–0 (a.e.t.)",
    2018: "4–2",
    2022: "3–3 (4–2 pen.)",
}

enc_path = DATA_DIR / "world_football_encyclopedia.json"
enc = json.loads(enc_path.read_text(encoding="utf-8"))
tournaments = (enc.get("world_cup") or {}).get("tournaments") or []
wc_fixed = 0
for w in tournaments:
    yr = int(w.get("year") or 0)
    old_score = str(w.get("score") or "")
    old_host = str(w.get("host") or "")
    if old_host.strip() == "South Korea Japan":
        w["host"] = "South Korea / Japan"
        wc_fixed += 1
    has_digit_score = bool(re.search(r"\d+\s*[–-]\s*\d+", old_score))
    if (not has_digit_score or norm_key(old_score) == norm_key(str(w.get("winner") or ""))) and yr in WC_SCORES:
        print(f"  [FIX WC {yr}] score {old_score!r} -> {WC_SCORES[yr]!r} ({w.get('winner')} vs {w.get('runner_up')})")
        w["score"] = WC_SCORES[yr]
        wc_fixed += 1
if wc_fixed:
    backup(enc_path)
    enc_path.write_text(json.dumps(enc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"  [OK] Repaired {wc_fixed} field(s) across {len(tournaments)} World Cup tournaments")
else:
    print("  [SKIP] All World Cup final scores already valid")

# =============================================================================
# [2/7] Fetch the 11 missing non-FIFA / territory flags
# =============================================================================
print("\n=== [2/7] Fetching 11 missing non-FIFA / island / territory flags ===")
bm_path = SRC / "lib" / "badgeManifest.ts"
bm_txt = bm_path.read_text(encoding="utf-8")
m_nat = re.search(r"export const NATION_BADGE_MAP: Record<string, string> = (\{[\s\S]*?\});", bm_txt)
nation_map: dict[str, str] = json.loads(m_nat.group(1)) if m_nat else {}

FLAGCDN_EXTRA = {
    "Isle of Man": "im",
    "Jersey": "je",
    "Réunion": "re",
}
WIKI_FLAG_EXTRA = {
    "Isle of Wight": "File:Flag of the Isle of Wight.svg",
    "Menorca": "File:Flag of Menorca.svg",
    "Northern Cyprus": "File:Flag of the Turkish Republic of Northern Cyprus.svg",
    "Padania": "File:Flag of Padania.svg",
    "Shetland": "File:Flag of Shetland.svg",
    "Székely Land": "File:Flag of Szekely Land.svg",
    "Tamil Eelam": "File:Flag of Tamil Eelam.svg",
    "Ynys Môn": "File:Flag of Anglesey.svg",
}

nat_added = 0
for nat, iso in FLAGCDN_EXTRA.items():
    sl = slugify(nat)
    dest = NATIONS_DIR / f"{sl}.png"
    try:
        raw = http_get(f"https://flagcdn.com/w80/{iso}.png", ua=UA_BROWSER, timeout=8, accept="image/png")
        ok, info = save_png_checked(raw, dest)
        if ok:
            nation_map[norm_key(nat)] = f"/badges/nations/{sl}.png"
            nat_added += 1
            print(f"  [FLAGCDN] {nat:18s} -> {info}")
    except Exception as e:
        print(f"  [ERR]     {nat:18s}: {e}")

for nat, wfile in WIKI_FLAG_EXTRA.items():
    sl = slugify(nat)
    dest = NATIONS_DIR / f"{sl}.png"
    if dest.exists() and dest.stat().st_size > 400:
        nation_map[norm_key(nat)] = f"/badges/nations/{sl}.png"
        continue
    try:
        ii_u = (
            "https://commons.wikimedia.org/w/api.php?action=query&titles="
            + urllib.parse.quote(wfile)
            + "&prop=imageinfo&iiprop=url&iiurlwidth=120&format=json"
        )
        ii = http_json(ii_u, ua=UA_WIKI, timeout=10, retries=2)
        time.sleep(0.75)
        thumb = None
        for pg_obj in ((ii.get("query") or {}).get("pages") or {}).values():
            infos = pg_obj.get("imageinfo") or []
            if infos:
                thumb = infos[0].get("thumburl") or infos[0].get("url")
                break
        if thumb and ".svg" not in thumb.lower().split("?")[0].split(".")[-1]:
            raw = http_get(thumb, ua=UA_WIKI, timeout=10, accept="image/*")
            ok, info = save_png_checked(raw, dest)
            if ok:
                nation_map[norm_key(nat)] = f"/badges/nations/{sl}.png"
                nat_added += 1
                print(f"  [COMMONS] {nat:18s} -> {info}")
            else:
                print(f"  [BAD]     {nat:18s}: {info}")
        else:
            print(f"  [MISS]    {nat:18s}: no PNG thumb for {wfile}")
    except Exception as e:
        print(f"  [ERR]     {nat:18s}: {e}")

if nat_added:
    backup(bm_path)
    bm_clean = re.sub(r"\n*export const NATION_BADGE_MAP: Record<string, string> = \{[\s\S]*?\};\s*", "\n", bm_txt).rstrip() + "\n"
    bm_new = (
        bm_clean
        + "\nexport const NATION_BADGE_MAP: Record<string, string> = "
        + json.dumps(dict(sorted(nation_map.items())), indent=2, ensure_ascii=False)
        + ";\n"
    )
    bm_path.write_text(bm_new, encoding="utf-8", newline="\n")
    print(f"  [OK] Updated NATION_BADGE_MAP ({len(nation_map)} keys)")

# =============================================================================
# [3/7] Wire NATION_BADGE_MAP into international/page.tsx
# =============================================================================
print("\n=== [3/7] Wiring NATION_BADGE_MAP into frontend/src/app/international/page.tsx ===")
ip = SRC / "app" / "international" / "page.tsx"
ip_orig = ip.read_text(encoding="utf-8")
ip_new = ip_orig
ip_edits = 0

if "NATION_BADGE_MAP" not in ip_new:
    ip_new = ip_new.replace(
        'import { CLUB_BADGE_MAP as CLUB_BADGE_MAP } from "@/lib/badgeManifest";',
        'import { CLUB_BADGE_MAP, NATION_BADGE_MAP } from "@/lib/badgeManifest";',
        1,
    )
    ip_new = ip_new.replace(
        'import { CLUB_BADGE_MAP } from "@/lib/badgeManifest";',
        'import { CLUB_BADGE_MAP, NATION_BADGE_MAP } from "@/lib/badgeManifest";',
        1,
    )

# 1) All-Time World Cup Champions row
old_champ = """                      <span className="mr-2 font-mono text-xs text-text-muted">{i + 1}.</span>
                      <span className="font-semibold text-text-primary">{n.nation}</span>"""
new_champ = """                      <div className="flex items-center gap-2">
                        <span className="w-4 shrink-0 font-mono text-xs text-text-muted">{i + 1}.</span>
                        {NATION_BADGE_MAP[normalizeKey(n.nation)] && (
                          <img
                            src={NATION_BADGE_MAP[normalizeKey(n.nation)]}
                            alt={n.nation}
                            loading="lazy"
                            className="h-4 w-5 shrink-0 object-contain"
                          />
                        )}
                        <span className="font-semibold text-text-primary">{n.nation}</span>
                      </div>"""
if old_champ in ip_new:
    ip_new = ip_new.replace(old_champ, new_champ, 1)
    ip_edits += 1

# 2) Every FIFA World Cup Final (winner + runner_up)
old_wc_row = """                        <td className="px-3 py-2 font-semibold text-text-primary">{w.winner}</td>
                        <td className="num px-3 py-2 font-mono text-text-secondary">{w.score || "—"}</td>
                        <td className="px-3 py-2 text-text-secondary">{w.runner_up || "—"}</td>"""
new_wc_row = """                        <td className="px-3 py-2 font-semibold text-text-primary">
                          <span className="inline-flex items-center gap-1.5">
                            {NATION_BADGE_MAP[normalizeKey(w.winner)] && (
                              <img src={NATION_BADGE_MAP[normalizeKey(w.winner)]} alt={w.winner} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />
                            )}
                            <span>{w.winner}</span>
                          </span>
                        </td>
                        <td className="num px-3 py-2 font-mono text-text-secondary">{w.score || "—"}</td>
                        <td className="px-3 py-2 text-text-secondary">
                          {w.runner_up ? (
                            <span className="inline-flex items-center gap-1.5">
                              {NATION_BADGE_MAP[normalizeKey(w.runner_up)] && (
                                <img src={NATION_BADGE_MAP[normalizeKey(w.runner_up)]} alt={w.runner_up} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />
                              )}
                              <span>{w.runner_up}</span>
                            </span>
                          ) : "—"}
                        </td>"""
if old_wc_row in ip_new:
    ip_new = ip_new.replace(old_wc_row, new_wc_row, 1)
    ip_edits += 1

# 3) FIFA Ranking vs PitchAtlas Elo (`{f.nation}`)
fifa_td_rx = re.compile(r'(<td[^>]*>)\s*\{f\.nation\}\s*(</td>)')
if fifa_td_rx.search(ip_new):
    ip_new, n_sub = fifa_td_rx.subn(
        r'\1<span className="inline-flex items-center gap-2">{NATION_BADGE_MAP[normalizeKey(f.nation)] && (<img src={NATION_BADGE_MAP[normalizeKey(f.nation)]} alt={f.nation} loading="lazy" className="h-4 w-5 shrink-0 object-contain" />)}<span>{f.nation}</span></span>\2',
        ip_new,
        count=1,
    )
    ip_edits += n_sub
else:
    print("  [INFO] FIFA table {f.nation} cell wasn't bare <td>{f.nation}</td>; printing lines 602-624:")
    ipl = ip_new.splitlines()
    for i in range(601, min(len(ipl), 624)):
        print(f"    {i+1:3d}: {ipl[i][:145]}")

if ip_new != ip_orig:
    backup(ip)
    ip.write_text(ip_new, encoding="utf-8", newline="\n")
    print(f"  [OK] Wired NATION_BADGE_MAP in international/page.tsx ({ip_edits} section(s))")
else:
    print("  [SKIP] international/page.tsx unchanged")

# =============================================================================
# [4/7] Archive + SeasonLeaderboardCard: Light/Dark semantic tokens + Club Badges
# =============================================================================
print("\n=== [4/7] Fixing Archive & SeasonLeaderboardCard Light/Dark theme + Club Badges ===")

def convert_dark_hex_to_tokens(txt: str) -> tuple[str, int]:
    repls = [
        (r"\bbg-\[#0b0b0b\]", "bg-canvas"),
        (r"\bbg-\[#(?:141414|151515|161616|171717|181818)\]", "bg-surface"),
        (r"\bbg-\[#(?:111111|121212|131313|1a1a1a|1c1c1c|1e1e1e|202020|222222|242424|262626|2a2a2a)\]", "bg-subtle"),
        (r"\bhover:bg-\[#(?:1c1c1c|202020|222222|242424|2a2a2a)\]", "hover:bg-subtle"),
        (r"\bborder-\[#(?:232323|242424|252525|262626|282828|2a2a2a|2c2c2c|2e2e2e|303030|333333|333|383838|3a3a3a|404040)\]", "border-border-subtle"),
        (r"\bhover:border-neutral-[45]00\b", "hover:border-border-strong"),
        (r"\bhover:border-white\b", "hover:border-text-primary"),
        (r"\bfocus:border-white\b", "focus:border-text-primary"),
        (r"\bbg-white text-black\b", "bg-text-primary text-text-inverse"),
        (r"\btext-neutral-[123]00\b", "text-text-secondary"),
        (r"\btext-neutral-[456]00\b", "text-text-muted"),
        (r"\bshadow-2xl\b", "shadow-sm"),
    ]
    total = 0
    for pat, rep in repls:
        txt, n = re.subn(pat, rep, txt)
        total += n
    # Replace text-white -> text-text-primary line-by-line ONLY when line doesn't style a bright colored pill
    lines = txt.splitlines()
    for i, ln in enumerate(lines):
        if "text-white" in ln and not re.search(r"bg-(?:emerald|green|accent|teal|sky|blue|rose|red|amber|indigo|purple|orange)", ln):
            lines[i] = ln.replace("text-white", "text-text-primary")
            total += 1
    return "\n".join(lines) + "\n", total

CLUB_NORM_HELPER = """
function normalizeClubBadgeKey(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\\u0300-\\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9\\s]/g, " ")
    .replace(/\\s+/g, " ")
    .trim();
}
function lookupClubBadge(name?: string | null): string | null {
  if (!name) return null;
  const k = normalizeClubBadgeKey(name);
  return (
    CLUB_BADGE_MAP[k] ??
    CLUB_BADGE_MAP[k.replace(/\\b(fc|sc|cf|ac|afc|club)\\b/g, "").replace(/\\s+/g, " ").trim()] ??
    null
  );
}
"""

# 4A) archive/page.tsx
ap = SRC / "app" / "archive" / "page.tsx"
if ap.exists():
    ap_orig = ap.read_text(encoding="utf-8")
    ap_new, n_tok = convert_dark_hex_to_tokens(ap_orig)
    if "/* eslint-disable @next/next/no-img-element */" not in ap_new:
        ap_new = ap_new.replace('"use client";\n', '"use client";\n/* eslint-disable @next/next/no-img-element */\n', 1)
    if "CLUB_BADGE_MAP" not in ap_new:
        ap_new = ap_new.replace(
            'import { SeasonLeaderboardCard }',
            'import { CLUB_BADGE_MAP } from "@/lib/badgeManifest";\nimport { SeasonLeaderboardCard }',
            1,
        )
        # Insert helper after imports block
        first_fn = re.search(r"\n(?:export\s+)?(?:default\s+)?function\s+", ap_new)
        if first_fn:
            ap_new = ap_new[:first_fn.start()] + "\n" + CLUB_NORM_HELPER + ap_new[first_fn.start():]
    # Wire club badge in standings row (`r.club_name`)
    old_td = '<td className="px-3 py-2.5 font-sans text-[13.5px] font-medium text-text-primary">{r.club_name}</td>'
    new_td = (
        '<td className="px-3 py-2.5 font-sans text-[13.5px] font-medium text-text-primary">'
        '<span className="inline-flex items-center gap-2">'
        '{lookupClubBadge(r.club_name) && (<img src={lookupClubBadge(r.club_name)!} alt={r.club_name} loading="lazy" className="h-4 w-4 shrink-0 object-contain" />)}'
        '<span>{r.club_name}</span></span></td>'
    )
    badged = False
    if old_td in ap_new:
        ap_new = ap_new.replace(old_td, new_td, 1)
        badged = True
    backup(ap)
    ap.write_text(ap_new, encoding="utf-8", newline="\n")
    print(f"  [OK] archive/page.tsx: converted {n_tok} dark-hex/contrast token(s) | standings club badge wired={badged}")

# 4B) SeasonLeaderboardCard.tsx
slc = SRC / "components" / "SeasonLeaderboardCard.tsx"
if slc.exists():
    slc_orig = slc.read_text(encoding="utf-8")
    slc_new, n_tok_s = convert_dark_hex_to_tokens(slc_orig)
    # Remove unused internal duplicate badge lookup if it has a fallback monochrome dot — print lines 158-200 so we see club badge field clearly
    slc_lines = slc_new.splitlines()
    print(f"  [OK] SeasonLeaderboardCard.tsx: converted {n_tok_s} dark-hex/contrast token(s)")
    print("  SeasonLeaderboardCard.tsx lines 162-198:")
    for i in range(161, min(len(slc_lines), 198)):
        print(f"    {i+1:3d}: {slc_lines[i][:145]}")
    backup(slc)
    slc.write_text(slc_new, encoding="utf-8", newline="\n")

# =============================================================================
# [5/7] Multi-Source Player Audit + Repairs (365Scores -> ESPN -> TheSportsDB -> Wiki)
# =============================================================================
print("\n=== [5/7] Multi-source player portrait repair & wrong-club namesake audit ===")
manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
by_canon: dict[str, str] = manifest.get("by_player_canonical") or {}
by_season: dict[str, dict] = manifest.get("by_player_season") or {}
cache: dict[str, dict] = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}

def set_player_url(pid: str, url: str, tier: str, club: str = "", src_id: int | str = "") -> None:
    by_canon[pid] = url
    for sk, sinfo in list(by_season.items()):
        if sk.split("::", 1)[0] == pid and sinfo.get("era") != "vintage" and int(sinfo.get("year") or 9999) >= 1995:
            by_season[sk] = {**sinfo, "url": url, "tier": tier}
    cache[pid] = {"status": "OK", "id": src_id, "url": url, "club": club, "source": tier}

def espn_headshot(name: str, expected_clubs: set[str] | None = None) -> tuple[bytes | None, str]:
    try:
        u = "https://site.api.espn.com/apis/common/v3/search?query=" + urllib.parse.quote(name) + "&type=player&sport=soccer&limit=6"
        d = http_json(u, ua=UA_BROWSER, timeout=9, retries=1)
        time.sleep(0.15)
        surname = norm_key(name).split()[-1]
        for it in d.get("items") or []:
            dn = norm_key(str(it.get("displayName") or ""))
            if surname not in dn:
                continue
            eid = str(it.get("id") or "").strip()
            if not eid.isdigit():
                continue
            h_url = f"https://a.espncdn.com/i/headshots/soccer/players/full/{eid}.png"
            try:
                raw = http_get(h_url, ua=UA_BROWSER, timeout=8, accept="image/png,image/*", retries=1)
                if len(raw) > 2500:
                    return raw, f"ESPN id={eid} ({it.get('displayName')})"
            except Exception:
                continue
    except Exception as e:
        return None, f"ESPN err: {e}"
    return None, "ESPN no cutout"

def tsdb_headshot(name: str, must_surname: bool = True) -> tuple[bytes | None, str]:
    try:
        u = "https://www.thesportsdb.com/api/v1/json/3/searchplayers.php?p=" + urllib.parse.quote(name)
        d = http_json(u, ua=UA_BROWSER, timeout=9, retries=1)
        time.sleep(0.25)
        surname = norm_key(name).split()[-1]
        for pl in d.get("player") or []:
            if str(pl.get("strSport") or "").lower() != "soccer":
                continue
            pn = norm_key(str(pl.get("strPlayer") or ""))
            if must_surname and surname not in pn:
                continue
            img_u = str(pl.get("strCutout") or pl.get("strThumb") or "").strip()
            if img_u.startswith("http"):
                raw = http_get(img_u, ua=UA_BROWSER, timeout=9, accept="image/*", retries=1)
                if len(raw) > 2500:
                    kind = "cutout" if pl.get("strCutout") else "thumb"
                    return raw, f"TheSportsDB {kind} ({pl.get('strPlayer')} / {pl.get('strTeam')})"
    except Exception as e:
        return None, f"TSDB err: {e}"
    return None, "TSDB no image"

def wiki_commons_portrait(title: str) -> tuple[bytes | None, str]:
    try:
        u = (
            "https://en.wikipedia.org/w/api.php?action=query&titles="
            + urllib.parse.quote(title)
            + "&prop=pageimages&piprop=thumbnail&pithumbsize=360&redirects=1&format=json"
        )
        d = http_json(u, ua=UA_WIKI, timeout=12, retries=2)
        time.sleep(0.85)
        for pg in ((d.get("query") or {}).get("pages") or {}).values():
            src = ((pg.get("thumbnail") or {}).get("source") or "").strip()
            if src:
                raw = http_get(src, ua=UA_WIKI, timeout=12, accept="image/*", retries=2)
                return raw, f"Wiki ({pg.get('title')})"
        return None, f"Wiki no thumbnail for {title!r}"
    except Exception as e:
        return None, f"Wiki err: {e}"

# 5A) Fix RODRI (Man City / Ballon d'Or 2024) — check 365Scores "Rodrigo" & Man City squad + ESPN + TSDB!
rodri_fixed = False
for rq in ("Rodrigo Hernandez", "Rodri Manchester City", "Rodrigo Manchester City", "Rodri"):
    d = search_365(rq)
    time.sleep(0.15)
    for a in (d or {}).get("athletes") or []:
        if a.get("sportId") != 1:
            continue
        cl = norm_key(str(a.get("clubName") or ""))
        if "manchester city" in cl or "man city" in cl:
            raw, _ = download_365_athlete(int(a["id"]), a.get("imageVersion"))
            if raw:
                ok, info = render_studio_white_square(raw, PLAYERS_DIR / "rodri" / "studio_365.jpg")
                if ok:
                    set_player_url("rodri", "/players/rodri/studio_365.jpg", "studio_365", a.get("clubName") or "", int(a["id"]))
                    print(f"  [FIXED RODRI 365] id={a['id']} {a.get('name')} ({a.get('clubName')}) | {info}")
                    rodri_fixed = True
                    break
    if rodri_fixed:
        break

if not rodri_fixed:
    raw, src_lbl = espn_headshot("Rodri Hernandez")
    if not raw:
        raw, src_lbl = tsdb_headshot("Rodri")
    if raw:
        ok, info = render_studio_white_square(raw, PLAYERS_DIR / "rodri" / "studio_365.jpg", require_studio=False)
        if ok:
            set_player_url("rodri", "/players/rodri/studio_365.jpg", "studio_espn_tsdb", "Manchester City", src_lbl)
            print(f"  [FIXED RODRI ALT] {src_lbl} | {info}")
            rodri_fixed = True
if not rodri_fixed:
    # NEVER leave Al Arabi Doha namesake rendering as Ballon d'Or 2024 Rodri!
    print("  [UNLINK RODRI] Could not verify Man City Rodri; removing wrong Al Arabi Doha studio_365.jpg reference!")
    by_canon["rodri"] = ""
    for sk, sinfo in list(by_season.items()):
        if sk.split("::", 1)[0] == "rodri":
            by_season[sk] = {**sinfo, "url": "", "tier": "unverified_removed"}

# 5B) Fix BRUNO DUARTE (unlink wrong UTC Peru!)
bd_fixed = False
for bq in ("Bruno Duarte Red Star", "Bruno Duarte Crvena Zvezda", "Bruno Duarte"):
    d = search_365(bq)
    time.sleep(0.15)
    for a in (d or {}).get("athletes") or []:
        if a.get("sportId") != 1:
            continue
        cl = norm_key(str(a.get("clubName") or ""))
        if any(k in cl for k in ("red star", "crvena", "zvezda", "farense", "vitoria", "guimaraes")):
            raw, _ = download_365_athlete(int(a["id"]), a.get("imageVersion"))
            if raw:
                ok, info = render_studio_white_square(raw, PLAYERS_DIR / "bruno-duarte" / "studio_365.jpg")
                if ok:
                    set_player_url("bruno-duarte", "/players/bruno-duarte/studio_365.jpg", "studio_365", a.get("clubName") or "", int(a["id"]))
                    print(f"  [FIXED BRUNO DUARTE] id={a['id']} {a.get('name')} ({a.get('clubName')}) | {info}")
                    bd_fixed = True
                    break
    if bd_fixed:
        break
if not bd_fixed and (cache.get("bruno-duarte") or {}).get("club") == "UTC":
    print("  [UNLINK BRUNO DUARTE] Removing wrong UTC Peru match!")
    by_canon["bruno-duarte"] = ""
    for sk, sinfo in list(by_season.items()):
        if sk.split("::", 1)[0] == "bruno-duarte":
            by_season[sk] = {**sinfo, "url": "", "tier": "unverified_removed"}

# 5C) Verify David Villa (id=126276)
dv_d = search_365("David Villa")
dv_hits = [a for a in (dv_d or {}).get("athletes") or [] if "villa" in norm_key(str(a.get("name") or ""))]
print("  [DAVID VILLA AUDIT] 365Scores hits:", [(a.get("id"), a.get("name"), a.get("clubName"), a.get("imageVersion")) for a in dv_hits[:4]])

# 5D) Fix Albert Guðmundsson, Ronaldinho, Frank Lampard, Thierry Henry (TSDB cutout -> ESPN -> Wiki action=query)
TARGET_WATERFALL = [
    ("albert-gu-mundsson", "Albert Gudmundsson", "Albert Guðmundsson"),
    ("ronaldinho", "Ronaldinho", "Ronaldinho"),
    ("frank-lampard", "Frank Lampard", "Frank Lampard"),
    ("thierry-henry", "Thierry Henry", "Thierry Henry"),
]
for pid, qname, wtitle in TARGET_WATERFALL:
    if pid not in by_canon and not (PLAYERS_DIR / pid).exists():
        continue
    done = False
    raw, src_lbl = tsdb_headshot(qname, must_surname=(qname != "Ronaldinho"))
    if raw and "cutout" in src_lbl:
        ok, info = render_studio_white_square(raw, PLAYERS_DIR / pid / "studio_365.jpg", require_studio=False)
        if ok:
            set_player_url(pid, f"/players/{pid}/studio_365.jpg", "studio_tsdb_cutout", "", src_lbl)
            print(f"  [FIXED {pid}] {src_lbl} | {info}")
            done = True
    if not done:
        raw_e, src_e = espn_headshot(qname)
        if raw_e:
            ok, info = render_studio_white_square(raw_e, PLAYERS_DIR / pid / "studio_365.jpg", require_studio=False)
            if ok:
                set_player_url(pid, f"/players/{pid}/studio_365.jpg", "studio_espn", "", src_e)
                print(f"  [FIXED {pid}] {src_e} | {info}")
                done = True
    if not done and raw:
        ok, info = save_portrait_rgb(raw, PLAYERS_DIR / pid / "portrait_verified.jpg")
        if ok:
            set_player_url(pid, f"/players/{pid}/portrait_verified.jpg", "verified_tsdb_thumb", "", src_lbl)
            print(f"  [FIXED {pid}] {src_lbl} | {info}")
            done = True
    if not done:
        raw_w, src_w = wiki_commons_portrait(wtitle)
        if raw_w:
            ok, info = save_portrait_rgb(raw_w, PLAYERS_DIR / pid / "portrait_verified.jpg")
            if ok:
                set_player_url(pid, f"/players/{pid}/portrait_verified.jpg", "verified_wiki_portrait", "", src_w)
                print(f"  [FIXED {pid}] {src_w} | {info}")
                done = True
        else:
            print(f"  [MISS {pid}] TSDB={src_lbl} | WIKI={src_w}")

# 5E) Check _365_sync_cache.json for ANY suspicious empty/wrong-club matches (audit report!)
suspicious_cache = []
for pid, info in sorted(cache.items()):
    if info.get("status") == "OK":
        cl = str(info.get("club") or "")
        # Flag any entry with empty club or known small/unexpected club collision signals
        if cl == "" or cl in ("UTC", "Al Arabi Doha", "Atlas U23"):
            suspicious_cache.append((pid, info.get("id"), cl, info.get("url")))
print(f"  Suspicious cache entries needing eye-check ({len(suspicious_cache)}):")
for sc in suspicious_cache[:20]:
    print(f"    {sc}")

# Assert manifest integrity & save
bad_dicts = [k for k, v in by_season.items() if not isinstance(v, dict) or "url" not in v]
assert not bad_dicts, f"by_player_season schema error: {bad_dicts[:5]}"
MANIFEST_PATH.write_text(
    json.dumps({"by_player_season": dict(sorted(by_season.items())), "by_player_canonical": dict(sorted(by_canon.items()))}, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8", newline="\n",
)
CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print("  [OK] Saved manifest.json & _365_sync_cache.json (0 schema errors)")

# =============================================================================
# [6/7] Recursive deep audit of Archive, Arena, Live Twins, Research, Report + components
# =============================================================================
print("\n=== [6/7] Recursive audit across ALL pages + imported components ===")
entry_dirs = [
    SRC / "app" / "archive",
    SRC / "app" / "arena",
    SRC / "app" / "simulation" / "live",
    SRC / "app" / "research",
    SRC / "app" / "report",
    SRC / "app" / "international",
]
visited: set[Path] = set()
queue_files: list[Path] = []
for d in entry_dirs:
    if d.exists():
        queue_files.extend(sorted(d.rglob("*.ts*")))

import_rx = re.compile(r'from\s+["\'](@/[^"\']+)["\']')
while queue_files:
    f = queue_files.pop(0)
    if f in visited or not f.exists():
        continue
    visited.add(f)
    txt = f.read_text(encoding="utf-8", errors="ignore")
    for imp in import_rx.findall(txt):
        rel = imp[2:]  # strip @/
        for ext in (".tsx", ".ts", "/index.tsx", "/index.ts"):
            cand = SRC / (rel + ext)
            if cand.exists() and cand not in visited:
                queue_files.append(cand)
                break

hex_rx = re.compile(r"(?:bg|text|border)-\[#[0-9a-fA-F]{3,8}\]")
bw_rx = re.compile(r"\b(?:bg-black|text-black|bg-white|text-white)\b")
key_risk_rx = re.compile(r"key=\{([^}]+)\}")

audit_lines: list[str] = [f"Audited {len(visited)} source files recursively"]
for f in sorted(visited):
    rel = f.relative_to(ROOT).as_posix()
    lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
    f_issues = []
    for i, ln in enumerate(lines, 1):
        if hex_rx.search(ln):
            f_issues.append(f"  [HEX]   L{i:4d}: {ln.strip()[:130]}")
        elif bw_rx.search(ln) and "studio" not in ln and not re.search(r"bg-(?:emerald|green|accent|teal|sky|blue|rose|red|amber|indigo)", ln):
            f_issues.append(f"  [B/W]   L{i:4d}: {ln.strip()[:130]}")
        km = key_risk_rx.search(ln)
        if km and "idx" not in km.group(1) and "index" not in km.group(1) and "i" not in km.group(1).split("-") and "alpha" in km.group(1):
            f_issues.append(f"  [KEY]   L{i:4d}: {ln.strip()[:130]}")
        if re.search(r"TODO|FIXME|placeholder\s+data|lorem ipsum", ln, re.I):
            f_issues.append(f"  [TODO]  L{i:4d}: {ln.strip()[:130]}")
    if f_issues:
        audit_lines.append(f"\nFILE: {rel} ({len(f_issues)} item(s))")
        audit_lines.extend(f_issues[:12])

# Optional live API health check if FastAPI is running on :8000
api_checks = ["/history/summary", "/history/scorers/E0", "/history/awards/ballon-dor", "/arena/summary", "/simulation/live"]
live_api_status = []
for ep in api_checks:
    try:
        raw = http_get(f"http://127.0.0.1:8000{ep}", timeout=3, retries=0)
        live_api_status.append(f"  [200] {ep} ({len(raw):,} B)")
    except Exception as e:
        live_api_status.append(f"  [OFF/ERR] {ep} -> {e}")
audit_lines.append("\nLOCAL API CHECK (127.0.0.1:8000):")
audit_lines.extend(live_api_status)

AUDIT_OUT.write_text("\n".join(audit_lines) + "\n", encoding="utf-8", newline="\n")
print("\n".join(audit_lines[:80]))
if len(audit_lines) > 80:
    print(f"  ... ({len(audit_lines) - 80} more lines in artifacts/frontend_deep_audit.txt)")

# =============================================================================
# [7/7] TypeScript verification (auto-revert TS/TSX on failure)
# =============================================================================
print("\n=== [7/7] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting modified TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1400])
        for p, orig_txt in backups.items():
            if p.suffix in (".ts", ".tsx", ".css"):
                p.write_text(orig_txt, encoding="utf-8")
else:
    print("  [WARN] npx not found")