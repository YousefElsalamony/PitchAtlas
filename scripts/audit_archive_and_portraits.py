from __future__ import annotations
import hashlib, html, json, os, re
from collections import defaultdict
from pathlib import Path

try:
    from PIL import Image, ImageStat
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

ROOT = Path.cwd()
REPORT_DIR = ROOT / "reports"
REPORT_DIR.mkdir(exist_ok=True)

IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
DATA_EXTS = {".parquet", ".duckdb", ".sqlite", ".db", ".csv", ".json"}

def avg_hash(im: "Image.Image", size: int = 8) -> str:
    g = im.convert("L").resize((size, size), Image.Resampling.BILINEAR)
    px = list(g.getdata())
    avg = sum(px) / len(px)
    bits = "".join("1" if p >= avg else "0" for p in px)
    return f"{int(bits, 2):016x}"

def scan_inventory():
    data_files, archive_code, portrait_dirs = [], [], set()
    skip = {"node_modules", ".next", ".git", "__pycache__", ".venv", "venv", "env"}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in skip]
        p = Path(dirpath)
        low = str(p).lower()
        for fn in filenames:
            fp = p / fn
            rel = fp.relative_to(ROOT)
            ext = fp.suffix.lower()
            if ext in DATA_EXTS and fp.stat().st_size > 0:
                if any(k in low for k in ("data", "archive", "cache", "db", "public")):
                    data_files.append((str(rel), fp.stat().st_size))
            if ext in {".py", ".ts", ".tsx"} and any(
                k in str(rel).lower() for k in ("archive", "world", "atlas", "badge", "portrait", "api.py", "scorer", "award")
            ):
                archive_code.append(str(rel))
            if ext in IMG_EXTS and any(
                k in low for k in ("player", "portrait", "headshot", "avatar", "face", "photo", "people")
            ):
                portrait_dirs.add(p)

    # Also detect SportsBadges / Archive crest aliases
    inv_lines = ["=== ARCHIVE CODE FILES ==="]
    inv_lines += sorted(archive_code)[:120]
    inv_lines.append("\n=== DATA FILES (top 120 by size) ===")
    for rel, sz in sorted(data_files, key=lambda x: -x[1])[:120]:
        inv_lines.append(f"{sz/1024/1024:8.2f} MB  {rel}")
    inv_lines.append("\n=== PORTRAIT DIRECTORIES ===")
    for d in sorted(portrait_dirs):
        cnt = sum(1 for f in d.rglob("*") if f.suffix.lower() in IMG_EXTS)
        inv_lines.append(f"{cnt:5d} imgs  {d.relative_to(ROOT)}")

    (REPORT_DIR / "archive_inventory.txt").write_text("\n".join(inv_lines), encoding="utf-8")
    return sorted(portrait_dirs)

def audit_portraits(portrait_dirs: list[Path]):
    rows = []
    sha_map = defaultdict(list)
    ah_map = defaultdict(list)

    files = []
    for d in portrait_dirs:
        for f in d.rglob("*"):
            if f.is_file() and f.suffix.lower() in IMG_EXTS:
                files.append(f)

    # Deduplicate if nested dirs matched
    files = sorted(set(files))
    for fp in files:
        rel = fp.relative_to(ROOT).as_posix()
        raw = fp.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()[:16]
        flags = []
        w = h = 0
        ah = ""
        mode = ""
        kb = len(raw) / 1024

        if kb < 3.0:
            flags.append("TINY_FILE")
        if HAS_PIL:
            try:
                with Image.open(fp) as im:
                    w, h = im.size
                    mode = im.mode
                    if w < 180 or h < 180:
                        flags.append(f"LOW_RES({w}x{h})")
                    ratio = w / max(h, 1)
                    if ratio > 1.75 or ratio < 0.50:
                        flags.append(f"BAD_ASPECT({ratio:.2f})")
                    rgb = im.convert("RGB")
                    st = ImageStat.Stat(rgb)
                    if max(st.stddev) < 10:
                        flags.append("BLANK_OR_SOLID")
                    ah = avg_hash(im)
            except Exception as exc:
                flags.append(f"CORRUPT({type(exc).__name__})")
        else:
            flags.append("NO_PILLOW")

        sha_map[sha].append(rel)
        if ah:
            ah_map[ah].append(rel)
        rows.append({
            "path": rel,
            "name": fp.stem,
            "kb": round(kb, 1),
            "w": w, "h": h,
            "mode": mode,
            "sha": sha,
            "ah": ah,
            "flags": flags,
        })

    for r in rows:
        if len(sha_map[r["sha"]]) > 1:
            r["flags"].append(f"DUP_EXACT(x{len(sha_map[r['sha']])})")
        elif r["ah"] and len(ah_map[r["ah"]]) > 1:
            r["flags"].append(f"DUP_VISUAL(x{len(ah_map[r['ah']])})")

    # Sort: Neymar first, then flagged, then clean
    rows.sort(key=lambda r: (
        0 if "neymar" in r["name"].lower() else 1,
        0 if r["flags"] else 1,
        r["name"].lower(),
    ))

    (REPORT_DIR / "portrait_audit.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    flagged = [r for r in rows if r["flags"]]
    cards = []
    for r in rows:
        is_ney = "neymar" in r["name"].lower()
        cls = "card ney" if is_ney else ("card bad" if r["flags"] else "card ok")
        badges = "".join(f"<span class='tag'>{html.escape(fl)}</span>" for fl in r["flags"]) or "<span class='tag ok'>OK</span>"
        src = f"../{r['path']}"
        cards.append(
            f"<div class='{cls}'>"
            f"<img loading='lazy' src='{html.escape(src)}' alt='{html.escape(r['name'])}'/>"
            f"<div class='nm'>{html.escape(r['name'])}</div>"
            f"<div class='meta'>{r['w']}x{r['h']} · {r['kb']} KB · {r['mode']}</div>"
            f"<div class='tags'>{badges}</div>"
            f"</div>"
        )

    doc = f"""<!doctype html><html><head><meta charset='utf-8'/>
<title>PitchAtlas Portrait Audit ({len(rows)} files, {len(flagged)} flagged)</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0b1016;color:#e6edf3;margin:20px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px}}
.card{{background:#141b24;border:1px solid #263140;border-radius:10px;padding:10px}}
.card.bad{{border-color:#e05252;background:#231418}}
.card.ney{{border:2px solid #f5c542;background:#221f11}}
img{{width:100%;height:160px;object-fit:cover;object-position:top center;border-radius:8px;background:#1e2630}}
.nm{{font-weight:700;font-size:13px;margin-top:8px;word-break:break-word}}
.meta{{font-size:11px;color:#93a1b2;margin-top:2px}}
.tag{{display:inline-block;font-size:10px;padding:2px 6px;border-radius:4px;background:#7a2323;margin:4px 3px 0 0}}
.tag.ok{{background:#184d32}}
</style></head><body>
<h1>Portrait Audit — {len(rows)} files · {len(flagged)} flagged</h1>
<p>Neymar pinned first (gold border). Red borders = low res, bad aspect ratio, duplicate image, or blank/corrupt file.</p>
<div class='grid'>{"".join(cards)}</div></body></html>"""
    (REPORT_DIR / "portrait_audit.html").write_text(doc, encoding="utf-8")

    print(f"[OK] Inventory written -> reports/archive_inventory.txt")
    print(f"[OK] Audited {len(rows)} portraits ({len(flagged)} flagged) -> reports/portrait_audit.html")
    neymar_hits = [r for r in rows if "neymar" in r["name"].lower()]
    print(f"[NEYMAR CHECK] {len(neymar_hits)} file(s):", neymar_hits)
    print("\n=== TOP 20 FLAGGED ===")
    for r in flagged[:20]:
        print(f"  - {r['name']} ({r['w']}x{r['h']}, {r['kb']} KB): {', '.join(r['flags'])}")

if __name__ == "__main__":
    pdirs = scan_inventory()
    audit_portraits(pdirs)
