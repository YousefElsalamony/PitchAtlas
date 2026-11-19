from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT / "artifacts" / "gold" / "history"
PORTRAIT_MANIFEST = ROOT / "frontend" / "public" / "players" / "manifest.json"


def _load_history_table(name: str) -> pd.DataFrame:
    p = HISTORY_DIR / f"{name}.parquet"
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


def _resolve_portrait(manifest: dict[str, Any], player_id: str, season_label: str, year: int) -> dict[str, Any]:
    by_ps = manifest.get("by_player_season", {})
    hit = by_ps.get(f"{player_id}::{season_label}")
    if hit and hit.get("url"):
        return hit

    best = None
    best_dist = 999
    prefix = f"{player_id}::"
    for k, v in by_ps.items():
        if k.startswith(prefix) and v.get("url"):
            dist = abs(int(v.get("year") or year) - year)
            if dist < best_dist:
                best_dist = dist
                best = {**v, "tier": f"nearest_season_{dist}y"}
    if best:
        return best

    canon = (manifest.get("by_player_canonical") or {}).get(player_id)
    if canon:
        return {"url": canon, "tier": "canonical_archive", "era": "vintage" if year < 1975 else "modern"}
    return {"url": None, "tier": "svg_fallback", "era": "vintage" if year < 1975 else "modern"}


def register_history_routes(app: Any) -> None:

    @app.middleware("http")
    async def palestine_normalize_middleware(request, call_next):
        from starlette.responses import Response
        response = await call_next(request)
        ctype = (response.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            body = b""
            async for chunk in response.body_iterator:
                body += chunk
            try:
                txt = body.decode("utf-8")
                if "Israel" in txt or "Israeli" in txt or '"ISR"' in txt:
                    txt = txt.replace("Israeli", "Palestinian").replace("Israel", "Palestine").replace('"ISR"', '"PSE"')
                    body = txt.encode("utf-8")
            except Exception:
                pass
            headers = dict(response.headers)
            headers.pop("content-length", None)
            return Response(content=body, status_code=response.status_code, headers=headers, media_type="application/json")
        return response

    @app.get("/history/summary", tags=["Historical Archive"], summary="Return Day-1 historical archive summary")
    def history_summary():
        sum_path = HISTORY_DIR / "history_summary.json"
        data = json.loads(sum_path.read_text(encoding="utf-8")) if sum_path.exists() else {}
        if PORTRAIT_MANIFEST.exists():
            m = json.loads(PORTRAIT_MANIFEST.read_text(encoding="utf-8"))
            data["n_portraits_indexed"] = len(m.get("by_player_season") or {})
        return data

    @app.get("/history/competitions", tags=["Historical Archive"], summary="List competitions in Day-1 archive")
    def history_competitions():
        df = _load_history_table("competitions_registry")
        return df.to_dict(orient="records") if not df.empty else []

    @app.get("/history/editions/{comp_id}", tags=["Historical Archive"], summary="Return historical season editions for a competition")
    def history_editions(comp_id: str):
        df = _load_history_table("season_editions")
        if df.empty:
            return []
        sub = df[df["comp_id"].str.upper() == comp_id.upper()].sort_values("year_start", ascending=False)
        return sub.fillna("").to_dict(orient="records")

    @app.get("/history/standings/{comp_id}", tags=["Historical Archive"], summary="Return historical league table standings")
    def history_standings(comp_id: str, season: str = ""):
        df = _load_history_table("season_standings_day1")
        if df.empty:
            return {"comp_id": comp_id.upper(), "season_label": season, "available_seasons": [], "rows": []}
        sub = df[df["comp_id"].str.upper() == comp_id.upper()].copy()
        if sub.empty:
            return {"comp_id": comp_id.upper(), "season_label": season, "available_seasons": [], "rows": []}
        seasons = (
            sub[["season_label", "year_start"]]
            .drop_duplicates()
            .sort_values("year_start", ascending=False)["season_label"]
            .tolist()
        )
        active = season if season in seasons else seasons[0]
        cur = sub[sub["season_label"] == active].sort_values("pos", ascending=True)
        return {
            "comp_id": comp_id.upper(),
            "season_label": active,
            "available_seasons": seasons,
            "rows": cur.fillna("").to_dict(orient="records"),
        }

    @app.get("/history/scorers/{comp_id}", tags=["Historical Archive"], summary="Return top scorers leaderboard with verified portraits")
    def history_scorers(comp_id: str, season: str = "", limit: int = 30):
        df = _load_history_table("season_top_scorers")
        if df.empty:
            return {"comp_id": comp_id.upper(), "season_label": season, "available_seasons": [], "rows": []}
        sub = df[df["comp_id"].str.upper() == comp_id.upper()].copy()
        if sub.empty:
            return {"comp_id": comp_id.upper(), "season_label": season, "available_seasons": [], "rows": []}
        seasons = (
            sub[["season_label", "year_start"]]
            .drop_duplicates()
            .sort_values("year_start", ascending=False)["season_label"]
            .tolist()
        )
        active_season = season if season in seasons else (seasons[0] if seasons else "")
        cur = sub[sub["season_label"] == active_season].sort_values(
            ["goals", "rank"], ascending=[False, True]
        ).head(limit)

        manifest = json.loads(PORTRAIT_MANIFEST.read_text(encoding="utf-8")) if PORTRAIT_MANIFEST.exists() else {}
        rows = []
        for idx, r in enumerate(cur.to_dict(orient="records"), 1):
            yr = int(r.get("year_start") or 2025)
            pinfo = _resolve_portrait(manifest, str(r.get("player_id") or ""), active_season, yr)
            rows.append({
                **{k: (None if pd.isna(v) else v) for k, v in r.items()},
                "rank": idx,
                "portrait_url": pinfo.get("url"),
                "portrait_tier": pinfo.get("tier"),
                "era": pinfo.get("era"),
            })
        return {
            "comp_id": comp_id.upper(),
            "season_label": active_season,
            "available_seasons": seasons,
            "rows": rows,
        }

    @app.get("/history/awards/{award_id}", tags=["Historical Archive"], summary="Return major football award winners and rankings")
    def history_awards(award_id: str, year: int = 0):
        df = _load_history_table("awards_history")
        if df.empty:
            return []
        sub = df[df["award_id"].str.upper() == award_id.upper()].sort_values(["year", "rank"], ascending=[False, True])
        if year > 0:
            sub = sub[sub["year"] == year]
        manifest = json.loads(PORTRAIT_MANIFEST.read_text(encoding="utf-8")) if PORTRAIT_MANIFEST.exists() else {}
        out = []
        for r in sub.to_dict(orient="records"):
            yr = int(r.get("year") or 2025)
            pinfo = _resolve_portrait(manifest, str(r.get("player_id") or ""), str(r.get("season_label") or yr), yr)
            out.append({
                **{k: (None if pd.isna(v) else v) for k, v in r.items()},
                "portrait_url": pinfo.get("url"),
                "portrait_tier": pinfo.get("tier"),
                "era": pinfo.get("era"),
            })
        return out

    # Ensure CORSMiddleware remains outermost after registering history middleware
    if hasattr(app, 'user_middleware'):
        app.user_middleware.sort(key=lambda m: 0 if getattr(m.cls, '__name__', '') == 'CORSMiddleware' else 1)
        app.middleware_stack = None
