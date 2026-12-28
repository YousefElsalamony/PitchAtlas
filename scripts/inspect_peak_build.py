from __future__ import annotations

import contextlib
import io
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "artifacts" / "simulation"
SRC = ROOT / "frontend" / "src"


def run_inspect() -> None:
    print("=== [1/4] Simulation Parquet Schemas & SP1/E0 Samples ===")
    if SIM.exists():
        print(f"  All files in artifacts/simulation: {sorted(p.name for p in SIM.iterdir())}")
    else:
        print(f"  [MISS] directory {SIM}")

    try:
        import pandas as pd
    except Exception as exc:
        print(f"  [ERR] pandas import failed: {exc}")
        pd = None

    if pd is not None:
        for fn in [
            "live_position_distributions.parquet",
            "live_at_stake.parquet",
            "live_dc_params.parquet",
            "live_remaining_fixtures.parquet",
            "live_season_simulations.parquet",
        ]:
            p = SIM / fn
            if not p.exists():
                print(f"  [MISS] {fn}")
                continue
            try:
                df = pd.read_parquet(p)
                dtypes = {k: str(v) for k, v in df.dtypes.items()}
                print(f"\n  [{fn}] rows={len(df)} | cols={list(df.columns)}")
                print(f"    dtypes: {dtypes}")
                sub = df[df["league_code"].isin(["SP1", "E0"])] if "league_code" in df.columns else df
                if len(sub) == 0:
                    sub = df
                print(f"    sample (2 rows): {json.dumps(sub.head(2).to_dict(orient='records'), default=str)}")

                if fn == "live_at_stake.parquet":
                    if "objective" in df.columns:
                        print(f"    objectives: {sorted(df['objective'].dropna().astype(str).unique().tolist())}")
                    swing_cols = [c for c in df.columns if any(k in c.lower() for k in ("swing", "leverage", "stake", "delta"))]
                    n_lg = df["league_code"].nunique() if "league_code" in df.columns else "?"
                    print(f"    swing_cols={swing_cols} | leagues={n_lg}")
                    if swing_cols:
                        sc = swing_cols[0]
                        top = df.sort_values(sc, ascending=False).head(3)
                        print(f"    top3 by {sc}: {json.dumps(top.to_dict(orient='records'), default=str)}")

                if fn == "live_position_distributions.parquet":
                    pos_cols = [c for c in df.columns if any(k in c.lower() for k in ("pos", "rank", "prob", "p_"))]
                    n_lg = df["league_code"].nunique() if "league_code" in df.columns else "?"
                    print(f"    pos_cols={pos_cols} | leagues={n_lg}")

                if fn == "live_dc_params.parquet":
                    n_lg = df["league_code"].nunique() if "league_code" in df.columns else "?"
                    sp1_n = len(df[df["league_code"] == "SP1"]) if "league_code" in df.columns else "?"
                    print(f"    leagues={n_lg} | SP1 rows={sp1_n}")
                    if "team" in df.columns and "league_code" in df.columns:
                        print(f"    SP1 clubs sample: {df[df['league_code'] == 'SP1']['team'].head(5).tolist()}")

                if fn == "live_remaining_fixtures.parquet":
                    n_lg = df["league_code"].nunique() if "league_code" in df.columns else "?"
                    sp1_n = len(df[df["league_code"] == "SP1"]) if "league_code" in df.columns else "?"
                    print(f"    leagues={n_lg} | SP1 rows={sp1_n}")
            except Exception as exc:
                print(f"  [ERR] failed reading {fn}: {exc}")

    print("\n=== [2/4] Existing /simulation/* routes in app/api.py ===")
    api_path = ROOT / "app" / "api.py"
    if not api_path.exists():
        print(f"  [MISS] {api_path}")
    else:
        api_lines = api_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for i, ln in enumerate(api_lines, 1):
            if "@app." in ln and ("simulation" in ln.lower() or "live" in ln.lower()):
                print(f"  L{i:4d}: {ln.strip()}")
        sim_hits = [i for i, ln in enumerate(api_lines) if "@app." in ln and "/simulation/live" in ln]
        if sim_hits:
            lo = max(0, sim_hits[0] - 2)
            hi = min(len(api_lines), sim_hits[-1] + 22)
            print(f"  --- app/api.py L{lo + 1}-L{hi} (compact) ---")
            for k in range(lo, hi):
                if api_lines[k].strip():
                    print(f"    {k + 1:4d}: {api_lines[k][:180]}")
        for i, ln in enumerate(api_lines, 1):
            if ln.startswith("class LiveLeagueRow"):
                print(f"\n  --- app/api.py:{i} LiveLeagueRow ---")
                for k in range(i - 1, min(len(api_lines), i + 25)):
                    if api_lines[k].strip():
                        print(f"    {k + 1:4d}: {api_lines[k]}")

    print("\n=== [3/4] Frontend Component Slices ===")

    def show(rel: str, lo: int, hi: int) -> None:
        p = ROOT / rel
        if not p.exists():
            print(f"\n  [MISS] {rel}")
            return
        ls = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        print(f"\n  --- {rel} ({len(ls)}L) [{lo}-{min(hi, len(ls))}] ---")
        for k in range(max(0, lo - 1), min(len(ls), hi)):
            if ls[k].strip():
                print(f"    {k + 1:4d}: {ls[k]}")

    show("frontend/src/components/LeagueTwinDesk.tsx", 1, 330)
    show("frontend/src/components/LiveSimulationDesk.tsx", 1, 430)
    show("frontend/src/app/simulation/live/page.tsx", 1, 260)
    show("frontend/src/components/ReportReader.tsx", 190, 420)

    print("\n=== [4/4] globals.css + Header/Footer class anchors ===")
    gcss = SRC / "app" / "globals.css"
    if gcss.exists():
        gl = gcss.read_text(encoding="utf-8", errors="ignore").splitlines()
        has_print = any("@media print" in x for x in gl)
        print(f"  globals.css ({len(gl)}L) has @media print={has_print}")
        for k in range(max(0, len(gl) - 45), len(gl)):
            if gl[k].strip():
                print(f"    {k + 1:4d}: {gl[k]}")

    for comp in ("SiteHeader.tsx", "SiteFooter.tsx"):
        cp = SRC / "components" / comp
        if cp.exists():
            cl = cp.read_text(encoding="utf-8", errors="ignore").splitlines()
            for k, ln in enumerate(cl, 1):
                if "<header" in ln or "<footer" in ln:
                    print(f"  {comp}:L{k}: {ln.strip()}")


def main() -> None:
    out_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path.home() / "Desktop" / "pitchatlas_inspect.txt"
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            run_inspect()
        except Exception:
            traceback.print_exc(file=buf)
    text = buf.getvalue()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    n_lines = text.count("\n")
    print(f"[OK] Saved -> {out_path} ({out_path.stat().st_size:,} bytes, {n_lines} lines)")


if __name__ == "__main__":
    main()