from __future__ import annotations
import io, json, time, zipfile
from pathlib import Path
import pandas as pd
import requests

OUT = Path("data/archive_v2")
OUT.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "PitchAtlasArchiveBuilder/1.0 (local research project; contact: local)"
}

def download_stream(url: str, dest: Path, label: str):
    if dest.exists() and dest.stat().st_size > 1_000_000:
        print(f"[SKIP] {label} already downloaded ({dest.stat().st_size/1024/1024:.1f} MB)")
        return True
    print(f"[GET]  {label} -> {dest.name} ...")
    try:
        with requests.get(url, headers=HEADERS, stream=True, timeout=180) as r:
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            total = 0
            with tmp.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if chunk:
                        f.write(chunk)
                        total += len(chunk)
            tmp.replace(dest)
        print(f"[OK]   {label}: {total/1024/1024:.1f} MB")
        return True
    except Exception as exc:
        print(f"[WARN] {label} failed: {exc}")
        return False

def fetch_wiki_tables(page_title: str, slug: str):
    url = "https://en.wikipedia.org/w/api.php"
    params = {
        "action": "parse",
        "page": page_title,
        "prop": "text",
        "format": "json",
        "redirects": 1,
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=45)
        r.raise_for_status()
        html_body = r.json()["parse"]["text"]["*"]
        tables = pd.read_html(io.StringIO(html_body))
        saved = []
        dest_dir = OUT / "wiki_history" / slug
        dest_dir.mkdir(parents=True, exist_ok=True)
        for i, df in enumerate(tables):
            if len(df) >= 10 and df.shape[1] >= 3:
                # Flatten MultiIndex columns if present
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = ["_".join(str(x).strip() for x in col if str(x) != "nan") for col in df.columns]
                else:
                    df.columns = [str(c).strip() for c in df.columns]
                df = df.astype(str)
                fp = dest_dir / f"table_{i:02d}.parquet"
                df.to_parquet(fp, index=False)
                saved.append({"table": i, "rows": len(df), "cols": list(df.columns)[:8]})
        (dest_dir / "manifest.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")
        print(f"[OK]   Wikipedia '{page_title}': saved {len(saved)} large tables -> {dest_dir}")
    except Exception as exc:
        print(f"[WARN] Wikipedia '{page_title}' failed: {exc}")
    time.sleep(0.4)

def main():
    # 1. Deep multi-decade Transfermarkt DuckDB (through July 6, 2026)
    tm_url = "https://pub-e682421888d945d684bcae8890b0ec0.r2.dev/data/transfermarkt-datasets.duckdb"
    tm_ok = download_stream(tm_url, OUT / "transfermarkt-datasets.duckdb", "transfermarkt-datasets.duckdb")

    # 2. 2026/27 daily CSV bundle (post-July 2026 through Dec 2026)
    om_zip = OUT / "open-matchday-2627.zip"
    if download_stream("https://github.com/oladeeayo/open-matchday/archive/refs/heads/master.zip", om_zip, "open-matchday (2026/27)"):
        extract_dir = OUT / "open_matchday_2627"
        extract_dir.mkdir(exist_ok=True)
        with zipfile.ZipFile(om_zip) as zf:
            csvs = [m for m in zf.namelist() if m.endswith(".csv") and "/data/" in m]
            for m in csvs:
                zf.extract(m, extract_dir)
        print(f"[OK]   Extracted {len(csvs)} CSV files into {extract_dir}")

    # 3. CC0 openfootball Champions League (2011/12 - 2025/26)
    cl_zip = OUT / "openfootball-ucl.zip"
    if download_stream("https://github.com/openfootball/champions-league/archive/refs/heads/master.zip", cl_zip, "openfootball/champions-league"):
        cl_dir = OUT / "openfootball_ucl"
        cl_dir.mkdir(exist_ok=True)
        with zipfile.ZipFile(cl_zip) as zf:
            zf.extractall(cl_dir)
        print(f"[OK]   Extracted openfootball UCL -> {cl_dir}")

    # 4. Day-1 historical seasons, champions & top scorers from Wikipedia API
    wiki_pages = [
        ("List of European Cup and UEFA Champions League finals", "ucl_finals"),
        ("List of UEFA Champions League top scorers", "ucl_scorers"),
        ("Egyptian Premier League", "egy_league"),
        ("List of Egyptian Premier League top scorers", "egy_scorers"),
        ("Saudi Pro League", "sau_league"),
        ("Saudi Pro League Golden Boot", "sau_scorers"),
        ("Ballon d'Or", "ballon_dor"),
    ]
    for title, slug in wiki_pages:
        fetch_wiki_tables(title, slug)

    # 5. Export quick summary of Transfermarkt tables if downloaded
    if tm_ok:
        import duckdb
        con = duckdb.connect(str(OUT / "transfermarkt-datasets.duckdb"), read_only=True)
        tables = con.execute("SHOW TABLES").fetchall()
        print("\n=== TRANSFERMARKT DUCKDB SUMMARY ===")
        for (t,) in tables:
            cnt = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"  {t:22s} {cnt:>10,} rows")
        con.close()

    print("\n=== BACKFILL STAGING COMPLETE -> data/archive_v2/ ===")

if __name__ == "__main__":
    main()
