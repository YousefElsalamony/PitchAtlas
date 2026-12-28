from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "artifacts" / "gold" / "history"
OUT_DIR.mkdir(parents=True, exist_ok=True)
USER_AGENT = "PitchAtlasResearchBot/2.1 (https://github.com/pitchatlas; pure-football-research)"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower().strip())
    return s.strip("-") or "unknown"


def clean_cell(text: str) -> str:
    t = re.sub(r"\[[^\]]*\]", "", text)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def http_get_json(url: str, timeout: int = 25) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WikiTableParser(HTMLParser):
    """Lightweight stdlib HTML table parser with rowspan support."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._in_table = 0
        self._cur_table: list[list[str]] = []
        self._cur_row: list[tuple[str, int, int]] = []
        self._in_cell = False
        self._cell_buf: list[str] = []
        self._rowspan = 1
        self._colspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._in_table += 1
            if self._in_table == 1:
                self._cur_table = []
        elif self._in_table == 1 and tag == "tr":
            self._cur_row = []
        elif self._in_table == 1 and tag in ("td", "th"):
            self._in_cell = True
            self._cell_buf = []
            ad = dict(attrs)
            try:
                self._rowspan = max(1, int(re.findall(r"\d+", str(ad.get("rowspan") or "1"))[0]))
            except Exception:
                self._rowspan = 1
            try:
                self._colspan = max(1, int(re.findall(r"\d+", str(ad.get("colspan") or "1"))[0]))
            except Exception:
                self._colspan = 1

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_table == 1 and tag in ("td", "th") and self._in_cell:
            self._in_cell = False
            txt = clean_cell("".join(self._cell_buf))
            self._cur_row.append((txt, self._rowspan, self._colspan))
        elif self._in_table == 1 and tag == "tr" and self._cur_row:
            self._cur_table.append(self._cur_row)  # type: ignore[arg-type]
            self._cur_row = []
        elif tag == "table" and self._in_table > 0:
            if self._in_table == 1 and self._cur_table:
                self.tables.append(self._resolve_spans(self._cur_table))  # type: ignore[arg-type]
            self._in_table -= 1

    @staticmethod
    def _resolve_spans(raw_rows: list[list[tuple[str, int, int]]]) -> list[list[str]]:
        grid: list[list[str]] = []
        pending: dict[int, tuple[str, int]] = {}
        for r in raw_rows:
            row_out: list[str] = []
            col = 0
            idx = 0
            while idx < len(r) or any(k >= col for k in pending):
                if col in pending:
                    val, rem = pending[col]
                    row_out.append(val)
                    if rem <= 1:
                        del pending[col]
                    else:
                        pending[col] = (val, rem - 1)
                    col += 1
                elif idx < len(r):
                    val, rs, cs = r[idx]
                    idx += 1
                    for _ in range(cs):
                        row_out.append(val)
                        if rs > 1:
                            pending[col] = (val, rs - 1)
                        col += 1
                else:
                    break
            if any(c.strip() for c in row_out):
                grid.append(row_out)
        return grid


def fetch_wiki_tables(page_title: str) -> list[list[list[str]]]:
    qs = urllib.parse.quote(page_title.replace(" ", "_"))
    url = f"https://en.wikipedia.org/w/api.php?action=parse&page={qs}&prop=text&format=json&redirects=1"
    try:
        data = http_get_json(url, timeout=25)
        html = ((data.get("parse") or {}).get("text") or {}).get("*") or ""
        if not html:
            return []
        parser = WikiTableParser()
        parser.feed(html)
        return parser.tables
    except Exception:
        return []


def extract_int(s: str) -> int | None:
    m = re.search(r"\d+", str(s))
    return int(m.group(0)) if m else None


def fetch_espn_byathlete(comp_id: str, espn_slug: str, season_year: int) -> list[dict[str, Any]]:
    url = (
        f"https://site.web.api.espn.com/apis/common/v3/sports/soccer/{espn_slug}/statistics/byathlete"
        f"?region=us&lang=en&contentorigin=espn&isqualified=false&page=1&limit=25"
        f"&sort=offensive.totalGoals:desc&season={season_year}"
    )
    try:
        data = http_get_json(url, timeout=20)
    except Exception:
        return []

    athletes = data.get("athletes") or []
    if not athletes:
        return []

    season_label = f"{season_year}/{str(season_year + 1)[-2:]}"
    edition_id = f"{comp_id}_{season_label.replace('/', '-')}"
    cat_meta = data.get("categories") or []
    goal_idx: tuple[int, int] | None = None
    app_idx: tuple[int, int] | None = None
    ast_idx: tuple[int, int] | None = None
    for ci, c in enumerate(cat_meta):
        names = [str(x).lower() for x in (c.get("names") or [])]
        for ni, n in enumerate(names):
            if n in ("totalgoals", "goals") and goal_idx is None:
                goal_idx = (ci, ni)
            if n in ("appearances", "gamesplayed") and app_idx is None:
                app_idx = (ci, ni)
            if n in ("goalassists", "assists") and ast_idx is None:
                ast_idx = (ci, ni)

    rows: list[dict[str, Any]] = []
    for idx, item in enumerate(athletes, 1):
        ath = item.get("athlete") or {}
        name = ath.get("displayName") or ath.get("fullName") or ""
        if not name:
            continue
        team = ath.get("team") or {}
        if not team and item.get("teams"):
            team = item["teams"][0]
        club = team.get("displayName") or team.get("name") or ath.get("teamName") or ""
        headshot = (ath.get("headshot") or {}).get("href") or ""
        cats = item.get("categories") or []

        def _val(pair: tuple[int, int] | None, _cats=cats) -> int | None:
            if not pair or pair[0] >= len(_cats):
                return None
            vals = _cats[pair[0]].get("totals") or _cats[pair[0]].get("values") or []
            if pair[1] >= len(vals):
                return None
            try:
                return int(float(vals[pair[1]]))
            except Exception:
                return None

        goals = _val(goal_idx)
        if goals is None or goals <= 0:
            continue
        rows.append({
            "edition_id": edition_id,
            "comp_id": comp_id,
            "season_label": season_label,
            "year_start": season_year,
            "rank": idx,
            "player_id": slugify(name),
            "player_name": name,
            "player_qid": "",
            "espn_athlete_id": str(ath.get("id") or ""),
            "club_name": club,
            "goals": goals,
            "penalties": None,
            "assists": _val(ast_idx),
            "matches": _val(app_idx),
            "minutes": None,
            "direct_headshot_url": headshot,
            "source": "espn_byathlete",
        })
    return rows


def scrape_wiki_season_scorers(comp_id: str, page_title: str, year_start: int) -> list[dict[str, Any]]:
    tables = fetch_wiki_tables(page_title)
    season_label = f"{year_start}/{str(year_start + 1)[-2:]}"
    edition_id = f"{comp_id}_{season_label.replace('/', '-')}"

    for t in tables:
        if len(t) < 4:
            continue
        hdr = [c.lower() for c in t[0]]
        p_col = next((i for i, h in enumerate(hdr) if "player" in h or "name" in h), None)
        g_col = next((i for i, h in enumerate(hdr) if h == "goals" or "goals" in h), None)
        c_col = next((i for i, h in enumerate(hdr) if "club" in h or "team" in h), None)
        m_col = next((i for i, h in enumerate(hdr) if "match" in h or "apps" in h or "played" in h), None)
        if p_col is None or g_col is None or c_col is None:
            continue
        # Ensure it's a top-goalscorers table (goals descending and reasonable count)
        rows: list[dict[str, Any]] = []
        for r in t[1:26]:
            if max(p_col, g_col, c_col) >= len(r):
                continue
            pname = re.sub(r"\s*\([^)]*\)\s*$", "", r[p_col]).strip()
            club = r[c_col].strip()
            goals = extract_int(r[g_col])
            if not pname or not goals or goals > 90 or pname.lower() in ("total", "player", "rank"):
                continue
            matches = extract_int(r[m_col]) if (m_col is not None and m_col < len(r)) else None
            rows.append({
                "edition_id": edition_id,
                "comp_id": comp_id,
                "season_label": season_label,
                "year_start": year_start,
                "rank": len(rows) + 1,
                "player_id": slugify(pname),
                "player_name": pname,
                "player_qid": "",
                "espn_athlete_id": "",
                "club_name": club,
                "goals": goals,
                "penalties": None,
                "assists": None,
                "matches": matches,
                "minutes": None,
                "direct_headshot_url": "",
                "source": "wiki_season_table",
            })
        if len(rows) >= 5 and rows[0]["goals"] >= rows[-1]["goals"]:
            return rows
    return []


def scrape_wiki_ballon_dor() -> list[dict[str, Any]]:
    tables = fetch_wiki_tables("Ballon d'Or")
    out: list[dict[str, Any]] = []
    seen = set()
    for t in tables:
        if len(t) < 20:
            continue
        hdr = [c.lower() for c in t[0]]
        y_col = next((i for i, h in enumerate(hdr) if "year" in h), None)
        p_col = next((i for i, h in enumerate(hdr) if "player" in h or "winner" in h), None)
        c_col = next((i for i, h in enumerate(hdr) if "club" in h), None)
        if y_col is None or p_col is None:
            continue
        for r in t[1:]:
            if max(y_col, p_col) >= len(r):
                continue
            yr = extract_int(r[y_col])
            if not yr or yr < 1956 or yr > 2026:
                continue
            pname = re.sub(r"[*†‡]", "", r[p_col]).strip()
            if not pname or "not awarded" in pname.lower() or "cancelled" in pname.lower():
                continue
            club = r[c_col].strip() if (c_col is not None and c_col < len(r)) else ""
            key = ("BALLON_DOR", yr, slugify(pname))
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "award_id": "BALLON_DOR",
                "award_name": "Ballon d'Or",
                "year": yr,
                "season_label": f"{yr-1}/{str(yr)[-2:]}",
                "rank": 1,
                "player_id": slugify(pname),
                "player_name": pname,
                "player_qid": "",
                "club_name": club,
                "nationality": "",
                "points": None,
                "source": "wiki_award_table",
            })
        if len(out) >= 40:
            break
    return out


def scrape_wiki_golden_shoe() -> list[dict[str, Any]]:
    tables = fetch_wiki_tables("European Golden Shoe")
    out: list[dict[str, Any]] = []
    seen = set()
    for t in tables:
        if len(t) < 20:
            continue
        hdr = [c.lower() for c in t[0]]
        s_col = next((i for i, h in enumerate(hdr) if "season" in h or "year" in h), None)
        p_col = next((i for i, h in enumerate(hdr) if "player" in h), None)
        c_col = next((i for i, h in enumerate(hdr) if "club" in h), None)
        g_col = next((i for i, h in enumerate(hdr) if "goals" in h), None)
        if s_col is None or p_col is None:
            continue
        for r in t[1:]:
            if max(s_col, p_col) >= len(r):
                continue
            yr = extract_int(r[s_col])
            if not yr or yr < 1967 or yr > 2026:
                continue
            pname = re.sub(r"[*†‡]", "", r[p_col]).strip()
            if not pname or pname.lower() in ("player", "not awarded"):
                continue
            club = r[c_col].strip() if (c_col is not None and c_col < len(r)) else ""
            pts = float(extract_int(r[g_col])) if (g_col is not None and g_col < len(r) and extract_int(r[g_col])) else None
            key = ("GOLDEN_SHOE", yr + 1, slugify(pname))
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "award_id": "GOLDEN_SHOE",
                "award_name": "European Golden Shoe",
                "year": yr + 1,
                "season_label": f"{yr}/{str(yr+1)[-2:]}",
                "rank": 1,
                "player_id": slugify(pname),
                "player_name": pname,
                "player_qid": "",
                "club_name": club,
                "nationality": "",
                "points": pts,
                "source": "wiki_award_table",
            })
        if len(out) >= 35:
            break
    return out


MODERN_TARGETS = [
    ("UCL", "uefa.champions", "UEFA Champions League"),
    ("E0", "eng.1", "Premier League"),
    ("SP1", "esp.1", "La Liga"),
    ("I1", "ita.1", "Serie A"),
    ("D1", "ger.1", "Bundesliga"),
    ("F1", "fra.1", "Ligue 1"),
    ("N1", "ned.1", "Eredivisie"),
    ("P1", "por.1", "Primeira Liga"),
    ("EGY", "egy.1", "Egyptian Premier League"),
    ("SAU", "ksa.1", "Saudi Pro League"),
]


def main() -> None:
    print("=== Enriching Modern Top-20 Scorers (2023/24 -> 2026/27) & Full Awards ===")
    new_scorers: list[dict[str, Any]] = []

    for comp_id, espn_slug, wiki_name in MODERN_TARGETS:
        for yr in (2026, 2025, 2024, 2023):
            s_dash = f"{yr}\u2013{str(yr + 1)[-2:]}"
            rows = fetch_espn_byathlete(comp_id, espn_slug, yr)
            if rows:
                print(f"  + ESPN {comp_id} {yr}/{str(yr+1)[-2:]}: {len(rows)} scorers")
                new_scorers.extend(rows)
            else:
                wrows = scrape_wiki_season_scorers(comp_id, f"{s_dash} {wiki_name}", yr)
                if wrows:
                    print(f"  + Wiki {comp_id} {yr}/{str(yr+1)[-2:]}: {len(wrows)} scorers")
                    new_scorers.extend(wrows)
            time.sleep(0.2)

    # Merge scorers
    sc_path = OUT_DIR / "season_top_scorers.parquet"
    old_sc = pd.read_parquet(sc_path) if sc_path.exists() else pd.DataFrame()
    add_sc = pd.DataFrame(new_scorers)
    merged_sc = pd.concat([add_sc, old_sc], ignore_index=True) if not add_sc.empty else old_sc
    if not merged_sc.empty:
        prio = {"espn_byathlete": 0, "wiki_season_table": 1, "espn_live_season": 2, "wikidata_day1": 3}
        merged_sc["_p"] = merged_sc["source"].map(prio).fillna(9)
        merged_sc = (
            merged_sc.sort_values(["comp_id", "year_start", "_p", "goals", "rank"], ascending=[True, False, True, False, True])
            .drop_duplicates(subset=["edition_id", "player_id"], keep="first")
            .drop(columns=["_p"])
        )
        merged_sc.to_parquet(sc_path, index=False)

    # Enrich Ballon d'Or & Golden Shoe from Day 1
    new_awards = scrape_wiki_ballon_dor() + scrape_wiki_golden_shoe()
    print(f"  + Wiki Awards harvested: {len(new_awards)} rows (Ballon d'Or 1956+ & Golden Shoe 1968+)")
    aw_path = OUT_DIR / "awards_history.parquet"
    old_aw = pd.read_parquet(aw_path) if aw_path.exists() else pd.DataFrame()
    add_aw = pd.DataFrame(new_awards)
    merged_aw = pd.concat([add_aw, old_aw], ignore_index=True) if not add_aw.empty else old_aw
    if not merged_aw.empty:
        merged_aw = (
            merged_aw.sort_values(["award_id", "year", "rank"], ascending=[True, False, True])
            .drop_duplicates(subset=["award_id", "year", "player_id"], keep="first")
        )
        merged_aw.to_parquet(aw_path, index=False)

    # Rebuild player_season_roster so portrait harvester fetches ONLY missing new portraits
    p_cols = ["player_id", "player_name", "player_qid", "club_name", "season_label", "year_start", "direct_headshot_url"]
    frames = []
    if not merged_sc.empty:
        frames.append(merged_sc.reindex(columns=p_cols).copy())
    if not merged_aw.empty:
        tmp = merged_aw.rename(columns={"year": "year_start"}).reindex(columns=p_cols).copy()
        tmp["direct_headshot_url"] = tmp["direct_headshot_url"].fillna("")
        frames.append(tmp)
    if frames:
        roster = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["player_id", "season_label"])
        roster.to_parquet(OUT_DIR / "player_season_roster.parquet", index=False)

    sum_path = OUT_DIR / "history_summary.json"
    summary = json.loads(sum_path.read_text(encoding="utf-8")) if sum_path.exists() else {}
    summary.update({
        "enriched_at": datetime.now(timezone.utc).isoformat(),
        "n_scorer_rows": int(len(merged_sc)),
        "n_award_rows": int(len(merged_aw)),
    })
    sum_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"[OK] Enriched archive: {len(merged_sc)} scorer rows, {len(merged_aw)} award rows")


if __name__ == "__main__":
    main()