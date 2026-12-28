import argparse
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(".")
SKIP_DIR_PREFIXES = ("_pre_fix_backup", "backup", ".venv", "venv", "node_modules", ".git", "__pycache__")

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae",
    "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

JUNK_KEY_RE = re.compile(
    r"(^https?://|genid|well-known|\bseven[- ]players\b|\bmultiple[- ]players\b"
    r"|ballon[- ]d[- ]or[- ]\d{4}|winners[- ]awarded[- ]by)",
    re.I,
)

YEAR_COL_CANDIDATES = ("year", "award_year", "season_year", "season", "season_label", "season_id", "edition")

def is_live_path(p: Path) -> bool:
    return not any(
        part.startswith(SKIP_DIR_PREFIXES) or part in SKIP_DIR_PREFIXES
        for part in p.parts
    )

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def clean_club(club: str) -> str:
    s = (club or "").strip()
    s = re.sub(r"\[\d+\]$", "", s)
    s = re.sub(r"(?<=[A-Za-zÀ-ÿ])\d+$", "", s)
    return s.strip()

def extract_year(val) -> int | None:
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(val or ""))
    return int(m.group(1)) if m else None

def find_live_file(filename: str) -> Path | None:
    hits = sorted(p for p in ROOT.rglob(filename) if is_live_path(p))
    return hits[0] if hits else None

def pick_year_col(df):
    for c in YEAR_COL_CANDIDATES:
        if c in df.columns:
            return c
    return None

def extract_portrait_path(entry) -> str | None:
    if isinstance(entry, str) and entry.strip():
        return entry.strip()
    if isinstance(entry, dict):
        for k in ("path", "url", "portrait", "image", "img", "src", "file"):
            v = entry.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for v in entry.values():
            if isinstance(v, str) and ("/players/" in v or v.endswith((".webp", ".jpg", ".png"))):
                return v.strip()
    return None

def backup_file(p: Path, stamp: str):
    shutil.copy2(p, p.with_name(f"{p.name}.{stamp}.bak"))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Apply cleanups (creates timestamped .bak files)")
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1) LIVE MANIFEST
    manifest_path = Path("frontend/public/players/manifest.json")
    if not manifest_path.exists():
        manifest_path = find_live_file("manifest.json")
    if not manifest_path or not manifest_path.exists():
        raise SystemExit("Live manifest.json not found.")

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    canon = data.get("by_player_canonical", {})
    season = data.get("by_player_season", {})

    junk_canon = [k for k in canon if JUNK_KEY_RE.search(k)]
    junk_season = [k for k in season if JUNK_KEY_RE.search(k)]
    empty_numbered = [k for k, v in canon.items() if re.search(r"-\d+$", k) and not v]

    safe_dup_numbered = []
    orphan_numbered = []
    for k, v in canon.items():
        if not (re.search(r"-\d+$", k) and v) or k.startswith("luis-suarez-") or k in junk_canon:
            continue
        base = re.sub(r"-\d+$", "", k)
        if base in canon and canon[base]:
            safe_dup_numbered.append((k, base))
        else:
            orphan_numbered.append((k, v))

    club_fixes = []
    for k, v in season.items():
        if not isinstance(v, dict):
            continue
        for field in ("club", "club_name"):
            raw = v.get(field)
            if isinstance(raw, str) and raw.strip():
                fixed = clean_club(raw)
                if fixed != raw.strip():
                    club_fixes.append((k, field, raw, fixed))

    neymar_season_keys = sorted(k for k in season if k.startswith("neymar::"))
    neymar_val = extract_portrait_path(season[neymar_season_keys[-1]]) if neymar_season_keys else None
    neymar_missing = ("neymar" not in canon or not canon.get("neymar")) and bool(neymar_val)

    print(f"=== LIVE MANIFEST: {manifest_path} ===")
    print(f"  remove junk canonical ({len(junk_canon)}): {junk_canon}")
    print(f"  remove junk season ({len(junk_season)}): {junk_season}")
    print(f"  remove empty -N stubs ({len(empty_numbered)})")
    print(f"  remove redundant non-empty -N ({len(safe_dup_numbered)}): {[k for k, _ in safe_dup_numbered]}")
    if orphan_numbered:
        print(f"  KEEP orphan non-empty -N (no base key) ({len(orphan_numbered)}): {orphan_numbered}")
    print(f"  fix manifest club footnotes ({len(club_fixes)}): {club_fixes}")
    print(f"  add canonical['neymar'] -> {neymar_val if neymar_missing else '(already set)'}")

    if args.apply:
        backup_file(manifest_path, stamp)
        for k in set(junk_canon + empty_numbered + [k for k, _ in safe_dup_numbered]):
            canon.pop(k, None)
        for k in junk_season:
            season.pop(k, None)
        for k, field, _, fixed in club_fixes:
            season[k][field] = fixed
        if neymar_missing and neymar_val:
            canon["neymar"] = neymar_val
        manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  [APPLIED] {manifest_path}")

    # 2) LIVE PARQUETS
    import pandas as pd

    slug_qids = defaultdict(set)
    slug_qid_years = defaultdict(list)

    for fname in ("season_top_scorers.parquet", "player_season_roster.parquet"):
        p = find_live_file(fname)
        if not p:
            continue
        df = pd.read_parquet(p)
        yr_col = pick_year_col(df)
        club_col = next((c for c in ("club_name", "club", "team_name", "team") if c in df.columns), None)
        print(f"\n=== SOURCE: {p} ({len(df)} rows | yr_col={yr_col} | club_col={club_col}) ===")

        if not yr_col:
            print(f"  WARNING: no year col matched; columns={list(df.columns)}")

        junk_rows = df["player_name"].fillna("").astype(str).map(lambda s: bool(JUNK_KEY_RE.search(s))) if "player_name" in df.columns else pd.Series(False, index=df.index)
        club_dirty = pd.Series(False, index=df.index)
        if club_col:
            club_dirty = df[club_col].fillna("").astype(str).map(lambda s: bool(s.strip()) and clean_club(s) != s.strip())
            nat_team_clubs = df[club_col].fillna("").astype(str).str.contains("men's national", case=False, regex=False)
            print(f"  junk rows: {junk_rows.sum()} | club footnote leaks: {club_dirty.sum()} | national-team-as-club rows (report only): {nat_team_clubs.sum()}")
            if club_dirty.any():
                print(f"  footnote samples: {df.loc[club_dirty, ['player_name', club_col]].head(5).to_dict('records')}")
        else:
            print(f"  junk rows: {junk_rows.sum()}")

        if args.apply and (junk_rows.any() or club_dirty.any()):
            backup_file(p, stamp)
            if club_col and club_dirty.any():
                df.loc[club_dirty, club_col] = df.loc[club_dirty, club_col].astype(str).map(clean_club)
            if junk_rows.any():
                df = df.loc[~junk_rows].reset_index(drop=True)
            df.to_parquet(p, index=False)
            print(f"  [APPLIED] Cleaned {p}")

        if {"player_name", "player_qid"}.issubset(df.columns):
            for _, row in df.iterrows():
                name, qid = row["player_name"], row["player_qid"]
                if pd.notna(name) and pd.notna(qid) and str(qid).strip():
                    slug = clean_slug(str(name))
                    q = str(qid).strip()
                    slug_qids[slug].add(q)
                    if yr_col:
                        y = extract_year(row[yr_col])
                        if y:
                            slug_qid_years[(slug, q)].append(y)

    safe_map = {s: next(iter(qs)) for s, qs in slug_qids.items() if len(qs) == 1}
    awards_p = find_live_file("awards_history.parquet")
    if not awards_p:
        return

    adf = pd.read_parquet(awards_p)
    yr_col = pick_year_col(adf)
    print(f"\n=== LIVE AWARDS: {awards_p} ({len(adf)} rows | yr_col={yr_col}) ===")
    if not yr_col:
        print(f"  WARNING: no year col matched; columns={list(adf.columns)}")

    filled_samples = []
    era_skipped = []
    filled = 0
    if {"player_name", "player_qid"}.issubset(adf.columns):
        blank_mask = adf["player_qid"].isna() | (adf["player_qid"].astype(str).str.strip() == "")
        for idx in adf.index[blank_mask]:
            name = str(adf.at[idx, "player_name"])
            slug = clean_slug(name)
            qid = safe_map.get(slug)
            if not qid:
                continue
            ay = extract_year(adf.at[idx, yr_col]) if yr_col else None
            known_years = slug_qid_years.get((slug, qid), [])
            if ay and known_years and (ay < min(known_years) - 15 or ay > max(known_years) + 15):
                era_skipped.append((name, ay, qid, f"{min(known_years)}-{max(known_years)}"))
                continue
            if args.apply:
                adf.at[idx, "player_qid"] = qid
            filled += 1
            if len(filled_samples) < 8 or any(k in slug for k in ("ronaldo", "suarez", "neymar")):
                yr_range = f"{min(known_years)}-{max(known_years)}" if known_years else "no-yr"
                filled_samples.append((name, ay, qid, yr_range))

        print(f"  blank QIDs: {blank_mask.sum()} | era-safe backfill: {filled} | blocked by era guard: {len(era_skipped)}")
        print(f"  era-blocked: {era_skipped[:10]}")
        print(f"  sample matches (name, award_yr, qid, known_yrs): {filled_samples[:12]}")

        if args.apply and filled > 0:
            backup_file(awards_p, stamp)
            adf.to_parquet(awards_p, index=False)
            print(f"  [APPLIED] Backfilled {filled} QIDs in {awards_p}")

if __name__ == "__main__":
    main()