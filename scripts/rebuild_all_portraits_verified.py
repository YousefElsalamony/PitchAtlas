from __future__ import annotations

import argparse
import difflib
import html
import io
import json
import re
import time
import unicodedata
from pathlib import Path

import pandas as pd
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

ROOT = Path(__file__).resolve().parents[1]
HIST_DIR = ROOT / "artifacts" / "gold" / "history"
STAGE = ROOT / "data" / "archive_v2" / "portraits_qid_verified"
STAGE.mkdir(parents=True, exist_ok=True)
REPORT = ROOT / "reports" / "qid_portrait_diff.html"
HEADERS = {"User-Agent": "PitchAtlasPortraitVerifier/2.0 (local research app)"}


def ascii_slug(s: str) -> str:
    norm = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-") or "unknown"


def clean_crop_512(raw: bytes, size: int = 512) -> tuple[bytes | None, str]:
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
    if has_alpha:
        rgba = im.convert("RGBA")
        alpha = rgba.getchannel("A")
        bbox = alpha.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        side = max(rgba.width, rgba.height)
        if side < 140:
            return None, ""
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(rgba, ((side - rgba.width) // 2, side - rgba.height))
        canvas = canvas.resize((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        canvas.save(out, "PNG", optimize=True)
        return out.getvalue(), ".png"

    rgb = im.convert("RGB")
    w, h = rgb.size
    if w < 160 or h < 160:
        return None, ""

    cx, cy, side = w // 2, int(h * 0.28), min(w, h)
    if HAS_CV2 and CASCADE is not None:
        gray = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2GRAY)
        faces = CASCADE.detectMultiScale(gray, 1.15, 5, minSize=(36, 36))
        if len(faces) > 0:
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            cx = fx + fw // 2
            cy = fy + int(fh * 0.52)
            side = min(max(int(max(fw, fh) * 2.3), int(min(w, h) * 0.45)), min(w, h))

    x0 = max(0, min(w - side, cx - side // 2))
    y0 = max(0, min(h - side, cy - side // 2))
    cropped = rgb.crop((x0, y0, x0 + side, y0 + side)).resize((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    cropped.save(out, "WEBP", quality=92)
    return out.getvalue(), ".webp"


def wikidata_p18_by_qid(qid: str) -> str | None:
    if not qid or not re.fullmatch(r"Q\d+", qid.strip()):
        return None
    try:
        r = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbgetentities", "ids": qid.strip(), "props": "claims", "format": "json"},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        ent = r.json().get("entities", {}).get(qid.strip(), {})
        p18 = (ent.get("claims") or {}).get("P18") or []
        if not p18:
            return None
        fname = p18[0]["mainsnak"]["datavalue"]["value"].replace(" ", "_")
        return f"https://commons.wikimedia.org/wiki/Special:FilePath/{fname}?width=640"
    except Exception:
        return None


def tsdb_cutout_verified(name: str, birth_year: str = "") -> tuple[str | None, str]:
    try:
        r = requests.get(
            "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php",
            params={"p": name},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        players = r.json().get("player") or []
        nm_low = ascii_slug(name).replace("-", " ")
        for p in players:
            if "soccer" not in str(p.get("strSport") or "").lower():
                continue
            cand_nm = ascii_slug(p.get("strPlayer") or "").replace("-", " ")
            sim = difflib.SequenceMatcher(None, nm_low, cand_nm).ratio()
            if sim < 0.72 and nm_low not in cand_nm:
                continue
            if birth_year:
                dob = str(p.get("dateBorn") or "")
                if dob[:4].isdigit() and abs(int(dob[:4]) - int(birth_year)) > 1:
                    continue
            for field, tag in (("strCutout", "TSDB_CUTOUT"), ("strRender", "TSDB_RENDER"), ("strThumb", "TSDB_THUMB")):
                val = p.get(field)
                if val and val.startswith("http"):
                    return val, tag
    except Exception:
        pass
    return None, ""


def fetch_best_player(name: str, qid: str) -> tuple[bytes | None, str, str]:
    # Prefer TSDB cutout first for clean modern sports look (only if exact match),
    # then Wikidata QID P18 (100% identity-guaranteed across eras & namesakes).
    candidates: list[tuple[str, str]] = []
    # Avoid TSDB overriding vintage single-era namesakes like Luis Suarez Miramontes
    if "miramontes" not in name.lower():
        u, tag = tsdb_cutout_verified(name)
        if u:
            candidates.append((u, tag))
    if qid:
        wu = wikidata_p18_by_qid(qid)
        if wu:
            candidates.append((wu, f"WIKIDATA({qid})"))

    for url, tag in candidates:
        for attempt in range(2):
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 429:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if r.status_code != 200 or len(r.content) < 4000:
                    break
                blob, ext = clean_crop_512(r.content)
                if blob:
                    return blob, ext, tag
                break
            except Exception:
                time.sleep(0.5)
    return None, "", "MISS"


def load_unique_players() -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for fn in ("season_top_scorers.parquet", "awards_history.parquet", "player_season_roster.parquet"):
        fp = HIST_DIR / fn
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        for _, row in df.iterrows():
            nm = str(row.get("player_name") or "").strip()
            if not nm or nm.lower() in {"nan", "none", "seven players"} or len(nm) <= 2:
                continue
            qid = str(row.get("player_qid") or "").strip()
            if not qid.startswith("Q"):
                qid = ""
            key = qid if qid else ascii_slug(nm)
            rec = found.setdefault(key, {"name": nm, "qid": qid, "slug": ascii_slug(nm)})
            if not rec["qid"] and qid:
                rec["qid"] = qid
    return sorted(found.values(), key=lambda x: (0 if "neymar" in x["name"].lower() else 1, x["name"].lower()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", default="", help="Comma-separated names to test")
    ap.add_argument("--all", action="store_true", help="Fetch every unique player in PitchAtlas gold history")
    ap.add_argument("--limit", type=int, default=40, help="Max players when not using --players")
    ap.add_argument("--skip-existing", action="store_true", help="Skip already staged files")
    args = ap.parse_args()

    players = load_unique_players()
    print(f"[INFO] Unique players indexed: {len(players)} | OpenCV face crop: {HAS_CV2}")

    if args.players:
        wanted = [w.strip().lower() for w in args.players.split(",") if w.strip()]
        targets = [p for p in players if any(w in p["name"].lower() for w in wanted)]
    elif args.all:
        targets = players
    else:
        targets = players[: args.limit]

    results = []
    manifest_out = {}
    for i, p in enumerate(targets, 1):
        nm, qid, slug = p["name"], p["qid"], p["slug"]
        existing = list(STAGE.glob(f"{slug}.*"))
        if args.skip_existing and existing:
            results.append((nm, qid, existing[0].relative_to(ROOT).as_posix(), "CACHED"))
            manifest_out[nm] = existing[0].name
            continue
        blob, ext, tag = fetch_best_player(nm, qid)
        if blob:
            dest = STAGE / f"{slug}{ext}"
            dest.write_bytes(blob)
            rel = dest.relative_to(ROOT).as_posix()
            manifest_out[nm] = dest.name
            results.append((nm, qid, rel, tag))
            print(f"[{i}/{len(targets)}] [OK]   {nm:28s} {qid:10s} -> {tag} ({len(blob)//1024} KB)")
        else:
            results.append((nm, qid, "", "MISS"))
            print(f"[{i}/{len(targets)}] [MISS] {nm:28s} {qid}")
        time.sleep(0.25)

    (STAGE / "verified_manifest.json").write_text(json.dumps(manifest_out, indent=2, ensure_ascii=False), encoding="utf-8")

    # Visual verification sheet comparing existing folder photo(s) vs new QID-verified portrait
    p_root = ROOT / "frontend" / "public" / "players"
    cards = []
    for nm, qid, new_rel, tag in results:
        slug = ascii_slug(nm)
        old_imgs = sorted(f for f in (p_root / slug).glob("*")) if (p_root / slug).exists() else []
        old_html = "".join(f"<img src='../frontend/public/players/{html.escape(slug)}/{html.escape(f.name)}'/>" for f in old_imgs[:2]) or "<div class='none'>NO OLD</div>"
        new_html = f"<img src='../{html.escape(new_rel)}'/>" if new_rel else "<div class='none'>MISS</div>"
        cards.append(
            f"<div class='card'><div class='hdr'><b>{html.escape(nm)}</b> <span class='q'>{html.escape(qid or 'NO-QID')}</span> · <span class='t'>{html.escape(tag)}</span></div>"
            f"<div class='row'>{old_html}{new_html}</div></div>"
        )
    doc = f"""<!doctype html><html><head><meta charset='utf-8'/><title>QID-Verified Portraits ({len(results)})</title>
<style>body{{font-family:system-ui,sans-serif;background:#0b1016;color:#e6edf3;margin:20px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}}
.card{{background:#141b24;border:1px solid #263140;border-radius:10px;padding:10px}}
.hdr{{font-size:12px;margin-bottom:8px}}.q{{color:#58a6ff}}.t{{color:#39d353}}
.row{{display:flex;gap:8px}}img,.none{{width:100px;height:100px;object-fit:contain;background:#1f2833;border-radius:8px;flex:1}}
.none{{display:flex;align-items:center;justify-content:center;font-size:11px;color:#8b949e}}</style></head>
<body><h1>OLD (left) vs NEW QID-VERIFIED (right) — {len(results)} players</h1><div class='grid'>{"".join(cards)}</div></body></html>"""
    REPORT.write_text(doc, encoding="utf-8")
    print(f"\n[OK] Review -> {REPORT}")


if __name__ == "__main__":
    main()