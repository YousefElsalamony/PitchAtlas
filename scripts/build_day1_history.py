from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "artifacts" / "gold" / "history"
OUT_DIR.mkdir(parents=True, exist_ok=True)

USER_AGENT = "PitchAtlasResearchBot/2.0 (https://github.com/pitchatlas; pure-football-research)"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower().strip())
    return s.strip("-") or "unknown"


def http_get_json(url: str, timeout: int = 30) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sparql_query(query: str) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(query)
    url = f"https://query.wikidata.org/sparql?format=json&query={encoded}"
    data = http_get_json(url, timeout=60)
    return [
        {k: v.get("value") for k, v in b.items()}
        for b in data.get("results", {}).get("bindings", [])
    ]


COMPETITIONS_REGISTRY: list[dict[str, Any]] = [
    {"comp_id": "E0", "name": "Premier League / Football League First Division", "category": "domestic", "confederation": "UEFA", "country": "England", "founded_year": 1888, "wikidata_qid": "Q9448", "espn_slug": "eng.1"},
    {"comp_id": "SC0", "name": "Scottish Premiership / Football League", "category": "domestic", "confederation": "UEFA", "country": "Scotland", "founded_year": 1890, "wikidata_qid": "Q182297", "espn_slug": "sco.1"},
    {"comp_id": "SP1", "name": "La Liga", "category": "domestic", "confederation": "UEFA", "country": "Spain", "founded_year": 1929, "wikidata_qid": "Q324867", "espn_slug": "esp.1"},
    {"comp_id": "I1", "name": "Serie A", "category": "domestic", "confederation": "UEFA", "country": "Italy", "founded_year": 1898, "wikidata_qid": "Q15804", "espn_slug": "ita.1"},
    {"comp_id": "D1", "name": "Bundesliga", "category": "domestic", "confederation": "UEFA", "country": "Germany", "founded_year": 1963, "wikidata_qid": "Q82595", "espn_slug": "ger.1"},
    {"comp_id": "F1", "name": "Ligue 1", "category": "domestic", "confederation": "UEFA", "country": "France", "founded_year": 1932, "wikidata_qid": "Q13394", "espn_slug": "fra.1"},
    {"comp_id": "N1", "name": "Eredivisie", "category": "domestic", "confederation": "UEFA", "country": "Netherlands", "founded_year": 1956, "wikidata_qid": "Q167541", "espn_slug": "ned.1"},
    {"comp_id": "P1", "name": "Primeira Liga", "category": "domestic", "confederation": "UEFA", "country": "Portugal", "founded_year": 1934, "wikidata_qid": "Q182994", "espn_slug": "por.1"},
    {"comp_id": "EGY", "name": "Egyptian Premier League", "category": "domestic", "confederation": "CAF", "country": "Egypt", "founded_year": 1948, "wikidata_qid": "Q217126", "espn_slug": "egy.1"},
    {"comp_id": "SAU", "name": "Saudi Pro League", "category": "domestic", "confederation": "AFC", "country": "Saudi Arabia", "founded_year": 1976, "wikidata_qid": "Q255633", "espn_slug": "ksa.1"},
    {"comp_id": "BRA", "name": "Campeonato Brasileiro Serie A", "category": "domestic", "confederation": "CONMEBOL", "country": "Brazil", "founded_year": 1959, "wikidata_qid": "Q223170", "espn_slug": "bra.1"},
    {"comp_id": "ARG", "name": "Argentine Primera Division", "category": "domestic", "confederation": "CONMEBOL", "country": "Argentina", "founded_year": 1891, "wikidata_qid": "Q223170", "espn_slug": "arg.1"},
    {"comp_id": "UCL", "name": "UEFA Champions League", "category": "continental_club", "confederation": "UEFA", "country": "Europe", "founded_year": 1955, "wikidata_qid": "Q18756", "espn_slug": "uefa.champions"},
    {"comp_id": "UEL", "name": "UEFA Europa League", "category": "continental_club", "confederation": "UEFA", "country": "Europe", "founded_year": 1971, "wikidata_qid": "Q18760", "espn_slug": "uefa.europa"},
    {"comp_id": "UECL", "name": "UEFA Conference League", "category": "continental_club", "confederation": "UEFA", "country": "Europe", "founded_year": 2021, "wikidata_qid": "Q59394414", "espn_slug": "uefa.europa.conf"},
    {"comp_id": "CAF_CL", "name": "CAF Champions League", "category": "continental_club", "confederation": "CAF", "country": "Africa", "founded_year": 1964, "wikidata_qid": "Q219261", "espn_slug": "caf.champions"},
    {"comp_id": "AFC_CL", "name": "AFC Champions League Elite", "category": "continental_club", "confederation": "AFC", "country": "Asia", "founded_year": 1967, "wikidata_qid": "Q193041", "espn_slug": "afc.champions"},
    {"comp_id": "LIBERTADORES", "name": "CONMEBOL Copa Libertadores", "category": "continental_club", "confederation": "CONMEBOL", "country": "South America", "founded_year": 1960, "wikidata_qid": "Q184795", "espn_slug": "conmebol.libertadores"},
    {"comp_id": "WC", "name": "FIFA World Cup", "category": "international", "confederation": "FIFA", "country": "World", "founded_year": 1930, "wikidata_qid": "Q19317", "espn_slug": "fifa.world"},
    {"comp_id": "EURO", "name": "UEFA European Championship", "category": "international", "confederation": "UEFA", "country": "Europe", "founded_year": 1960, "wikidata_qid": "Q260858", "espn_slug": "uefa.euro"},
    {"comp_id": "AFCON", "name": "Africa Cup of Nations", "category": "international", "confederation": "CAF", "country": "Africa", "founded_year": 1957, "wikidata_qid": "Q83179", "espn_slug": "caf.nations"},
    {"comp_id": "COPA", "name": "Copa America", "category": "international", "confederation": "CONMEBOL", "country": "South America", "founded_year": 1916, "wikidata_qid": "Q48780", "espn_slug": "conmebol.america"},
    {"comp_id": "ASIAN_CUP", "name": "AFC Asian Cup", "category": "international", "confederation": "AFC", "country": "Asia", "founded_year": 1956, "wikidata_qid": "Q157894", "espn_slug": "afc.cup"},
]

AWARDS_REGISTRY: list[dict[str, Any]] = [
    {"award_id": "BALLON_DOR", "name": "Ballon d'Or", "founded_year": 1956, "wikidata_qid": "Q166177"},
    {"award_id": "GOLDEN_SHOE", "name": "European Golden Shoe", "founded_year": 1968, "wikidata_qid": "Q233454"},
    {"award_id": "FIFA_THE_BEST", "name": "The Best FIFA Men's Player / FIFA World Player", "founded_year": 1991, "wikidata_qid": "Q27967806"},
    {"award_id": "CAF_POTY", "name": "African Footballer of the Year", "founded_year": 1970, "wikidata_qid": "Q387483"},
    {"award_id": "AFC_POTY", "name": "Asian Footballer of the Year", "founded_year": 1994, "wikidata_qid": "Q727922"},
    {"award_id": "PUSKAS", "name": "FIFA Puskas Award", "founded_year": 2009, "wikidata_qid": "Q616031"},
    {"award_id": "KOPA", "name": "Kopa Trophy", "founded_year": 2018, "wikidata_qid": "Q59394417"},
    {"award_id": "YASHIN", "name": "Yashin Trophy", "founded_year": 2019, "wikidata_qid": "Q68023003"},
]


def fetch_competition_history_wikidata(comp: dict[str, Any]) -> tuple[list[dict], list[dict]]:
    qid = comp["wikidata_qid"]
    comp_id = comp["comp_id"]
    query = f"""
    SELECT ?edition ?editionLabel ?start ?end ?winnerLabel ?scorer ?scorerLabel ?goals ?clubLabel WHERE {{
      ?edition wdt:P3450 wd:{qid} .
      OPTIONAL {{ ?edition wdt:P580 ?start . }}
      OPTIONAL {{ ?edition wdt:P582 ?end . }}
      OPTIONAL {{ ?edition wdt:P1346 ?winner . }}
      OPTIONAL {{
        ?edition p:P3279 ?st .
        ?st ps:P3279 ?scorer .
        OPTIONAL {{ ?st pq:P1351 ?goals . }}
        OPTIONAL {{ ?st pq:P54 ?club . }}
      }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY ?start
    """
    editions_map: dict[str, dict[str, Any]] = {}
    scorers_rows: list[dict[str, Any]] = []

    try:
        rows = sparql_query(query)
    except Exception as exc:
        print(f"[WARN] Wikidata failed for {comp_id}: {exc}")
        return [], []

    for r in rows:
        ed_uri = r.get("edition", "")
        ed_qid = ed_uri.rsplit("/", 1)[-1]
        ed_label = r.get("editionLabel", "")
        start_iso = (r.get("start") or "")[:10]
        end_iso = (r.get("end") or "")[:10]

        m_years = re.findall(r"(18\d{2}|19\d{2}|20\d{2})", ed_label)
        y_start = int(start_iso[:4]) if len(start_iso) >= 4 else (int(m_years[0]) if m_years else None)
        y_end = int(end_iso[:4]) if len(end_iso) >= 4 else (int(m_years[-1]) if len(m_years) > 1 else y_start)
        if not y_start or y_start < comp["founded_year"] - 1:
            continue

        season_label = f"{y_start}/{str(y_end)[-2:]}" if (y_end and y_end > y_start) else str(y_start)
        edition_id = f"{comp_id}_{season_label.replace('/', '-')}"

        if edition_id not in editions_map:
            editions_map[edition_id] = {
                "edition_id": edition_id,
                "comp_id": comp_id,
                "comp_name": comp["name"],
                "edition_qid": ed_qid,
                "season_label": season_label,
                "year_start": y_start,
                "year_end": y_end or y_start,
                "champion_name": r.get("winnerLabel") or "",
                "source": "wikidata_day1",
            }
        elif not editions_map[edition_id]["champion_name"] and r.get("winnerLabel"):
            editions_map[edition_id]["champion_name"] = r["winnerLabel"]

        if r.get("scorerLabel") and not r["scorerLabel"].startswith("Q"):
            scorer_qid = (r.get("scorer") or "").rsplit("/", 1)[-1]
            goals_val = None
            try:
                goals_val = int(float(r["goals"])) if r.get("goals") else None
            except ValueError:
                goals_val = None
            scorers_rows.append({
                "edition_id": edition_id,
                "comp_id": comp_id,
                "season_label": season_label,
                "year_start": y_start,
                "rank": 1,
                "player_id": slugify(r["scorerLabel"]),
                "player_name": r["scorerLabel"],
                "player_qid": scorer_qid,
                "club_name": re.sub(
                    r"\s*(men'?s|women'?s)?\s*national\s+(association\s+)?(football|soccer)\s+team$",
                    "",
                    "" if re.match(r"^Q\d+$", (r.get("clubLabel") or "").strip()) else (r.get("clubLabel") or "").strip(),
                    flags=re.I,
                ).strip(),
                "goals": goals_val,
                "penalties": None,
                "assists": None,
                "matches": None,
                "minutes": None,
                "direct_headshot_url": "",
                "source": "wikidata_day1",
            })

    return list(editions_map.values()), scorers_rows


def fetch_award_history_wikidata(award: dict[str, Any]) -> list[dict[str, Any]]:
    qid = award["wikidata_qid"]
    query = f"""
    SELECT ?player ?playerLabel ?time ?rank ?points ?clubLabel ?countryLabel WHERE {{
      ?player p:P166 ?st .
      ?st ps:P166 wd:{qid} .
      OPTIONAL {{ ?st pq:P585 ?time . }}
      OPTIONAL {{ ?st pq:P1352 ?rank . }}
      OPTIONAL {{ ?st pq:P1358 ?points . }}
      OPTIONAL {{ ?st pq:P54 ?club . }}
      OPTIONAL {{ ?player wdt:P27 ?country . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    ORDER BY ?time ?rank
    """
    out = []
    try:
        rows = sparql_query(query)
    except Exception as exc:
        print(f"[WARN] Award query failed for {award['award_id']}: {exc}")
        return []

    seen = set()
    for r in rows:
        name = r.get("playerLabel") or ""
        t_iso = (r.get("time") or "")[:4]
        if not name or name.startswith("Q") or not t_iso.isdigit():
            continue
        year = int(t_iso)
        if year < award["founded_year"]:
            continue
        rank = int(float(r["rank"])) if r.get("rank") else 1
        key = (award["award_id"], year, slugify(name))
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "award_id": award["award_id"],
            "award_name": award["name"],
            "year": year,
            "season_label": f"{year-1}/{str(year)[-2:]}",
            "rank": rank,
            "player_id": slugify(name),
            "player_name": name,
            "player_qid": (r.get("player") or "").rsplit("/", 1)[-1],
            "club_name": r.get("clubLabel") or "",
            "nationality": r.get("countryLabel") or "",
            "points": float(r["points"]) if r.get("points") else None,
            "source": "wikidata_day1",
        })
    return out


def fetch_espn_season_scorers(comp_id: str, espn_slug: str, season_year: int) -> list[dict[str, Any]]:
    url = f"https://site.web.api.espn.com/apis/site/v2/sports/soccer/{espn_slug}/leaders?season={season_year}"
    try:
        data = http_get_json(url, timeout=20)
    except Exception:
        return []

    season_label = f"{season_year}/{str(season_year + 1)[-2:]}"
    edition_id = f"{comp_id}_{season_label.replace('/', '-')}"
    out = []

    categories = data.get("leaders") or data.get("categories") or []
    for cat in categories:
        cat_name = str(cat.get("name") or cat.get("displayName") or "").lower()
        if "goal" not in cat_name and "scor" not in cat_name:
            continue
        for idx, item in enumerate(cat.get("leaders") or [], 1):
            ath = item.get("athlete") or {}
            team = item.get("team") or ath.get("team") or {}
            name = ath.get("displayName") or ath.get("fullName") or ""
            if not name:
                continue
            headshot = (ath.get("headshot") or {}).get("href") or ""
            goals = int(float(item.get("value") or 0))
            out.append({
                "edition_id": edition_id,
                "comp_id": comp_id,
                "season_label": season_label,
                "year_start": season_year,
                "rank": idx,
                "player_id": slugify(name),
                "player_name": name,
                "player_qid": "",
                "espn_athlete_id": str(ath.get("id") or ""),
                "club_name": team.get("displayName") or team.get("name") or "",
                "goals": goals,
                "penalties": None,
                "assists": None,
                "matches": None,
                "minutes": None,
                "direct_headshot_url": headshot,
                "source": "espn_live_season",
            })
        if out:
            break
    return out


def build_standings_from_silver() -> pd.DataFrame:
    silver_candidates = [
        ROOT / "artifacts" / "silver" / "matches_unified_1888_2026.parquet",
        ROOT / "artifacts" / "silver" / "matches.parquet",
    ]
    silver_path = next((p for p in silver_candidates if p.exists()), None)
    if not silver_path:
        print("[INFO] No silver matches parquet found; skipping standings derivation.")
        return pd.DataFrame()

    df = pd.read_parquet(silver_path)
    req = {"league_code", "season_label", "home_team", "away_team", "fthg", "ftag"}
    if not req.issubset(df.columns):
        return pd.DataFrame()

    df = df.dropna(subset=["fthg", "ftag"]).copy()
    df["fthg"] = df["fthg"].astype(int)
    df["ftag"] = df["ftag"].astype(int)

    home = pd.DataFrame({
        "comp_id": df["league_code"],
        "season_label": df["season_label"],
        "club_name": df["home_team"],
        "played": 1,
        "won": (df["fthg"] > df["ftag"]).astype(int),
        "drawn": (df["fthg"] == df["ftag"]).astype(int),
        "lost": (df["fthg"] < df["ftag"]).astype(int),
        "gf": df["fthg"],
        "ga": df["ftag"],
    })
    away = pd.DataFrame({
        "comp_id": df["league_code"],
        "season_label": df["season_label"],
        "club_name": df["away_team"],
        "played": 1,
        "won": (df["ftag"] > df["fthg"]).astype(int),
        "drawn": (df["ftag"] == df["fthg"]).astype(int),
        "lost": (df["ftag"] < df["fthg"]).astype(int),
        "gf": df["ftag"],
        "ga": df["fthg"],
    })
    all_rows = pd.concat([home, away], ignore_index=True)
    agg = all_rows.groupby(["comp_id", "season_label", "club_name"], as_index=False).sum(numeric_only=True)
    agg["gd"] = agg["gf"] - agg["ga"]
    agg["year_start"] = agg["season_label"].astype(str).str.extract(r"(\d{4})").astype(float).fillna(2000).astype(int)
    win_pts = agg["year_start"].apply(lambda y: 3 if y >= 1995 else 2)
    agg["points"] = (agg["won"] * win_pts + agg["drawn"]).astype(int)
    eng_3pt = (agg["comp_id"].str.startswith("E")) & (agg["year_start"] >= 1981)
    agg.loc[eng_3pt, "points"] = (agg.loc[eng_3pt, "won"] * 3 + agg.loc[eng_3pt, "drawn"]).astype(int)

    agg = agg.sort_values(
        ["comp_id", "year_start", "points", "gd", "gf", "club_name"],
        ascending=[True, True, False, False, False, True],
    )
    agg["pos"] = agg.groupby(["comp_id", "season_label"]).cumcount() + 1
    agg["edition_id"] = agg["comp_id"].astype(str) + "_" + agg["season_label"].astype(str).str.replace("/", "-", regex=False)
    return agg


def main() -> None:
    print("=== PitchAtlas Day-1 to 2026/27 Historical Archive Builder ===")
    pd.DataFrame(COMPETITIONS_REGISTRY).to_parquet(OUT_DIR / "competitions_registry.parquet", index=False)

    all_editions: list[dict] = []
    all_scorers: list[dict] = []

    for comp in COMPETITIONS_REGISTRY:
        print(f"-> Fetching Day-1 history: {comp['comp_id']} ({comp['name']}, since {comp['founded_year']})")
        eds, scs = fetch_competition_history_wikidata(comp)
        all_editions.extend(eds)
        all_scorers.extend(scs)
        time.sleep(0.5)

        if comp.get("espn_slug"):
            for yr in range(2021, 2027):
                espn_rows = fetch_espn_season_scorers(comp["comp_id"], comp["espn_slug"], yr)
                if espn_rows:
                    all_scorers.extend(espn_rows)
                    print(f"   + ESPN {comp['comp_id']} {yr}/{str(yr+1)[-2:]}: {len(espn_rows)} scorers")
                time.sleep(0.2)

    all_awards: list[dict] = []
    for aw in AWARDS_REGISTRY:
        print(f"-> Fetching Day-1 Award: {aw['name']} (since {aw['founded_year']})")
        all_awards.extend(fetch_award_history_wikidata(aw))
        time.sleep(0.5)

    editions_df = pd.DataFrame(all_editions).drop_duplicates(subset=["edition_id"])
    scorers_df = pd.DataFrame(all_scorers)
    if not scorers_df.empty:
        scorers_df["src_prio"] = scorers_df["source"].map({"espn_live_season": 0, "wikidata_day1": 1}).fillna(2)
        scorers_df = (
            scorers_df.sort_values(["comp_id", "year_start", "src_prio", "rank", "goals"], ascending=[True, True, True, True, False])
            .drop_duplicates(subset=["edition_id", "player_id"], keep="first")
            .drop(columns=["src_prio"])
        )
    awards_df = pd.DataFrame(all_awards)
    standings_df = build_standings_from_silver()

    editions_df.to_parquet(OUT_DIR / "season_editions.parquet", index=False)
    scorers_df.to_parquet(OUT_DIR / "season_top_scorers.parquet", index=False)
    awards_df.to_parquet(OUT_DIR / "awards_history.parquet", index=False)
    if not standings_df.empty:
        standings_df.to_parquet(OUT_DIR / "season_standings_day1.parquet", index=False)

    p_cols = ["player_id", "player_name", "player_qid", "club_name", "season_label", "year_start"]
    p_frames = []
    if not scorers_df.empty:
        p_frames.append(scorers_df.reindex(columns=p_cols + ["direct_headshot_url"]).copy())
    if not awards_df.empty:
        tmp = awards_df.rename(columns={"year": "year_start"}).reindex(columns=p_cols).copy()
        tmp["direct_headshot_url"] = ""
        p_frames.append(tmp)
    if p_frames:
        pd.concat(p_frames, ignore_index=True).drop_duplicates(subset=["player_id", "season_label"]).to_parquet(
            OUT_DIR / "player_season_roster.parquet", index=False
        )

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n_competitions": len(COMPETITIONS_REGISTRY),
        "n_awards": len(AWARDS_REGISTRY),
        "n_editions": int(len(editions_df)),
        "n_scorer_rows": int(len(scorers_df)),
        "n_award_rows": int(len(awards_df)),
        "n_standings_rows": int(len(standings_df)),
        "earliest_year": int(editions_df["year_start"].min()) if not editions_df.empty else 1888,
        "latest_year": 2026,
    }
    (OUT_DIR / "history_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n[OK] Built Day-1 History Archive -> {OUT_DIR}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()