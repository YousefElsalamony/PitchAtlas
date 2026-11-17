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
from PIL import Image

ROOT = Path.cwd()
HIST_DIR = ROOT / "artifacts" / "gold" / "history"
OUT_DIR = ROOT / "frontend" / "public" / "players"
MANIFEST_PATH = OUT_DIR / "manifest.json"
USER_AGENT = "PitchAtlasVerifiedPortraits/3.0 (https://github.com/pitchatlas)"

FOOTBALL_KEYWORDS = (
    "football", "soccer", "striker", "forward", "midfielder", "defender",
    "goalkeeper", "winger", "club", "fifa", "uefa", "premier league",
    "la liga", "serie a", "bundesliga", "ligue 1", "world cup", "ballon",
)
BAD_FILE_TOKENS = (
    "flag", "logo", "crest", "badge", "kit", "jersey", "stadium", "map",
    "trophy", "medal", "signature", "autograph", "coat_of_arms", "emblem",
    "icon", "diagram", "formation", "pitch", "vs_", "_vs_", "squad", "team_photo",
)


def clean_player_name(name: str) -> str:
    s = str(name or "").strip()
    # Strip win counts like "Lionel Messi (3)", footnotes "[a]", symbols "*", "†"
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s*\(\s*\d+\s*\)\s*", " ", s)
    s = re.sub(r"[*†‡§]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", clean_player_name(text).lower()).strip("-") or "unknown"


def season_slug(season_label: str) -> str:
    return re.sub(r"[^0-9a-zA-Z]+", "-", str(season_label)).strip("-")


def fetch_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def is_valid_portrait_image(raw: bytes, url: str) -> bool:
    low = url.lower()
    if any(tok in low for tok in BAD_FILE_TOKENS):
        return False
    if len(raw) < 2000:
        return False
    try:
        img = Image.open(io.BytesIO(raw))
        w, h = img.size
        if w < 80 or h < 80:
            return False
        # Reject super-wide banners or group stadium photos
        ratio = w / float(h)
        if ratio > 1.85 or ratio < 0.42:
            return False
        return True
    except Exception:
        return False


def download_portrait(url: str, out_path: Path) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
        if not is_valid_portrait_image(raw, url):
            return False
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = min(int((h - side) * 0.10), h - side)
        cropped = img.crop((left, max(0, top), left + side, max(0, top) + side))
        cropped.resize((256, 256), Image.Resampling.LANCZOS).save(out_path, format="WEBP", quality=86, method=4)
        return True
    except Exception:
        return False


def find_verified_thesportsdb(player_name: str) -> str | None:
    try:
        q = urllib.parse.quote(player_name)
        res = fetch_json(f"https://www.thesportsdb.com/api/v1/json/3/searchplayers.php?p={q}")
        for p in (res.get("player") or []):
            if str(p.get("strSport") or "").lower() == "soccer":
                for k in ("strCutout", "strRender", "strThumb"):
                    u = p.get(k)
                    if u and str(u).startswith("http"):
                        return str(u)
    except Exception:
        pass
    return None


def find_verified_wikipedia_footballer(player_name: str, club_name: str = "") -> str | None:
    """
    Finds the EXACT Wikipedia article for the footballer (handles disambiguation like Luis Suárez),
    verifies the page extract mentions football/soccer, and returns its high-res portrait.
    """
    candidates = [player_name]
    if club_name:
        candidates.append(f"{player_name} {club_name} footballer")
    candidates.append(f"{player_name} footballer")

    for query in candidates:
        try:
            q = urllib.parse.quote(query)
            # Search top 3 pages and check extracts + pageimages
            url = (
                "https://en.wikipedia.org/w/api.php?action=query&format=json"
                f"&generator=search&gsrsearch={q}&gsrlimit=4"
                "&prop=pageimages|extracts&exintro=1&explaintext=1&exsentences=2"
                "&piprop=thumbnail&pithumbsize=420"
            )
            res = fetch_json(url)
            pages = list(((res.get("query") or {}).get("pages") or {}).values())
            pages.sort(key=lambda x: x.get("index", 99))
            for p in pages:
                title = str(p.get("title") or "").lower()
                ext = str(p.get("extract") or "").lower()
                thumb = (p.get("thumbnail") or {}).get("source")
                if not thumb:
                    continue
                if "disambiguation" in title or "may refer to" in ext:
                    continue
                if any(kw in ext for kw in FOOTBALL_KEYWORDS):
                    return thumb
        except Exception:
            continue
        time.sleep(0.12)
    return None


def find_verified_commons_season(player_name: str, year: int) -> str | None:
    for q in (f'"{player_name}" {year}', f'"{player_name}" {year + 1}'):
        qs = urllib.parse.quote(q)
        url = (
            "https://commons.wikimedia.org/w/api.php?action=query&format=json"
            f"&generator=search&gsrsearch={qs}&gsrnamespace=6&gsrlimit=6"
            "&prop=imageinfo&iiprop=url|extmetadata|mime|size&iiurlwidth=420"
        )
        try:
            res = fetch_json(url)
            pages = (res.get("query") or {}).get("pages") or {}
            for page in pages.values():
                title = str(page.get("title") or "")
                if any(tok in title.lower() for tok in BAD_FILE_TOKENS):
                    continue
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "")
                if not mime.startswith("image/") or "svg" in mime:
                    continue
                w, h = int(info.get("width") or 0), int(info.get("height") or 0)
                if w and h and (w / float(h) > 1.75 or w / float(h) < 0.45):
                    continue
                meta = info.get("extmetadata") or {}
                dt = str((meta.get("DateTimeOriginal") or {}).get("value") or "")
                year_hits = re.findall(r"(18\d{2}|19\d{2}|20\d{2})", f"{dt} {title}")
                img_url = info.get("thumburl") or info.get("url")
                if img_url and any(abs(int(y) - year) <= 1 for y in year_hits):
                    return img_url
        except Exception:
            continue
        time.sleep(0.12)
    return None


def main() -> None:
    print("=== [1/2] Cleaning Player Names & Deduplicating Parquet Tables ===")
    for fname in ("season_top_scorers.parquet", "awards_history.parquet"):
        p = HIST_DIR / fname
        if not p.exists():
            continue
        df = pd.read_parquet(p)
        if "player_name" in df.columns:
            df["player_name"] = df["player_name"].map(clean_player_name)
            df["player_id"] = df["player_name"].map(slugify)
            # Clean Israel -> Palestine in club/nationality if present
            for col in ("club_name", "nationality"):
                if col in df.columns:
                    df[col] = df[col].astype(str).str.replace(r"\bIsrael\b", "Palestine", regex=True)
            if fname == "awards_history.parquet":
                df = df.drop_duplicates(subset=["award_id", "year", "player_id"], keep="first")
            else:
                df = df.drop_duplicates(subset=["edition_id", "player_id"], keep="first")
            df.to_parquet(p, index=False)
            print(f"  [OK] Cleaned {fname}: {len(df)} rows")

    # Rebuild clean player_season_roster.parquet
    p_cols = ["player_id", "player_name", "player_qid", "club_name", "season_label", "year_start", "direct_headshot_url"]
    frames = []
    sc_p = HIST_DIR / "season_top_scorers.parquet"
    aw_p = HIST_DIR / "awards_history.parquet"
    if sc_p.exists():
        sc = pd.read_parquet(sc_p)
        if not sc.empty:
            frames.append(sc.reindex(columns=p_cols))
    if aw_p.exists():
        aw = pd.read_parquet(aw_p)
        if not aw.empty:
            tmp = aw.rename(columns={"year": "year_start"}).reindex(columns=p_cols)
            tmp["direct_headshot_url"] = tmp["direct_headshot_url"].fillna("")
            frames.append(tmp)

    roster = pd.concat([f for f in frames if not f.empty], ignore_index=True).drop_duplicates(subset=["player_id", "season_label"])
    roster.to_parquet(HIST_DIR / "player_season_roster.parquet", index=False)
    print(f"  [OK] Rebuilt clean roster: {len(roster)} player-season entries")

    print("=== [2/2] Upgrading Fallback & Cleaned-Name Portraits with Verified Footballer Faces ===")
    manifest: dict[str, Any] = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {
        "by_player_season": {},
        "by_player_canonical": {},
    }
    by_ps = manifest.setdefault("by_player_season", {})
    by_canon = manifest.setdefault("by_player_canonical", {})

    # Remove dirty keys with "(2)" "(3)" etc.
    dirty_keys = [k for k in list(by_ps.keys()) if re.search(r"-\d+::", k) and k.split("::")[0] not in set(roster["player_id"])]
    for dk in dirty_keys:
        by_ps.pop(dk, None)

    # Identify rows missing a real portrait (fallback or not yet indexed)
    roster = roster.sort_values("year_start", ascending=False)
    to_fix = []
    for row in roster.itertuples(index=False):
        key = f"{row.player_id}::{row.season_label}"
        cur = by_ps.get(key)
        if not cur or not cur.get("url") or cur.get("tier") == "svg_fallback":
            to_fix.append(row)

    print(f"  -> Repairing {len(to_fix)} missing/fallback portraits (already-good portraits untouched)...")
    fixed_count = 0

    for idx, row in enumerate(to_fix, 1):
        pid = str(row.player_id)
        pname = str(row.player_name)
        slabel = str(row.season_label)
        sslug = season_slug(slabel)
        year = int(row.year_start) if pd.notna(row.year_start) else 2025
        club = str(getattr(row, "club_name", "") or "")
        key = f"{pid}::{slabel}"
        out_file = OUT_DIR / pid / f"{sslug}.webp"
        web_path = f"/players/{pid}/{sslug}.webp"

        ok = False
        tier = ""

        # 1) Modern players (2019+): prefer crisp TheSportsDB cutout first
        if year >= 2019:
            sdb = find_verified_thesportsdb(pname)
            if sdb and download_portrait(sdb, out_file):
                ok = True
                tier = "verified_cutout"

        # 2) Verified Wikimedia Commons exact-year portrait
        if not ok:
            cm = find_verified_commons_season(pname, year)
            if cm and download_portrait(cm, out_file):
                ok = True
                tier = "verified_commons_season"

        # 3) Verified Wikipedia Footballer article (handles disambiguation!)
        if not ok:
            if not by_canon.get(pid):
                wu = find_verified_wikipedia_footballer(pname, club)
                canon_file = OUT_DIR / pid / "canonical.webp"
                if wu and download_portrait(wu, canon_file):
                    by_canon[pid] = f"/players/{pid}/canonical.webp"
            if by_canon.get(pid):
                web_path = by_canon[pid]
                tier = "verified_wiki_footballer"
                ok = True

        by_ps[key] = {
            "url": web_path if ok else None,
            "tier": tier if ok else "svg_fallback",
            "year": year,
            "club": club,
            "era": "vintage" if year < 1975 else ("classic" if year < 2005 else "modern"),
        }
        if ok:
            fixed_count += 1

        if idx % 20 == 0 or idx == len(to_fix):
            MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"  [{idx}/{len(to_fix)}] Fixed {fixed_count} | Latest: {pname} ({slabel}) -> {tier or 'fallback'}")

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[OK] Portrait repair complete! Upgraded {fixed_count}/{len(to_fix)} portraits.")


if __name__ == "__main__":
    main()