from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import traceback
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def ascii_slug(s: str) -> str:
    norm = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-") or "unknown"


def show_file(rel: str, lo: int = 1, hi: int = 240) -> None:
    p = ROOT / rel
    if not p.exists():
        print(f"  [MISS] {rel}")
        return
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    end = min(len(lines), hi)
    print(f"\n  --- {rel} ({len(lines)}L) [{lo}-{end}] ---")
    for i in range(max(0, lo - 1), end):
        print(f"    {i + 1:4d}: {lines[i][:200]}")


def run() -> None:
    # 1. Remove wrongly matched English table saved into egy_scorers
    bad_egy = ROOT / "data" / "archive_v2" / "wiki_history" / "egy_scorers"
    if bad_egy.exists():
        shutil.rmtree(bad_egy)
        print("[CLEAN] Deleted wrongly-scraped data/archive_v2/wiki_history/egy_scorers (was English league table)")
    else:
        print("[CLEAN] egy_scorers already absent")

    # 2. Locate exact backend file(s) serving /history/* routes
    print("\n=== [1/6] Locating /history/* Backend Router ===")
    for p in sorted(ROOT.rglob("*.py")):
        if any(x in p.parts for x in (".venv", "venv", "env", "node_modules", "__pycache__", "artifacts")) or any(pt.startswith("_") for pt in p.parts):
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        if "/history/competitions" in txt or "/history/standings" in txt or "/history/scorers" in txt or "history_router" in txt:
            rel = p.relative_to(ROOT).as_posix()
            lines = txt.splitlines()
            print(f"  [HIT] {rel} ({len(lines)}L)")
            for i, ln in enumerate(lines, 1):
                if any(k in ln for k in ("@router", "@app", "/history", "def history", "season_standings_day1", "season_top_scorers", "awards_history", "player_season_roster")):
                    print(f"    L{i:4d}: {ln[:170]}")

    # 3. Inspect SeasonLeaderboardCard.tsx and player portrait manifest
    print("\n=== [2/6] SeasonLeaderboardCard.tsx & Portrait Schemas ===")
    show_file("frontend/src/components/SeasonLeaderboardCard.tsx", 1, 260)

    hist_dir = ROOT / "artifacts" / "gold" / "history"
    print(f"\n  --- artifacts/gold/history/ files ---")
    if hist_dir.exists():
        for f in sorted(hist_dir.iterdir()):
            if f.is_file():
                print(f"    {f.stat().st_size/1024:9.1f} KB  {f.name}")

    # 4. Inspect match archives coverage by league & year span
    print("\n=== [3/6] Historical Match Archives Coverage (Year Spans) ===")
    for rel in (
        "data/external_harvest/extended_matches_1888_2026.parquet",
        "artifacts/gold/expansion/mena_historical_matches.parquet",
        "artifacts/silver/matches.parquet",
        "data/external_harvest/egypt_saudi/egypt_saudi_played_matches.parquet",
        "data/external_harvest/continental_cups/continental_cups_matches.parquet",
        "data/external_harvest/international/international_matches_1872_2026.parquet",
    ):
        fp = ROOT / rel
        if not fp.exists():
            print(f"  [MISS] {rel}")
            continue
        df = pd.read_parquet(fp)
        print(f"\n  [{rel}] rows={len(df):,} cols={list(df.columns)}")
        date_col = "date" if "date" in df.columns else None
        if date_col:
            dt = pd.to_datetime(df[date_col], errors="coerce")
            print(f"    date range: {dt.min()} -> {dt.max()}")
        grp_col = "league_code" if "league_code" in df.columns else ("competition" if "competition" in df.columns else None)
        if grp_col:
            if date_col:
                tmp = df.assign(_yr=pd.to_datetime(df[date_col], errors="coerce").dt.year)
                g = tmp.groupby(grp_col).agg(rows=(grp_col, "size"), min_yr=("_yr", "min"), max_yr=("_yr", "max")).reset_index()
                for _, r in g.sort_values(grp_col).iterrows():
                    print(f"      {str(r[grp_col]):10s} {int(r['rows']):7,} rows  ({r['min_yr']} -> {r['max_yr']})")

    # Check open_matchday_2627 target leagues
    om_root = ROOT / "data" / "archive_v2" / "open_matchday_2627"
    if om_root.exists():
        dirs = sorted({p.parent.name for p in om_root.rglob("*.csv")})
        print(f"\n  [open_matchday_2627] {len(dirs)} league dirs:")
        picked = [d for d in dirs if any(k in d.lower() for k in ("eng_", "esp_", "ita_", "ger_", "fra_", "ned_", "por_", "egy", "sau", "ksa", "ucl", "uel", "uecl", "eur", "cha", "tur", "gre"))]
        print(f"    Key dirs ({len(picked)}): {picked}")
        for d in dirs:
            if any(k in d.lower() for k in ("egy", "sau", "champions", "eng_1", "esp_1")):
                for f in sorted(om_root.rglob(f"{d}/*.csv")):
                    print(f"      {f.relative_to(om_root).as_posix()} ({f.stat().st_size:,} B)")

    # 5. Standings, Top Scorers, Awards & Roster tables breakdown
    print("\n=== [4/6] Gold History Tables Coverage (Standings / Scorers / Awards) ===")
    for fn in ("season_standings_day1.parquet", "season_top_scorers.parquet", "awards_history.parquet", "player_season_roster.parquet"):
        fp = hist_dir / fn
        if not fp.exists():
            print(f"  [MISS] {fn}")
            continue
        df = pd.read_parquet(fp)
        print(f"\n  [{fn}] rows={len(df):,} cols={list(df.columns)}")
        if "comp_id" in df.columns:
            yr_col = "year_start" if "year_start" in df.columns else None
            if yr_col:
                g = df.groupby("comp_id").agg(rows=("comp_id", "size"), seasons=("season_label", "nunique"), min_y=(yr_col, "min"), max_y=(yr_col, "max")).reset_index()
                for _, r in g.sort_values("comp_id").iterrows():
                    print(f"    {str(r['comp_id']):16s} {int(r['rows']):6,} rows | {int(r['seasons']):3d} seasons ({r['min_y']} -> {r['max_y']})")
            else:
                print(df["comp_id"].value_counts().head(25).to_string())
        elif "award_id" in df.columns:
            g = df.groupby("award_id").agg(rows=("award_id", "size"), min_y=("year", "min"), max_y=("year", "max")).reset_index()
            for _, r in g.iterrows():
                print(f"    {str(r['award_id']):16s} {int(r['rows']):5,} rows ({r['min_y']} -> {r['max_y']})")
        # Neymar inspection inside each table
        for col in ("player_name", "player_id"):
            if col in df.columns:
                sub = df[df[col].astype(str).str.contains("neymar", case=False, na=False)]
                if len(sub) > 0:
                    print(f"    [NEYMAR in {fn}] ({len(sub)} rows):")
                    print(sub.to_string(index=False)[:900])
                    break

    # 6. Exact portrait inventory + Neymar files + manifest + badge check
    print("\n=== [5/6] Player Portraits Audit (Neymar, Manifest, Collisions) ===")
    p_root = ROOT / "frontend" / "public" / "players"
    if (p_root / "manifest.json").exists():
        mf = json.loads((p_root / "manifest.json").read_text(encoding="utf-8", errors="replace"))
        print(f"  manifest.json type={type(mf).__name__} len={len(mf)}")
        if isinstance(mf, dict):
            ney_keys = [k for k in mf if "neymar" in k.lower()]
            print(f"  manifest Neymar keys ({len(ney_keys)}): { {k: mf[k] for k in ney_keys} }")
            sample_k = list(mf.keys())[:5]
            print(f"  manifest sample: { {k: mf[k] for k in sample_k} }")
    gb_path = ROOT / "frontend" / "public" / "data" / "golden_boot_portraits.json"
    if gb_path.exists():
        gb = json.loads(gb_path.read_text(encoding="utf-8", errors="replace"))
        print(f"  golden_boot_portraits.json len={len(gb)} sample={dict(list(gb.items())[:5])}")

    if p_root.exists():
        ney_dir = p_root / "neymar"
        if ney_dir.exists():
            print("  frontend/public/players/neymar/ files:")
            for f in sorted(ney_dir.iterdir()):
                print(f"    {f.name:40s} {f.stat().st_size:>8,} B")
        # Detect ASCII slug collisions / weird folder names
        slug_groups: dict[str, list[str]] = {}
        weird: list[str] = []
        for d in sorted(p_root.iterdir()):
            if not d.is_dir():
                continue
            nm = d.name
            if len(nm) <= 2 or nm in {"seven-players"} or re.search(r"-\d+$", nm):
                weird.append(nm)
            # Check broken hyphenated diacritic slugs vs season_top_scorers player_name
            slug_groups.setdefault(re.sub(r"-\d+$", "", nm), []).append(nm)
        print(f"  Weird / numbered / junk player dirs ({len(weird)}): {weird[:40]}")
        dups = {k: v for k, v in slug_groups.items() if len(v) > 1}
        print(f"  Numbered dup groups ({len(dups)}): {list(dups.items())[:25]}")

    # Check player_season_roster unique player_qid coverage
    r_fp = hist_dir / "player_season_roster.parquet"
    s_fp = hist_dir / "season_top_scorers.parquet"
    names_to_qids: dict[str, set[str]] = {}
    for fp in (r_fp, s_fp):
        if fp.exists():
            d = pd.read_parquet(fp)
            if "player_name" in d.columns and "player_qid" in d.columns:
                for nm, q in zip(d["player_name"].astype(str), d["player_qid"].fillna("").astype(str)):
                    names_to_qids.setdefault(nm.strip(), set()).add(q.strip())
    with_qid = sum(1 for qs in names_to_qids.values() if any(q.startswith("Q") for q in qs))
    print(f"  Unique player names in scorers+roster: {len(names_to_qids)} | with Wikidata QID: {with_qid}")
    collisions = {nm: sorted(qs) for nm, qs in names_to_qids.items() if len([q for q in qs if q.startswith("Q")]) > 1}
    print(f"  Multi-QID namesake collisions ({len(collisions)}): {collisions}")

    # 7. Saudi & Egyptian badge file check
    print("\n=== [6/6] Club Badge PNG Check (SAU / EGY / UCL keys) ===")
    b_root = ROOT / "frontend" / "public" / "badges"
    if b_root.exists():
        all_b = sorted(f.relative_to(b_root).as_posix() for f in b_root.rglob("*") if f.is_file())
        print(f"  Total badge files: {len(all_b)}")
        hits = [b for b in all_b if any(k in b.lower() for k in ("nassr", "qad", "hilal", "ittihad", "ahli", "ahly", "zamalek", "pyramids", "modern", "masry", "ceramica", "como", "neom", "diriyah", "shabab", "ettifaq", "taawoun", "fateh", "fayha", "hazem", "khaleej", "kholood", "riyadh"))]
        for h in hits:
            print(f"    {h}")
    else:
        print("  [MISS] frontend/public/badges")

    # Show SportsBadges.tsx CLUB_ALIAS block
    show_file("frontend/src/components/SportsBadges.tsx", 20, 95)


def main() -> None:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Desktop" / "pitchatlas_history_wire.txt"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            run()
        except Exception:
            traceback.print_exc(file=buf)
    text = buf.getvalue()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    print(f"[OK] Saved -> {out_path} ({out_path.stat().st_size:,} bytes, {text.count(chr(10))} lines)")


if __name__ == "__main__":
    main()