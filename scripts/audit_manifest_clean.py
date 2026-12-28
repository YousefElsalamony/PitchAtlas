import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(".")

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae",
    "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

BAD_NAME_RE = re.compile(
    r"(^https?://|genid|well-known|\bseven[- ]players\b|\bmultiple[- ]players\b)",
    re.I,
)

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def clean_club(club: str) -> str:
    return re.sub(r"\d+$", "", (club or "").strip()).strip()

manifests = [p for p in ROOT.rglob("manifest.json") if "node_modules" not in p.parts]
if not manifests:
    raise SystemExit("manifest.json not found under current directory.")

manifest_path = manifests[0]
data = json.loads(manifest_path.read_text(encoding="utf-8"))
canon = data.get("by_player_canonical", {})
season = data.get("by_player_season", {})

bad_keys = [k for k in canon if BAD_NAME_RE.search(k)]
empty_numbered = [k for k, v in canon.items() if re.search(r"-\d+$", k) and not v]
nonempty_numbered = [
    k for k, v in canon.items()
    if re.search(r"-\d+$", k) and v and not k.startswith("luis-suarez-")
]
footnote_clubs = []
for k, v in season.items():
    club = v.get("club") or v.get("club_name") or "" if isinstance(v, dict) else ""
    if club and clean_club(club) != club.strip():
        footnote_clubs.append((k, club, clean_club(club)))

print(f"Manifest: {manifest_path}")
print(f"  by_player_canonical: {len(canon)} | by_player_season: {len(season)}")
print(f"  neymar in canonical: {'neymar' in canon}")
print(f"  junk keys ({len(bad_keys)}): {bad_keys}")
print(f"  empty -N stubs ({len(empty_numbered)}): {empty_numbered[:10]}")
print(f"  non-empty -N dups ({len(nonempty_numbered)}): {nonempty_numbered[:15]}")
print(f"  club footnote leaks ({len(footnote_clubs)}): {footnote_clubs[:10]}")

try:
    import pandas as pd
except ImportError:
    raise SystemExit("\n(Skipping parquet QID check: pandas not installed in this Python env.)")

def find_parquet(name: str):
    hits = [p for p in ROOT.rglob(name) if ".venv" not in p.parts]
    return hits[0] if hits else None

slug_qids = defaultdict(set)
for fname in ("season_top_scorers.parquet", "player_season_roster.parquet"):
    p = find_parquet(fname)
    if not p:
        continue
    df = pd.read_parquet(p)
    if {"player_name", "player_qid"}.issubset(df.columns):
        for name, qid in zip(df["player_name"], df["player_qid"]):
            if pd.notna(name) and pd.notna(qid) and str(qid).strip():
                slug_qids[clean_slug(str(name))].add(str(qid).strip())

safe_map = {s: next(iter(qs)) for s, qs in slug_qids.items() if len(qs) == 1}
ambiguous = {s: sorted(qs) for s, qs in slug_qids.items() if len(qs) > 1}
print(f"\nUnique slug->QID mappings: {len(safe_map)} (skipped {len(ambiguous)} ambiguous namesakes)")

awards_p = find_parquet("awards_history.parquet")
if awards_p:
    adf = pd.read_parquet(awards_p)
    if {"player_name", "player_qid"}.issubset(adf.columns):
        blank_mask = adf["player_qid"].isna() | (adf["player_qid"].astype(str).str.strip() == "")
        fillable = adf.loc[blank_mask, "player_name"].map(lambda n: clean_slug(str(n)) in safe_map).sum()
        print(f"awards_history.parquet: {blank_mask.sum()} blank QIDs, {fillable} safely backfillable")
