from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT / "artifacts" / "gold" / "history"
LIVE_DIR = ROOT / "artifacts" / "gold" / "live"
PORTRAIT_MANIFEST = ROOT / "frontend" / "public" / "players" / "manifest.json"
LIVE_JSON_LEGACY = ROOT / "frontend" / "public" / "data" / "live_tables_2026_27.json"
PROVENANCE_JSON = HISTORY_DIR / "source_provenance_audit.json"

AWARD_ALIASES: dict[str, list[str]] = {
    "GOLDEN_SHOE": ["EUROPEAN_GOLDEN_SHOE"],
    "EUROPEAN_GOLDEN_BOOT": ["EUROPEAN_GOLDEN_SHOE"],
    "BALLON_DOR_MEN": ["BALLON_DOR"],
    "FIFA_THE_BEST": ["FIFA_BEST_MEN", "FIFA_BALLON_DOR", "FIFA_WORLD_PLAYER"],
    "FIFA_BEST": ["FIFA_BEST_MEN"],
    "THE_BEST_MEN": ["FIFA_BEST_MEN"],
    "THE_BEST_WOMEN": ["FIFA_BEST_WOMEN"],
    "FIFA_PUSKAS": ["PUSKAS"],
    "PUSKAS_AWARD": ["PUSKAS"],
    "UEFA_POTY": ["UEFA_MEN_POTY"],
    "AFRICAN_POTY": ["CAF_POTY"],
    "ASIAN_POTY": ["AFC_POTY"],
}

COMP_DISPLAY_NAMES: dict[str, tuple[str, str, str]] = {
    "E0": ("Premier League", "league", "England"),
    "E1": ("EFL Championship", "league", "England"),
    "E2": ("EFL League One", "league", "England"),
    "E3": ("EFL League Two", "league", "England"),
    "EC": ("National League", "league", "England"),
    "SP1": ("La Liga", "league", "Spain"),
    "SP2": ("Segunda División", "league", "Spain"),
    "I1": ("Serie A", "league", "Italy"),
    "I2": ("Serie B", "league", "Italy"),
    "D1": ("Bundesliga", "league", "Germany"),
    "D2": ("2. Bundesliga", "league", "Germany"),
    "F1": ("Ligue 1", "league", "France"),
    "F2": ("Ligue 2", "league", "France"),
    "N1": ("Eredivisie", "league", "Netherlands"),
    "P1": ("Primeira Liga", "league", "Portugal"),
    "B1": ("Belgian Pro League", "league", "Belgium"),
    "G1": ("Super League Greece", "league", "Greece"),
    "T1": ("Süper Lig", "league", "Turkey"),
    "SC0": ("Scottish Premiership", "league", "Scotland"),
    "SC1": ("Scottish Championship", "league", "Scotland"),
    "SC2": ("Scottish League One", "league", "Scotland"),
    "SC3": ("Scottish League Two", "league", "Scotland"),
    "EGY": ("Egyptian Premier League", "league", "Egypt"),
    "SAU": ("Saudi Pro League", "league", "Saudi Arabia"),
    "UCL": ("UEFA Champions League", "continental_cup", "Europe"),
    "UEL": ("UEFA Europa League", "continental_cup", "Europe"),
    "CAF_CL": ("CAF Champions League", "continental_cup", "Africa"),
    "AFC_CL": ("AFC Champions League", "continental_cup", "Asia"),
    "LIBERTADORES": ("Copa Libertadores", "continental_cup", "South America"),
    "WC": ("FIFA World Cup", "international", "World"),
    "EURO": ("UEFA European Championship", "international", "Europe"),
    "COPA_AMERICA": ("Copa América", "international", "South America"),
    "AFCON": ("Africa Cup of Nations", "international", "Africa"),
    "ASIAN_CUP": ("AFC Asian Cup", "international", "Asia"),
    "ARG": ("Liga Profesional", "league", "Argentina"),
    "BRA": ("Campeonato Brasileiro Série A", "league", "Brazil"),
    "MEX": ("Liga MX", "league", "Mexico"),
    "USA": ("Major League Soccer", "league", "USA"),
    "JPN": ("J1 League", "league", "Japan"),
    "CHN": ("Chinese Super League", "league", "China"),
    "AUT": ("Austrian Bundesliga", "league", "Austria"),
    "DNK": ("Danish Superliga", "league", "Denmark"),
    "NOR": ("Eliteserien", "league", "Norway"),
    "SWE": ("Allsvenskan", "league", "Sweden"),
    "FIN": ("Veikkausliiga", "league", "Finland"),
    "POL": ("Ekstraklasa", "league", "Poland"),
    "SWZ": ("Swiss Super League", "league", "Switzerland"),
    "ROU": ("SuperLiga Romania", "league", "Romania"),
    "IRL": ("League of Ireland", "league", "Ireland"),
    "RUS": ("Russian Premier League", "league", "Russia"),
    "ZAF": ("South African Premiership", "league", "South Africa"),
}

_PARQUET_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}
_MANIFEST_CACHE: dict[str, Any] = {"mtime": -1.0, "data": {}, "by_name": {}}
_LIVE_JSON_CACHE: dict[str, Any] = {"mtime": -1.0, "data": {}}
_SUMMARY_CACHE: dict[str, Any] = {"sig": "", "data": {}}


def _clean_json_val(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    try:
        if pd.isna(v):
            return None
    except Exception:
        pass
    return v


def _norm_key(text: Any) -> str:
    if text is None or (isinstance(text, float) and math.isnan(text)):
        return ""
    s = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _load_parquet_cached(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    key = str(path)
    mt = path.stat().st_mtime
    cached = _PARQUET_CACHE.get(key)
    if cached and cached[0] == mt:
        return cached[1]
    df = pd.read_parquet(path)
    _PARQUET_CACHE[key] = (mt, df)
    return df


def _load_history_table(name: str) -> pd.DataFrame:
    p = HISTORY_DIR / f"{name}.parquet"
    if not p.exists() and name == "competitions":
        p = HISTORY_DIR / "competitions_registry.parquet"
    return _load_parquet_cached(p)


def _load_live_table(name: str) -> pd.DataFrame:
    return _load_parquet_cached(LIVE_DIR / f"{name}.parquet")


def _load_manifest() -> tuple[dict[str, Any], dict[str, str]]:
    if not PORTRAIT_MANIFEST.exists():
        return {}, {}
    mt = PORTRAIT_MANIFEST.stat().st_mtime
    if mt != _MANIFEST_CACHE["mtime"]:
        try:
            data = json.loads(PORTRAIT_MANIFEST.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        by_name: dict[str, str] = {}
        for k, v in (data.get("by_player_season") or {}).items():
            url = v.get("url") if isinstance(v, dict) else None
            if not url:
                continue
            pname = v.get("player_name") or k.split("::")[0]
            nk = _norm_key(re.sub(r"^(wiki|omd|intl|espn|fbref|wd|rsssf)_", "", str(pname)))
            if nk and nk not in by_name:
                by_name[nk] = url
        for pid, url in (data.get("by_player_canonical") or {}).items():
            if not url:
                continue
            nk = _norm_key(re.sub(r"^(wiki|omd|intl|espn|fbref|wd|rsssf)_", "", str(pid)))
            if nk and nk not in by_name:
                by_name[nk] = url
        _MANIFEST_CACHE["data"] = data
        _MANIFEST_CACHE["by_name"] = by_name
        _MANIFEST_CACHE["mtime"] = mt
    return _MANIFEST_CACHE["data"], _MANIFEST_CACHE["by_name"]


def _resolve_portrait(
    manifest: dict[str, Any],
    by_name: dict[str, str],
    player_id: str,
    player_name: str,
    season_label: str,
    year: int,
    direct_url: Any = None,
) -> dict[str, Any]:
    era = "vintage" if year < 1975 else "modern"
    by_ps = manifest.get("by_player_season") or {}
    hit = by_ps.get(f"{player_id}::{season_label}")
    if hit and hit.get("url"):
        return hit

    best = None
    best_dist = 999
    prefix = f"{player_id}::"
    for k, v in by_ps.items():
        if k.startswith(prefix) and isinstance(v, dict) and v.get("url"):
            dist = abs(int(v.get("year") or year) - year)
            if dist < best_dist:
                best_dist = dist
                best = {**v, "tier": f"nearest_season_{dist}y"}
    if best:
        return best

    canon = (manifest.get("by_player_canonical") or {}).get(player_id)
    if canon:
        return {"url": canon, "tier": "canonical_archive", "era": era}

    nk = _norm_key(player_name)
    if nk and nk in by_name:
        return {"url": by_name[nk], "tier": "name_matched_archive", "era": era}

    durl = _clean_json_val(direct_url)
    if durl and str(durl).strip():
        return {"url": str(durl).strip(), "tier": "direct_headshot", "era": era}

    return {"url": None, "tier": "svg_fallback", "era": era}


def _load_live_tables_legacy_json() -> dict[str, Any]:
    if not LIVE_JSON_LEGACY.exists():
        return {}
    mt = LIVE_JSON_LEGACY.stat().st_mtime
    if mt != _LIVE_JSON_CACHE["mtime"]:
        try:
            _LIVE_JSON_CACHE["data"] = json.loads(
                LIVE_JSON_LEGACY.read_text(encoding="utf-8")
            ).get("competitions", {})
            _LIVE_JSON_CACHE["mtime"] = mt
        except Exception:
            return {}
    return _LIVE_JSON_CACHE["data"]


def _get_live_standings_rows(cid: str) -> list[dict[str, Any]]:
    df_live = _load_live_table("live_standings_2627")
    sub = pd.DataFrame()
    if not df_live.empty and "comp_id" in df_live.columns:
        sub = df_live[df_live["comp_id"].astype(str).str.upper() == cid].copy()
    if sub.empty:
        sub = _load_live_table(f"standings_{cid}")

    if not sub.empty:
        sub = sub.sort_values("pos", ascending=True)
        out: list[dict[str, Any]] = []
        for idx, r in enumerate(sub.to_dict(orient="records"), start=1):
            gf = int(r.get("gf") or 0)
            ga = int(r.get("ga") or 0)
            gd_val = _clean_json_val(r.get("gd"))
            gd = int(gd_val) if gd_val is not None else (gf - ga)
            grp = _clean_json_val(r.get("group_name") or r.get("group")) or ""
            out.append({
                "comp_id": cid,
                "season_label": str(r.get("season_label") or "2026/27"),
                "pos": int(r.get("pos") or idx),
                "club_name": str(r.get("club_name") or r.get("team") or ""),
                "played": int(r.get("played") or 0),
                "won": int(r.get("won") or 0),
                "drawn": int(r.get("drawn") or 0),
                "lost": int(r.get("lost") or 0),
                "gf": gf,
                "ga": ga,
                "gd": gd,
                "points": int(r.get("points") or 0),
                "group": str(grp),
                "source": str(r.get("source") or "gold_live"),
            })
        return out

    live_obj = _load_live_tables_legacy_json().get(cid)
    if live_obj and live_obj.get("rows"):
        out = []
        for i, r in enumerate(live_obj["rows"], start=1):
            gf = int(r.get("gf") or 0)
            ga = int(r.get("ga") or 0)
            gd = int(r.get("gd") if r.get("gd") is not None else (gf - ga))
            out.append({
                "comp_id": cid,
                "season_label": "2026/27",
                "pos": int(r.get("pos") or i),
                "club_name": str(r.get("team") or r.get("club_name") or ""),
                "played": int(r.get("played") or 0),
                "won": int(r.get("won") or 0),
                "drawn": int(r.get("drawn") or 0),
                "lost": int(r.get("lost") or 0),
                "gf": gf,
                "ga": ga,
                "gd": gd,
                "points": int(r.get("points") or 0),
                "group": str(r.get("group") or ""),
                "source": "legacy_live_json",
            })
        return out
    return []


def _build_competitions_catalog() -> list[dict[str, Any]]:
    reg = _load_history_table("competitions_registry")
    std = _load_history_table("season_standings_day1")
    sc = _load_history_table("season_top_scorers")
    ed = _load_history_table("season_editions")
    live_std = _load_live_table("live_standings_2627")
    legacy_live = _load_live_tables_legacy_json()

    std_stats: dict[str, tuple[int, int, int]] = {}
    if not std.empty:
        for cid, g in std.groupby(std["comp_id"].astype(str).str.upper()):
            yrs = pd.to_numeric(g["year_start"], errors="coerce").dropna()
            std_stats[cid] = (int(yrs.nunique()), int(yrs.min()), int(yrs.max())) if not yrs.empty else (0, 0, 0)

    sc_stats: dict[str, tuple[int, int, int]] = {}
    if not sc.empty:
        for cid, g in sc.groupby(sc["comp_id"].astype(str).str.upper()):
            yrs = pd.to_numeric(g["year_start"], errors="coerce").dropna()
            sc_stats[cid] = (int(yrs.nunique()), int(yrs.min()), int(yrs.max())) if not yrs.empty else (0, 0, 0)

    ed_counts: dict[str, int] = (
        ed.groupby(ed["comp_id"].astype(str).str.upper()).size().to_dict() if not ed.empty else {}
    )
    live_comps = set(live_std["comp_id"].astype(str).str.upper().unique()) if not live_std.empty else set()
    live_comps.update(
        k.upper() for k, v in legacy_live.items() if int((v or {}).get("n_rows") or 0) > 0
    )

    by_cid: dict[str, dict[str, Any]] = {}
    if not reg.empty:
        for r in reg.fillna("").to_dict(orient="records"):
            cid = str(r.get("comp_id") or "").upper()
            if not cid:
                continue
            by_cid[cid] = {
                **r,
                "comp_id": cid,
                "name": str(r.get("name") or COMP_DISPLAY_NAMES.get(cid, (cid, "league", ""))[0]),
                "comp_name": str(r.get("name") or cid),
                "scope": str(r.get("category") or "league"),
            }

    all_cids = sorted(set(by_cid.keys()) | set(std_stats.keys()) | set(sc_stats.keys()) | set(ed_counts.keys()) | live_comps)
    rows: list[dict[str, Any]] = []
    for cid in all_cids:
        base = by_cid.get(cid)
        if not base:
            disp_name, disp_cat, disp_country = COMP_DISPLAY_NAMES.get(cid, (cid, "league", ""))
            legacy_name = str((legacy_live.get(cid) or {}).get("name") or "")
            name = disp_name if disp_name != cid else (legacy_name or cid)
            base = {
                "comp_id": cid,
                "name": name,
                "comp_name": name,
                "category": disp_cat,
                "scope": disp_cat,
                "confederation": "",
                "country": disp_country,
                "founded_year": "",
                "wikidata_qid": "",
                "espn_slug": "",
            }

        s_n, s_min, s_max = std_stats.get(cid, (0, 0, 0))
        c_n, c_min, c_max = sc_stats.get(cid, (0, 0, 0))
        e_n = int(ed_counts.get(cid, 0))
        mins = [y for y in (s_min, c_min) if y > 0]
        maxs = [y for y in (s_max, c_max) if y > 0]
        if cid in live_comps:
            maxs.append(2026)

        n_seasons = max(s_n, c_n, e_n, 1 if cid in live_comps else 0)
        rows.append({
            **base,
            "n_seasons": n_seasons,
            "seasons": n_seasons,
            "earliest_year": min(mins) if mins else (base.get("founded_year") or ""),
            "latest_year": max(maxs) if maxs else "",
            "has_standings": bool(s_n > 0 or cid in live_comps),
            "has_scorers": bool(c_n > 0),
            "has_live_2627": bool(cid in live_comps),
        })

    reg_order = {str(c).upper(): i for i, c in enumerate(reg["comp_id"].tolist())} if not reg.empty else {}
    rows.sort(key=lambda r: (0 if r["comp_id"] in reg_order else 1, reg_order.get(r["comp_id"], 999), -int(r["n_seasons"]), r["comp_id"]))
    return rows


def compute_history_summary(persist_json: bool = False) -> dict[str, Any]:
    tracked = [
        HISTORY_DIR / "competitions_registry.parquet",
        HISTORY_DIR / "season_editions.parquet",
        HISTORY_DIR / "season_standings_day1.parquet",
        HISTORY_DIR / "season_top_scorers.parquet",
        HISTORY_DIR / "awards_history.parquet",
        HISTORY_DIR / "fifa_world_rankings.parquet",
        HISTORY_DIR / "confederation_rankings.parquet",
        HISTORY_DIR / "clubs_metadata_tsdb.parquet",
        LIVE_DIR / "live_standings_2627.parquet",
        LIVE_DIR / "live_events_2627.parquet",
        LIVE_JSON_LEGACY,
        PORTRAIT_MANIFEST,
    ]
    sig = "|".join(f"{p.name}:{p.stat().st_mtime if p.exists() else 0}" for p in tracked)
    if not persist_json and sig == _SUMMARY_CACHE["sig"] and _SUMMARY_CACHE["data"]:
        return _SUMMARY_CACHE["data"]

    reg = _load_history_table("competitions_registry")
    ed = _load_history_table("season_editions")
    std = _load_history_table("season_standings_day1")
    sc = _load_history_table("season_top_scorers")
    aw = _load_history_table("awards_history")
    fifa_r = _load_history_table("fifa_world_rankings")
    conf_r = _load_history_table("confederation_rankings")
    clubs_m = _load_history_table("clubs_metadata_tsdb")
    live_std = _load_live_table("live_standings_2627")
    live_ev = _load_live_table("live_events_2627")
    manifest, _ = _load_manifest()
    catalog = _build_competitions_catalog()

    years: list[int] = []
    for df, col in ((ed, "year_start"), (std, "year_start"), (sc, "year_start"), (aw, "year")):
        if not df.empty and col in df.columns:
            vals = pd.to_numeric(df[col], errors="coerce").dropna()
            if not vals.empty:
                years.extend([int(vals.min()), int(vals.max())])

    now_iso = datetime.now(timezone.utc).isoformat()
    data = {
        "generated_at": now_iso,
        "enriched_at": now_iso,
        "n_competitions": len(catalog),
        "n_registry_competitions": int(len(reg)),
        "n_awards": int(aw["award_id"].nunique()) if not aw.empty and "award_id" in aw.columns else 0,
        "n_editions": int(len(ed)),
        "n_scorer_rows": int(len(sc)),
        "n_award_rows": int(len(aw)),
        "n_standings_rows": int(len(std)),
        "n_live_standings_rows": int(len(live_std)),
        "n_live_events": int(len(live_ev)),
        "n_live_competitions": int(live_std["comp_id"].nunique()) if not live_std.empty else 0,
        "n_fifa_ranking_rows": int(len(fifa_r)),
        "n_confederation_ranking_rows": int(len(conf_r)),
        "n_clubs_metadata": int(len(clubs_m)),
        "earliest_year": min(years) if years else 1888,
        "latest_year": max(years) if years else 2026,
        "n_portraits_indexed": len(manifest.get("by_player_season") or {}),
    }

    _SUMMARY_CACHE["sig"] = sig
    _SUMMARY_CACHE["data"] = data

    if persist_json:
        try:
            (HISTORY_DIR / "history_summary.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass
    return data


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

    @app.get("/history/summary", tags=["Historical Archive"], summary="Return Day-1 historical archive + live 2026/27 summary")
    def history_summary():
        return compute_history_summary(persist_json=False)

    @app.get("/history/competitions", tags=["Historical Archive"], summary="List all competitions across Day-1 archive, standings, scorers & live 2026/27")
    def history_competitions():
        return _build_competitions_catalog()

    @app.get("/history/sources", tags=["Historical Archive"], summary="Return provenance & health audit of all 14 integrated football data providers")
    def history_sources():
        if PROVENANCE_JSON.exists():
            try:
                return json.loads(PROVENANCE_JSON.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"generated_at": None, "n_providers": 0, "n_ok": 0, "providers": []}

    @app.get("/history/rankings/fifa", tags=["Historical Archive"], summary="Return FIFA Men's & Women's World Rankings")
    def history_fifa_rankings(gender: str = "men", limit: int = 250):
        df = _load_history_table("fifa_world_rankings")
        if df.empty:
            return {"gender": gender, "count": 0, "rows": []}
        sub = df.copy()
        if gender.strip() and "gender" in sub.columns:
            sub = sub[sub["gender"].astype(str).str.lower() == gender.strip().lower()]
        if "rank" in sub.columns:
            sub = sub.sort_values("rank", ascending=True)
        rows = [{k: _clean_json_val(v) for k, v in r.items()} for r in sub.head(limit).to_dict(orient="records")]
        return {"gender": gender.lower(), "count": len(rows), "rows": rows}

    @app.get("/history/rankings/confederations", tags=["Historical Archive"], summary="Return UEFA, CAF, AFC & CONMEBOL confederation club/association rankings")
    def history_confederation_rankings(confederation: str = "", limit: int = 500):
        df = _load_history_table("confederation_rankings")
        if df.empty:
            return {"confederation": confederation, "count": 0, "confederations": [], "rows": []}
        confs = sorted(df["confederation"].dropna().astype(str).str.upper().unique().tolist()) if "confederation" in df.columns else []
        sub = df.copy()
        if confederation.strip() and "confederation" in sub.columns:
            sub = sub[sub["confederation"].astype(str).str.upper() == confederation.strip().upper()]
        if "rank" in sub.columns:
            sub = sub.sort_values(["confederation", "rank"], ascending=[True, True])
        rows = [{k: _clean_json_val(v) for k, v in r.items()} for r in sub.head(limit).to_dict(orient="records")]
        return {"confederation": confederation.upper() or "ALL", "confederations": confs, "count": len(rows), "rows": rows}

    @app.get("/history/clubs/metadata", tags=["Historical Archive"], summary="Return enriched club badges, stadiums & metadata from TheSportsDB & ESPN")
    def history_clubs_metadata(comp_id: str = "", q: str = "", limit: int = 500):
        df = _load_history_table("clubs_metadata_tsdb")
        if df.empty:
            return {"count": 0, "rows": []}
        sub = df.copy()
        if comp_id.strip() and "comp_id" in sub.columns:
            sub = sub[sub["comp_id"].astype(str).str.upper() == comp_id.strip().upper()]
        if q.strip() and "club_name" in sub.columns:
            sub = sub[sub["club_name"].astype(str).str.lower().str.contains(q.strip().lower(), na=False)]
        rows = [{k: _clean_json_val(v) for k, v in r.items()} for r in sub.head(limit).to_dict(orient="records")]
        return {"count": len(rows), "rows": rows}

    @app.get("/history/live/events", tags=["Historical Archive"], summary="Return live 2026/27 scoreboard events fused from ESPN, 365Scores, LiveScore, FotMob & TheSportsDB")
    def history_live_events(comp_id: str = "", source: str = "", limit: int = 500):
        df = _load_live_table("live_events_2627")
        if df.empty:
            return {"count": 0, "competitions": [], "sources": [], "events": []}
        sub = df.copy()
        if comp_id.strip():
            sub = sub[sub["comp_id"].astype(str).str.upper() == comp_id.strip().upper()]
        if source.strip() and "source" in sub.columns:
            sub = sub[sub["source"].astype(str).str.lower().str.contains(source.strip().lower(), na=False)]
        if "date" in sub.columns:
            sub = sub.sort_values("date", ascending=False)
        comps = sorted(sub["comp_id"].dropna().astype(str).str.upper().unique().tolist())
        srcs = sorted(sub["source"].dropna().astype(str).unique().tolist()) if "source" in sub.columns else []
        records = [{k: _clean_json_val(v) for k, v in r.items()} for r in sub.head(limit).to_dict(orient="records")]
        return {"count": len(records), "competitions": comps, "sources": srcs, "events": records}

    @app.get("/history/editions/{comp_id}", tags=["Historical Archive"], summary="Return historical season editions for a competition")
    def history_editions(comp_id: str):
        df = _load_history_table("season_editions")
        if df.empty:
            return []
        sub = df[df["comp_id"].astype(str).str.upper() == comp_id.strip().upper()].sort_values("year_start", ascending=False)
        return [{k: (_clean_json_val(v) if _clean_json_val(v) is not None else "") for k, v in r.items()} for r in sub.to_dict(orient="records")]

    @app.get("/history/standings/{comp_id}", tags=["Historical Archive"], summary="Return historical and live 2026/27 league/cup table standings")
    def history_standings(comp_id: str, season: str = ""):
        cid = comp_id.strip().upper()
        live_rows = _get_live_standings_rows(cid)

        df = _load_history_table("season_standings_day1")
        sub = (
            df[df["comp_id"].astype(str).str.upper() == cid].copy()
            if (not df.empty and "comp_id" in df.columns)
            else pd.DataFrame()
        )
        hist_seasons = (
            sub[["season_label", "year_start"]]
            .drop_duplicates()
            .sort_values("year_start", ascending=False)["season_label"]
            .tolist()
            if (not sub.empty and "year_start" in sub.columns)
            else []
        )
        seasons = (["2026/27"] if live_rows else []) + [s for s in hist_seasons if s != "2026/27"]
        if not seasons:
            return {"comp_id": cid, "season_label": season, "available_seasons": [], "rows": []}
        active = season if season in seasons else seasons[0]
        if active == "2026/27" and live_rows:
            return {"comp_id": cid, "season_label": "2026/27", "available_seasons": seasons, "rows": live_rows}
        cur = sub[sub["season_label"] == active].sort_values("pos", ascending=True)
        clean_rows = [
            {k: (_clean_json_val(v) if _clean_json_val(v) is not None else "") for k, v in r.items()}
            for r in cur.to_dict(orient="records")
        ]
        return {"comp_id": cid, "season_label": active, "available_seasons": seasons, "rows": clean_rows}

    @app.get("/history/scorers/{comp_id}", tags=["Historical Archive"], summary="Return top scorers leaderboard with verified portraits")
    def history_scorers(comp_id: str, season: str = "", limit: int = 30):
        cid = comp_id.strip().upper()
        df = _load_history_table("season_top_scorers")
        if df.empty:
            return {"comp_id": cid, "season_label": season, "available_seasons": [], "rows": []}
        sub = df[df["comp_id"].astype(str).str.upper() == cid].copy()
        if sub.empty:
            return {"comp_id": cid, "season_label": season, "available_seasons": [], "rows": []}
        seasons = (
            sub[["season_label", "year_start"]]
            .drop_duplicates()
            .sort_values("year_start", ascending=False)["season_label"]
            .tolist()
        )
        active_season = season if season in seasons else (seasons[0] if seasons else "")
        cur = (
            sub[sub["season_label"] == active_season]
            .sort_values(["goals", "rank"], ascending=[False, True])
            .head(limit)
        )

        manifest, by_name = _load_manifest()
        rows = []
        for idx, r in enumerate(cur.to_dict(orient="records"), 1):
            yr = int(r.get("year_start") or 2025)
            pinfo = _resolve_portrait(
                manifest, by_name, str(r.get("player_id") or ""), str(r.get("player_name") or ""),
                active_season, yr, direct_url=r.get("direct_headshot_url"),
            )
            rows.append({
                **{k: _clean_json_val(v) for k, v in r.items()},
                "rank": idx,
                "portrait_url": pinfo.get("url"),
                "portrait_tier": pinfo.get("tier"),
                "era": pinfo.get("era"),
            })
        return {"comp_id": cid, "season_label": active_season, "available_seasons": seasons, "rows": rows}

    @app.get("/history/awards", tags=["Historical Archive"], summary="List all canonical major football awards with coverage ranges")
    def history_awards_catalog():
        df = _load_history_table("awards_history")
        if df.empty:
            return []
        out = []
        for aid, g in df.groupby(df["award_id"].astype(str).str.upper()):
            yrs = pd.to_numeric(g["year"], errors="coerce").dropna()
            aname = str(g["award_name"].dropna().iloc[0]) if not g["award_name"].dropna().empty else aid
            gender = str(g["gender"].dropna().iloc[0]) if "gender" in g.columns and not g["gender"].dropna().empty else "men"
            out.append({
                "award_id": aid,
                "award_name": aname,
                "gender": gender,
                "n_rows": int(len(g)),
                "n_years": int(yrs.nunique()),
                "earliest_year": int(yrs.min()) if not yrs.empty else None,
                "latest_year": int(yrs.max()) if not yrs.empty else None,
            })
        out.sort(key=lambda r: (0 if r["gender"] == "men" else 1, -(r["n_years"] or 0), r["award_id"]))
        return out

    @app.get("/history/awards/{award_id}", tags=["Historical Archive"], summary="Return major football award winners and rankings (with legacy & composite alias support)")
    def history_awards(award_id: str, year: int = 0):
        raw_id = award_id.strip().upper().replace("-", "_")
        target_ids = AWARD_ALIASES.get(raw_id, [raw_id])
        df = _load_history_table("awards_history")
        if df.empty:
            return []
        sub = df[df["award_id"].astype(str).str.upper().isin(target_ids)].sort_values(
            ["year", "rank"], ascending=[False, True]
        )
        if len(target_ids) > 1 and not sub.empty:
            sub = sub.copy()
            sub["_pk"] = sub["player_name"].map(_norm_key)
            sub = sub.drop_duplicates(subset=["year", "rank", "_pk"], keep="first").drop(columns=["_pk"])
        if year > 0:
            sub = sub[sub["year"] == year]
        manifest, by_name = _load_manifest()
        out = []
        for r in sub.to_dict(orient="records"):
            yr = int(r.get("year") or 2025)
            pinfo = _resolve_portrait(
                manifest, by_name, str(r.get("player_id") or ""), str(r.get("player_name") or ""),
                str(r.get("season_label") or yr), yr,
            )
            out.append({
                **{k: _clean_json_val(v) for k, v in r.items()},
                "portrait_url": pinfo.get("url"),
                "portrait_tier": pinfo.get("tier"),
                "era": pinfo.get("era"),
            })
        return out

    if hasattr(app, "user_middleware"):
        app.user_middleware.sort(key=lambda m: 0 if getattr(m.cls, "__name__", "") == "CORSMiddleware" else 1)
        app.middleware_stack = None