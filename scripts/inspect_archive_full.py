from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"User-Agent": "PitchAtlasArchiveBuilder/1.0 (local research project)"}


def show_file(rel: str, lo: int = 1, hi: int = 220) -> None:
    p = ROOT / rel
    if not p.exists():
        print(f"\n  [MISS] {rel}")
        return
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    end = min(len(lines), hi)
    print(f"\n  --- {rel} ({len(lines)}L) [{lo}-{end}] ---")
    for i in range(max(0, lo - 1), end):
        if lines[i].strip():
            print(f"    {i + 1:4d}: {lines[i][:200]}")


def retry_wiki_search(query: str, slug: str, out_base: Path) -> None:
    import pandas as pd
    import requests

    api = "https://en.wikipedia.org/w/api.php"
    try:
        sr = requests.get(
            api,
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": 5, "format": "json"},
            headers=HEADERS,
            timeout=25,
        )
        sr.raise_for_status()
        hits = sr.json().get("query", {}).get("search") or []
        print(f"  [WIKI SEARCH] '{query}' -> {[h['title'] for h in hits]}")
        dest = out_base / slug
        dest.mkdir(parents=True, exist_ok=True)
        for h in hits[:3]:
            title = h["title"]
            pr = requests.get(
                api,
                params={"action": "parse", "page": title, "prop": "text", "format": "json", "redirects": 1},
                headers=HEADERS,
                timeout=30,
            )
            data = pr.json()
            if "parse" not in data:
                continue
            html_body = data["parse"]["text"]["*"]
            try:
                tables = pd.read_html(io.StringIO(html_body))
            except ValueError:
                continue
            saved = []
            for idx, df in enumerate(tables):
                if len(df) < 10 or df.shape[1] < 3:
                    continue
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = ["_".join(str(x).strip() for x in c if str(x) != "nan") for c in df.columns]
                else:
                    df.columns = [str(c).strip() for c in df.columns]
                cols_low = " ".join(df.columns).lower()
                if any(k in cols_low for k in ("scorer", "player", "goal", "season", "champion", "winner")):
                    fp = dest / f"table_{idx:02d}.parquet"
                    df.astype(str).to_parquet(fp, index=False)
                    saved.append({"title": title, "table": idx, "rows": len(df), "cols": list(df.columns)[:10]})
            if saved:
                (dest / "manifest.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")
                print(f"  [OK]   {slug} from '{title}': {len(saved)} table(s) -> {dest}")
                return
            time.sleep(0.3)
        print(f"  [MISS] {slug}: no matching scorer table found in top 3 hits")
    except Exception as exc:
        print(f"  [WARN] {slug} search retry failed: {exc}")


def run() -> None:
    # 1. Rest of reports/archive_inventory.txt (DATA FILES + PORTRAIT DIRECTORIES)
    print("=== [1/6] Data Files & Portrait Directories (from archive_inventory.txt) ===")
    inv = ROOT / "reports" / "archive_inventory.txt"
    if inv.exists():
        txt = inv.read_text(encoding="utf-8", errors="replace")
        marker = "=== DATA FILES"
        idx = txt.find(marker)
        print(txt[idx:] if idx >= 0 else txt[-6000:])
    else:
        print("  [MISS] reports/archive_inventory.txt")

    # 2. Retry missing Wikipedia scorer pages + inspect staged data/archive_v2/
    print("\n=== [2/6] Retry Missing Wikipedia Scorers & Inspect Staged Downloads ===")
    v2 = ROOT / "data" / "archive_v2"
    wiki_dir = v2 / "wiki_history"
    if wiki_dir.exists():
        for slug, q in [
            ("egy_scorers", "Egyptian Premier League top scorers list"),
            ("sau_scorers", "Saudi Pro League top scorers golden boot"),
        ]:
            mf = wiki_dir / slug / "manifest.json"
            if not mf.exists():
                retry_wiki_search(q, slug, wiki_dir)
            else:
                print(f"  [SKIP] {slug}: already saved")

        print("\n  --- Saved wiki_history manifests ---")
        for mf in sorted(wiki_dir.rglob("manifest.json")):
            rel = mf.relative_to(ROOT).as_posix()
            try:
                info = json.loads(mf.read_text(encoding="utf-8"))
                print(f"    {rel}: {json.dumps(info)[:500]}")
            except Exception as exc:
                print(f"    {rel}: [ERR] {exc}")

    # Inspect open_matchday_2627 CSVs
    om_dir = v2 / "open_matchday_2627"
    if om_dir.exists():
        csvs = sorted(om_dir.rglob("*.csv"))
        print(f"\n  --- open_matchday_2627: {len(csvs)} CSVs ---")
        for c in csvs[:12]:
            print(f"    {c.relative_to(om_dir).as_posix()} ({c.stat().st_size:,} B)")
        interesting = [
            c for c in csvs
            if any(k in c.name.lower() for k in ("premier", "england", "egypt", "saudi", "champions", "ucl", "laliga", "spain"))
        ]
        for c in interesting[:6]:
            first = c.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
            print(f"    [SAMPLE] {c.relative_to(om_dir).as_posix()}:")
            for ln in first:
                print(f"      {ln[:180]}")

    # Inspect openfootball_ucl
    ucl_dir = v2 / "openfootball_ucl"
    if ucl_dir.exists():
        files = sorted(p for p in ucl_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".txt", ".md", ".json"})
        print(f"\n  --- openfootball_ucl: {len(files)} files ---")
        for f in files[:25]:
            print(f"    {f.relative_to(ucl_dir).as_posix()}")

    # 3. Inspect existing PitchAtlas Archive data files (JSON/Parquet) + Neymar search + unique players
    print("\n=== [3/6] Existing Archive Data Schemas, Neymar Hits & Unique Players ===")
    skip = {"node_modules", ".next", ".git", "__pycache__", ".venv", "venv", "env", "archive_v2"}
    cand_files: list[Path] = []
    for base in (ROOT / "data", ROOT / "artifacts", ROOT / "frontend" / "public"):
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if any(part in skip or part.startswith("_") for part in p.parts):
                continue
            if p.is_file() and p.suffix.lower() in {".json", ".parquet", ".csv"}:
                low = p.as_posix().lower()
                if any(k in low for k in ("archive", "scorer", "award", "portrait", "champion", "standing", "ballon", "world", "match", "lake", "fixture")):
                    cand_files.append(p)

    print(f"  Candidate archive/match files found: {len(cand_files)}")
    for p in sorted(cand_files, key=lambda x: -x.stat().st_size)[:45]:
        rel = p.relative_to(ROOT).as_posix()
        sz = p.stat().st_size
        print(f"    {sz / 1024 / 1024:7.2f} MB  {rel}")

    # Deep probe JSON/Parquet files containing archive/scorers/awards/portraits
    try:
        import pandas as pd
    except Exception:
        pd = None

    unique_players: set[str] = set()
    neymar_hits: list[str] = []

    for p in sorted(cand_files):
        rel = p.relative_to(ROOT).as_posix()
        low = rel.lower()
        if p.stat().st_size > 25_000_000:
            continue
        if p.suffix.lower() == ".json" and any(k in low for k in ("archive", "scorer", "award", "portrait", "manifest", "ballon")):
            try:
                raw_txt = p.read_text(encoding="utf-8", errors="replace")
                if "neymar" in raw_txt.lower():
                    for m in re.finditer(r"neymar", raw_txt, flags=re.I):
                        snip = raw_txt[max(0, m.start() - 100): min(len(raw_txt), m.end() + 140)].replace("\n", " ")
                        neymar_hits.append(f"{rel}: ...{snip}...")
                        if len(neymar_hits) >= 12:
                            break
                obj = json.loads(raw_txt)
                if isinstance(obj, dict):
                    print(f"  [JSON dict] {rel} keys={list(obj.keys())[:15]}")
                    for k, v in obj.items():
                        if isinstance(v, list) and v and isinstance(v[0], dict):
                            print(f"    .{k}: len={len(v)} cols={list(v[0].keys())[:12]} sample={str(v[0])[:220]}")
                            for row in v:
                                for pk in ("player", "name", "scorer", "winner"):
                                    val = row.get(pk)
                                    if isinstance(val, str) and val.strip():
                                        unique_players.add(val.strip())
                elif isinstance(obj, list) and obj:
                    print(f"  [JSON list] {rel} len={len(obj)} sample={str(obj[0])[:220]}")
            except Exception as exc:
                print(f"  [ERR] {rel}: {exc}")

        elif p.suffix.lower() == ".parquet" and pd is not None and any(k in low for k in ("archive", "scorer", "award", "portrait", "standing", "champion", "ballon", "matches")):
            try:
                df = pd.read_parquet(p)
                print(f"  [PARQUET] {rel}: rows={len(df):,} cols={list(df.columns)[:16]}")
                if len(df) > 0:
                    print(f"    sample={json.dumps(df.head(1).to_dict(orient='records')[0], default=str)[:240]}")
                for pk in ("player", "scorer", "winner", "name", "player_name"):
                    if pk in df.columns:
                        vals = df[pk].dropna().astype(str).str.strip().unique().tolist()
                        unique_players.update(v for v in vals if v)
                        nm = [v for v in vals if "neymar" in v.lower()]
                        if nm:
                            sub = df[df[pk].astype(str).str.contains("neymar", case=False, na=False)].head(5)
                            neymar_hits.append(f"{rel} [{pk}]: {json.dumps(sub.to_dict(orient='records'), default=str)[:450]}")
            except Exception as exc:
                print(f"  [ERR] {rel}: {exc}")

    print(f"\n  [UNIQUE PLAYERS FOUND] {len(unique_players)} (sample 25: {sorted(unique_players)[:25]})")
    print(f"  [NEYMAR HITS] {len(neymar_hits)}")
    for h in neymar_hits[:12]:
        print(f"    -> {h}")

    # 4. Existing app/api.py archive/portrait/match routes
    print("\n=== [4/6] app/api.py Archive / Scorers / Portraits / Matches Routes ===")
    api_p = ROOT / "app" / "api.py"
    if api_p.exists():
        api_lines = api_p.read_text(encoding="utf-8", errors="replace").splitlines()
        hits = []
        for i, ln in enumerate(api_lines, 1):
            if "@app." in ln and any(k in ln.lower() for k in ("archive", "scorer", "award", "portrait", "champion", "world", "match", "player", "standing", "history")):
                hits.append(i)
                print(f"  L{i:4d}: {ln.strip()}")
        if hits:
            for ln_no in hits[:10]:
                print(f"\n  --- app/api.py snippet L{ln_no}-L{min(len(api_lines), ln_no + 22)} ---")
                for k in range(ln_no - 1, min(len(api_lines), ln_no + 22)):
                    if api_lines[k].strip():
                        print(f"    {k + 1:4d}: {api_lines[k][:170]}")

    # 5. Crest & Portrait frontend lookup files
    print("\n=== [5/6] Frontend Archive, Portrait & Badge Files ===")
    show_file("frontend/src/components/PlayerPortrait.tsx", 1, 220)
    show_file("frontend/src/lib/clubBadgeLookup.ts", 1, 180)
    show_file("frontend/src/app/archive/page.tsx", 1, 240)
    show_file("frontend/src/app/archive/page.tsx", 241, 520)

    sb = ROOT / "frontend/src/components/SportsBadges.tsx"
    if sb.exists():
        sbl = sb.read_text(encoding="utf-8", errors="replace").splitlines()
        print(f"\n  --- SportsBadges.tsx ({len(sbl)}L) matches for nassr/qad/hilal/alias ---")
        for i, ln in enumerate(sbl, 1):
            if any(k in ln.lower() for k in ("nassr", "qad", "hilal", "ittihad", "ahli", "alias", "saudi")):
                print(f"    {i:4d}: {ln[:170]}")

    # 6. Existing portrait/archive scripts
    print("\n=== [6/6] Existing Archive & Portrait Script Headers ===")
    show_file("scripts/fetch_season_portraits.py", 1, 120)
    show_file("scripts/enrich_modern_scorers_and_awards.py", 1, 120)
    show_file("src/pitchatlas/ingest/lakehouse.py", 1, 100)


def main() -> None:
    out_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path.home() / "Desktop" / "pitchatlas_archive_inspect.txt"
    )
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