from __future__ import annotations
import argparse, html, io, json, re, time
from pathlib import Path
import requests
from PIL import Image, ImageOps

try:
    import cv2
    import numpy as np
    HAS_CV2 = True
    CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
except Exception:
    HAS_CV2 = False
    CASCADE = None

try:
    import duckdb
    HAS_DUCK = True
except ImportError:
    HAS_DUCK = False

HEADERS = {"User-Agent": "PitchAtlasPortraitAuditor/1.0 (local research app)"}
STAGE = Path("data/archive_v2/portraits_upgraded")
STAGE.mkdir(parents=True, exist_ok=True)
REPORT = Path("reports/portrait_upgrade_diff.html")

def clean_name(stem: str) -> str:
    s = re.sub(r"[-_]+", " ", stem)
    s = re.sub(r"\b(portrait|cutout|thumb|player|\d{2,})\b", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()

def load_tm_image_map() -> dict[str, str]:
    db = Path("data/archive_v2/transfermarkt-datasets.duckdb")
    if not (HAS_DUCK and db.exists()):
        return {}
    con = duckdb.connect(str(db), read_only=True)
    try:
        rows = con.execute("""
            SELECT LOWER(name), image_url
            FROM players
            WHERE image_url IS NOT NULL AND image_url != ''
            ORDER BY COALESCE(market_value_in_eur, 0) DESC
        """).fetchall()
    finally:
        con.close()
    mp = {}
    for nm, url in rows:
        mp.setdefault(nm.strip(), url)
    return mp

def fetch_thesportsdb(name: str) -> tuple[str | None, str]:
    # Free public key is '123' (old '3' returns HTTP 403)
    url = "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php"
    try:
        r = requests.get(url, params={"p": name}, headers=HEADERS, timeout=15)
        r.raise_for_status()
        players = r.json().get("player") or []
        for p in players:
            if "soccer" not in (p.get("strSport") or "").lower():
                continue
            for field, tag in (("strCutout", "TSDB_CUTOUT"), ("strRender", "TSDB_RENDER"), ("strThumb", "TSDB_THUMB")):
                val = p.get(field)
                if val and val.startswith("http"):
                    return val, tag
    except Exception:
        pass
    return None, ""

def fetch_wikidata_footballer(name: str) -> tuple[str | None, str]:
    sparql = f"""
    SELECT ?img WHERE {{
      ?p rdfs:label "{name.replace('"', '')}"@en ;
         wdt:P106 wd:Q937857 ;
         wdt:P18 ?img .
    }} LIMIT 1"""
    try:
        r = requests.get(
            "https://query.wikidata.org/sparql",
            params={"query": sparql, "format": "json"},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        binds = r.json()["results"]["bindings"]
        if binds:
            return binds[0]["img"]["value"] + "?width=600", "WIKIDATA_P18"
    except Exception:
        pass
    return None, ""

def fetch_wikipedia_image(name: str) -> tuple[str | None, str]:
    url = "https://en.wikipedia.org/w/api.php"
    try:
        sr = requests.get(url, params={
            "action": "query", "list": "search",
            "srsearch": f"{name} footballer", "srlimit": 2, "format": "json"
        }, headers=HEADERS, timeout=15)
        sr.raise_for_status()
        hits = sr.json().get("query", {}).get("search") or []
        for h in hits:
            title = h["title"]
            pr = requests.get(url, params={
                "action": "query", "titles": title, "prop": "pageimages",
                "piprop": "thumbnail", "pithumbsize": 600, "format": "json"
            }, headers=HEADERS, timeout=15)
            pages = pr.json().get("query", {}).get("pages", {})
            for pg in pages.values():
                src = (pg.get("thumbnail") or {}).get("source")
                if src:
                    return src, f"WIKI({title})"
    except Exception:
        pass
    return None, ""

def smart_square_png(raw: bytes, size: int = 512) -> bytes | None:
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
    if has_alpha:
        rgba = im.convert("RGBA")
        # Crop to visible bounding box, pad onto transparent square
        bbox = rgba.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        side = max(rgba.width, rgba.height)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(rgba, ((side - rgba.width) // 2, side - rgba.height))
        canvas = canvas.resize((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        canvas.save(out, "PNG", optimize=True)
        return out.getvalue()

    rgb = im.convert("RGB")
    w, h = rgb.size
    if w < 120 or h < 120:
        return None

    # Face-centered crop via OpenCV if installed, else top-weighted crop
    cx, cy, side = w // 2, int(h * 0.32), min(w, h)
    if HAS_CV2 and CASCADE is not None:
        gray = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2GRAY)
        faces = CASCADE.detectMultiScale(gray, 1.15, 5, minSize=(40, 40))
        if len(faces) > 0:
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            cx = fx + fw // 2
            cy = fy + int(fh * 0.55)
            side = min(max(int(max(fw, fh) * 2.2), min(w, h) // 2), min(w, h))

    x0 = max(0, min(w - side, cx - side // 2))
    y0 = max(0, min(h - side, cy - side // 2))
    cropped = rgb.crop((x0, y0, x0 + side, y0 + side)).resize((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    cropped.save(out, "WEBP", quality=92)
    return out.getvalue()

def download_best(name: str, tm_map: dict[str, str]):
    candidates = []
    # 1. Transfermarkt direct URL (if exact match)
    tm_url = tm_map.get(name.lower())
    if tm_url:
        candidates.append((tm_url, "TRANSFERMARKT"))
    # 2. TheSportsDB cutout / thumb
    u, tag = fetch_thesportsdb(name)
    if u:
        candidates.append((u, tag))
    # 3. Wikidata footballer P18
    u, tag = fetch_wikidata_footballer(name)
    if u:
        candidates.append((u, tag))
    # 4. Wikipedia pageimages
    u, tag = fetch_wikipedia_image(name)
    if u:
        candidates.append((u, tag))

    for url, tag in candidates:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200 or len(r.content) < 4000:
                continue
            processed = smart_square_png(r.content)
            if processed:
                ext = ".png" if processed[:4] == b"\x89PNG" else ".webp"
                return processed, ext, tag, url
        except Exception:
            continue
    return None, "", "MISS", ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", default="", help="Comma-separated names to force re-fetch (e.g. Neymar,Mbappe)")
    ap.add_argument("--all", action="store_true", help="Re-fetch every player in portrait_audit.json")
    ap.add_argument("--limit", type=int, default=60, help="Max players per run (polite rate limit)")
    args = ap.parse_args()

    audit_fp = Path("reports/portrait_audit.json")
    if not audit_fp.exists():
        raise SystemExit("Run scripts/audit_archive_and_portraits.py first!")
    audit = json.loads(audit_fp.read_text(encoding="utf-8"))
    tm_map = load_tm_image_map()
    print(f"[INFO] Loaded {len(tm_map):,} Transfermarkt player URLs · OpenCV face crop: {HAS_CV2}")

    targets = []
    if args.players:
        for nm in [x.strip() for x in args.players.split(",") if x.strip()]:
            match = next((r for r in audit if nm.lower() in r["name"].lower()), None)
            targets.append({"name": nm, "old_path": match["path"] if match else ""})
    else:
        pool = audit if args.all else [r for r in audit if r["flags"] or "neymar" in r["name"].lower()]
        targets = [{"name": clean_name(r["name"]), "old_path": r["path"]} for r in pool[: args.limit]]

    diffs = []
    for i, t in enumerate(targets, 1):
        nm = t["name"]
        blob, ext, tag, src_url = download_best(nm, tm_map)
        slug = re.sub(r"[^a-z0-9]+", "-", nm.lower()).strip("-")
        new_rel = ""
        if blob:
            dest = STAGE / f"{slug}{ext}"
            dest.write_bytes(blob)
            new_rel = dest.as_posix()
            print(f"[{i}/{len(targets)}] [OK]   {nm:28s} -> {tag} ({len(blob)/1024:.0f} KB)")
        else:
            print(f"[{i}/{len(targets)}] [MISS] {nm}")
        diffs.append((nm, t["old_path"], new_rel, tag, src_url))
        time.sleep(0.35)

    cards = []
    for nm, old_p, new_p, tag, src_url in diffs:
        old_img = f"<img src='../{html.escape(old_p)}'/>" if old_p else "<div class='none'>MISSING</div>"
        new_img = f"<img src='../{html.escape(new_p)}'/>" if new_p else "<div class='none'>MISS</div>"
        cards.append(
            f"<div class='row'><div class='lbl'><b>{html.escape(nm)}</b><span>{html.escape(tag)}</span></div>"
            f"<div class='pair'>{old_img}{new_img}</div></div>"
        )
    html_out = f"""<!doctype html><html><head><meta charset='utf-8'/><title>Portrait Upgrade Diff</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0b1016;color:#e6edf3;margin:20px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px}}
.row{{background:#141b24;border:1px solid #263140;border-radius:10px;padding:10px}}
.lbl{{display:flex;justify-content:space-between;font-size:12px;margin-bottom:8px}}
.lbl span{{color:#39d353}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:8px}}
img,.none{{width:100%;height:140px;object-fit:contain;border-radius:8px;background:#1f2833}}
.none{{display:flex;align-items:center;justify-content:center;color:#93a1b2;font-size:11px}}
</style></head><body><h1>OLD (left) vs NEW (right) — {len(diffs)} players</h1>
<div class='grid'>{"".join(cards)}</div></body></html>"""
    REPORT.write_text(html_out, encoding="utf-8")
    print(f"\n[OK] Review side-by-side -> {REPORT}")

if __name__ == "__main__":
    main()
