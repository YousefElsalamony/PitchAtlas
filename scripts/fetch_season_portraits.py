from __future__ import annotations

import io
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from PIL import Image
except ImportError:
    Image = None

ROOT = Path(__file__).resolve().parent.parent
ROSTER_PATH = ROOT / "artifacts" / "gold" / "history" / "player_season_roster.parquet"
OUT_DIR = ROOT / "frontend" / "public" / "players"
MANIFEST_PATH = OUT_DIR / "manifest.json"
OUT_DIR.mkdir(parents=True, exist_ok=True)

USER_AGENT = "PitchAtlasPortraitHarvester/2.0 (https://github.com/pitchatlas)"


def season_slug(season_label: str) -> str:
    return re.sub(r"[^0-9a-zA-Z]+", "-", str(season_label)).strip("-")


def fetch_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download_and_optimize_portrait(url: str, out_path: Path) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
        if len(raw) < 1500:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        if Image is not None:
            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            w, h = img.size
            side = min(w, h)
            left = (w - side) // 2
            top = min(int((h - side) * 0.12), h - side)
            cropped = img.crop((left, max(0, top), left + side, max(0, top) + side))
            resized = cropped.resize((256, 256), Image.Resampling.LANCZOS)
            resized.save(out_path, format="WEBP", quality=84, method=4)
        else:
            out_path.write_bytes(raw)
        return True
    except Exception:
        return False


def find_commons_year_portrait(player_name: str, year: int, club_name: str = "") -> tuple[str | None, str]:
    queries = [
        f'"{player_name}" {year}',
        f'"{player_name}" {year + 1}',
        f'"{player_name}" "{club_name}"' if club_name else "",
    ]
    for q in [x for x in queries if x]:
        qs = urllib.parse.quote(q)
        url = (
            "https://commons.wikimedia.org/w/api.php?action=query&format=json"
            f"&generator=search&gsrsearch={qs}&gsrnamespace=6&gsrlimit=6"
            "&prop=imageinfo&iiprop=url|extmetadata|mime&iiurlwidth=400"
        )
        try:
            res = fetch_json(url)
            pages = (res.get("query") or {}).get("pages") or {}
            for page in pages.values():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "")
                if not mime.startswith("image/") or "svg" in mime:
                    continue
                meta = info.get("extmetadata") or {}
                dt = str((meta.get("DateTimeOriginal") or {}).get("value") or "")
                title = str(page.get("title") or "")
                year_hits = re.findall(r"(18\d{2}|19\d{2}|20\d{2})", f"{dt} {title}")
                img_url = info.get("thumburl") or info.get("url")
                if img_url and any(abs(int(y) - year) <= 1 for y in year_hits):
                    return img_url, "commons_exact_season"
        except Exception:
            continue
        time.sleep(0.15)
    return None, ""


def find_thesportsdb_cutout(player_name: str) -> str | None:
    try:
        q = urllib.parse.quote(player_name)
        res = fetch_json(f"https://www.thesportsdb.com/api/v1/json/3/searchplayers.php?p={q}")
        for p in (res.get("player") or []):
            if str(p.get("strSport") or "").lower() == "soccer":
                return p.get("strCutout") or p.get("strRender") or p.get("strThumb")
    except Exception:
        pass
    return None


def find_wikipedia_canonical(player_name: str) -> str | None:
    try:
        q = urllib.parse.quote(player_name)
        url = (
            "https://en.wikipedia.org/w/api.php?action=query&format=json"
            f"&titles={q}&redirects=1&prop=pageimages&piprop=thumbnail&pithumbsize=400"
        )
        res = fetch_json(url)
        pages = (res.get("query") or {}).get("pages") or {}
        for p in pages.values():
            thumb = (p.get("thumbnail") or {}).get("source")
            if thumb:
                return thumb
    except Exception:
        pass
    return None


def main(max_rows: int = 1500) -> None:
    if not ROSTER_PATH.exists():
        raise SystemExit(f"Run scripts/build_day1_history.py first! Missing {ROSTER_PATH}")

    roster = pd.read_parquet(ROSTER_PATH)
    manifest: dict[str, Any] = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {
        "by_player_season": {},
        "by_player_canonical": {},
    }

    roster = roster.sort_values("year_start", ascending=False).head(max_rows)
    canonical_cache: dict[str, str] = manifest.get("by_player_canonical", {})

    for idx, row in enumerate(roster.itertuples(index=False), 1):
        pid = str(row.player_id)
        pname = str(row.player_name)
        slabel = str(row.season_label)
        sslug = season_slug(slabel)
        year = int(row.year_start) if pd.notna(row.year_start) else 2025
        club = str(getattr(row, "club_name", "") or "")
        key = f"{pid}::{slabel}"

        if key in manifest["by_player_season"]:
            continue

        out_file = OUT_DIR / pid / f"{sslug}.webp"
        web_path = f"/players/{pid}/{sslug}.webp"
        tier = ""
        ok = False

        direct_url = str(getattr(row, "direct_headshot_url", "") or "")
        if direct_url.startswith("http"):
            ok = download_and_optimize_portrait(direct_url, out_file)
            if ok:
                tier = "exact_season_cutout"

        if not ok:
            c_url, c_tier = find_commons_year_portrait(pname, year, club)
            if c_url:
                ok = download_and_optimize_portrait(c_url, out_file)
                if ok:
                    tier = c_tier

        if not ok and year >= 2018:
            sdb_url = find_thesportsdb_cutout(pname)
            if sdb_url:
                ok = download_and_optimize_portrait(sdb_url, out_file)
                if ok:
                    tier = "modern_cutout"

        if not ok:
            if pid not in canonical_cache:
                w_url = find_wikipedia_canonical(pname)
                canon_file = OUT_DIR / pid / "canonical.webp"
                if w_url and download_and_optimize_portrait(w_url, canon_file):
                    canonical_cache[pid] = f"/players/{pid}/canonical.webp"
                else:
                    canonical_cache[pid] = ""
            if canonical_cache.get(pid):
                web_path = canonical_cache[pid]
                tier = "canonical_archive"
                ok = True

        manifest["by_player_season"][key] = {
            "url": web_path if ok else None,
            "tier": tier if ok else "svg_fallback",
            "year": year,
            "club": club,
            "era": "vintage" if year < 1975 else ("classic" if year < 2005 else "modern"),
        }

        if idx % 25 == 0:
            manifest["by_player_canonical"] = canonical_cache
            MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"[{idx}/{len(roster)}] Processed {pname} ({slabel}) -> {tier or 'fallback'}")

    manifest["by_player_canonical"] = canonical_cache
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[OK] Saved portrait manifest ({len(manifest['by_player_season'])} entries) -> {MANIFEST_PATH}")


if __name__ == "__main__":
    main()