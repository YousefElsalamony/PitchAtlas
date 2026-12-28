import json
from pathlib import Path
import pandas as pd

ROOT = Path(".")
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".next", "dist", "build"}

def scan_files():
    files = []
    for ext in ("*.parquet", "*.csv"):
        for p in ROOT.rglob(ext):
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            files.append(p)
    return sorted(files)

def summarize_df(p: Path):
    try:
        if p.suffix == ".parquet":
            df = pd.read_parquet(p)
        else:
            df = pd.read_csv(p, low_memory=False)
    except Exception as e:
        return {"file": str(p), "rows": -1, "err": str(e)[:80]}

    cols = list(df.columns)
    comp_col = next((c for c in ("comp_id", "competition_code", "competition", "league_code", "league", "Div", "tournament", "award_id") if c in cols), None)
    year_col = next((c for c in ("year_start", "year", "season_label", "season", "Season", "Date", "date", "match_date") if c in cols), None)

    min_y, max_y = "-", "-"
    if year_col:
        s = df[year_col].astype(str).str.extract(r"(18\d{2}|19\d{2}|20\d{2})")[0].dropna().astype(int)
        if not s.empty:
            min_y, max_y = int(s.min()), int(s.max())

    comps = {}
    if comp_col:
        vc = df[comp_col].astype(str).value_counts()
        comps = {k: int(v) for k, v in vc.head(20).items()}

    return {
        "file": str(p),
        "mb": round(p.stat().st_size / (1024 * 1024), 2),
        "rows": len(df),
        "years": f"{min_y}..{max_y}",
        "comp_col": comp_col or "-",
        "n_comps": int(df[comp_col].nunique()) if comp_col else 0,
        "top_comps": comps,
        "cols": cols[:12],
    }

def main():
    files = scan_files()
    print(f"Found {len(files)} CSV/Parquet files across PitchAtlas:\n")
    report = []
    for p in files:
        info = summarize_df(p)
        report.append(info)
        if "err" in info:
            print(f"[ERR] {info['file']} -> {info['err']}")
            continue
        print(f"{info['file']} | {info['mb']} MB | rows={info['rows']:,} | years={info['years']} | {info['comp_col']}({info['n_comps']})")
        if info["top_comps"]:
            preview = ", ".join(f"{k}:{v}" for k, v in list(info["top_comps"].items())[:10])
            print(f"    -> {preview}")

    # Deep check on Gold History gaps (UCL seasons, Awards coverage, Men vs Women)
    print("\n" + "=" * 70)
    print("GOLD HISTORY GAP CHECK (what the Frontend currently sees)")
    print("=" * 70)
    gold_dir = Path("artifacts/gold/history")
    for fname in ("editions.parquet", "season_standings_day1.parquet", "season_top_scorers.parquet", "awards_history.parquet"):
        gp = gold_dir / fname
        if not gp.exists():
            print(f"[MISSING GOLD] {gp}")
            continue
        gdf = pd.read_parquet(gp)
        ccol = next((c for c in ("comp_id", "award_id") if c in gdf.columns), None)
        scol = next((c for c in ("season_label", "year") if c in gdf.columns), None)
        print(f"\n>>> {fname}: {len(gdf):,} rows | cols={list(gdf.columns)}")
        if ccol and scol:
            grp = gdf.groupby(ccol)[scol].agg(["nunique", "min", "max"]).reset_index()
            print(grp.to_string(index=False))

    Path("data_inventory_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nSaved full JSON inventory to data_inventory_report.json")

if __name__ == "__main__":
    main()
