"""Stage 2.6 Micro-Finish: Clean UA for ESPN scoreboard (UCL live), cross-source nickname dedup, Puskas HTML parser."""
from __future__ import annotations

import gzip
import io
import json
import re
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GOLD_HISTORY = ROOT / "artifacts" / "gold" / "history"
GOLD_LIVE = ROOT / "artifacts" / "gold" / "live"

HEADERS_ESPN = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Encoding": "gzip",
}
HEADERS_WIKI = {
    "User-Agent": "PitchAtlasAcademic/2.6 (Python urllib)",
    "Accept": "text/html,*/*;q=0.8",
    "Accept-Encoding": "gzip",
}

ESPN_SLUGS = {
    "E0": "eng.1",
    "SP1": "esp.1",
    "I1": "ita.1",
    "D1": "ger.1",
    "F1": "fra.1",
    "UCL": "uefa.champions",
    "EGY": "egy.1",
    "SAU": "ksa.1",
}

def http_get(url: str, headers: dict[str, str], timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        if exc.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return exc.code, raw
    except Exception as exc:
        return 0, str(exc).encode("utf-8", errors="ignore")

def norm_ascii(s: Any) -> str:
    if pd.isna(s):
        return ""
    s = re.sub(r"\[[^\]]*\]", "", str(s))
    s = re.sub(r"\s*\(\d+\)\s*", " ", s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", s).strip()

def last_token(name: Any) -> str:
    toks = [t for t in re.split(r"[^a-z0-9]+", norm_ascii(name)) if t]
    return toks[-1] if toks else ""

print("=== [1/3] ESPN SCOREBOARD REFRESH (CLEAN UA) ===")
ev_path = GOLD_LIVE / "live_events_2627.parquet"
existing_ev = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
all_ev: list[dict[str, Any]] = []

for comp_id, slug in ESPN_SLUGS.items():
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
    code, raw = http_get(url, HEADERS_ESPN)
    got: list[dict[str, Any]] = []
    if code == 200:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        for ev in data.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            home = next((c for c in comps if c.get("homeAway") == "home"), {})
            away = next((c for c in comps if c.get("homeAway") == "away"), {})
            got.append({
                "comp_id": comp_id,
                "event_id": ev.get("id"),
                "date": ev.get("date"),
                "status": (ev.get("status") or {}).get("type", {}).get("name"),
                "home_team": (home.get("team") or {}).get("displayName"),
                "away_team": (away.get("team") or {}).get("displayName"),
                "home_score": home.get("score"),
                "away_score": away.get("score"),
                "source": "espn_live",
            })
    if got:
        all_ev.extend(got)
    elif not existing_ev.empty:
        all_ev.extend(existing_ev[existing_ev["comp_id"] == comp_id].to_dict("records"))
    print(f"  {comp_id:4s} ({slug:14s}) -> HTTP {code:3d} | espn_ev={len(got):2d}")

if all_ev:
    df_ev = pd.DataFrame(all_ev)
    df_ev.to_parquet(ev_path, index=False)
    print(f"  [SAVED] live_events_2627.parquet: {len(df_ev)} rows across {df_ev['comp_id'].nunique()} comps")

print("\n=== [2/3] CROSS-SOURCE NICKNAME DEDUP IN season_top_scorers.parquet ===")
sc_path = GOLD_HISTORY / "season_top_scorers.parquet"
sc = pd.read_parquet(sc_path)
before_sc = len(sc)
sc["_club_n"] = sc["club_name"].map(norm_ascii)
sc["_last_n"] = sc["player_name"].map(last_token)
sc["_prio"] = (
    sc["direct_headshot_url"].notna().astype(int) * 4
    + sc["player_qid"].notna().astype(int) * 3
    + (sc["source"] == "open_matchday_2627").astype(int) * 2
    + sc["assists"].notna().astype(int)
)

drop_idx: set[int] = set()
for _, grp in sc[sc["year_start"] == 2026].groupby(["comp_id", "year_start", "_club_n", "goals", "_last_n"]):
    if len(grp) > 1 and grp["source"].nunique() > 1:
        ordered = grp.sort_values(["_prio", "player_name"], ascending=[False, True])
        keep_i = ordered.index[0]
        for idx in ordered.index[1:]:
            drop_idx.add(idx)
            print(f"  [DEDUP] {grp.loc[idx, 'comp_id']} | drop '{grp.loc[idx, 'player_name']}' ({grp.loc[idx, 'source']}) -> keep '{grp.loc[keep_i, 'player_name']}' ({grp.loc[keep_i, 'source']})")

if drop_idx:
    sc = sc.drop(index=list(drop_idx))
sc = sc.drop(columns=["_club_n", "_last_n", "_prio"]).reset_index(drop=True)
sc.to_parquet(sc_path, index=False)
print(f"  [SAVED] season_top_scorers.parquet: {before_sc:,} -> {len(sc):,} rows (dropped {before_sc - len(sc)})")

print("\n=== [3/3] PARSING PUSKAS 2009-2025 WINNERS FROM WIKIPEDIA ===")
aw_path = GOLD_HISTORY / "awards_history.parquet"
aw = pd.read_parquet(aw_path)
code, raw = http_get("https://en.wikipedia.org/wiki/FIFA_Pusk%C3%A1s_Award", HEADERS_WIKI)
puskas_rows: list[dict[str, Any]] = []
if code == 200:
    html = raw.decode("utf-8", errors="replace")
    chunks = re.split(r"(?=<h[34][^>]*>)", html)
    for ch in chunks:
        m_yr = re.search(r"<h[34][^>]*>.*?\b(2009|201\d|202[0-6])\b.*?</h[34]>", ch, flags=re.S)
        if not m_yr:
            continue
        yr = int(m_yr.group(1))
        m_tbl = re.search(r"<table[^>]*class=\"[^\"]*wikitable[^\"]*\"[^>]*>.*?</table>", ch, flags=re.S)
        if not m_tbl:
            continue
        try:
            tbl = pd.read_html(io.StringIO(m_tbl.group(0)))[0]
        except Exception:
            continue
        cols = [re.sub(r"\[[^\]]*\]", "", str(c)).strip().lower() for c in tbl.columns]
        pl_i = next((i for i, c in enumerate(cols) if "player" in c), -1)
        tm_i = next((i for i, c in enumerate(cols) if "team" in c or "club" in c), -1)
        rk_i = next((i for i, c in enumerate(cols) if "rank" in c or "place" in c), -1)
        if pl_i < 0:
            continue
        for r_idx, (_, r) in enumerate(tbl.iterrows(), start=1):
            vals = [re.sub(r"\[[^\]]*\]", "", str(x)).strip() if not pd.isna(x) else "" for x in r.values]
            player = vals[pl_i] if pl_i < len(vals) else ""
            if not player or player.lower() in {"nan", "player", "—", "-"}:
                continue
            rank = r_idx
            if 0 <= rk_i < len(vals):
                m_rk = re.search(r"\d+", vals[rk_i])
                if m_rk:
                    rank = int(m_rk.group(0))
            if rank > 3:
                continue
            puskas_rows.append({
                "award_id": "PUSKAS",
                "award_name": "FIFA Puskás Award",
                "year": yr,
                "season_label": f"{yr - 1}/{str(yr)[-2:]}",
                "rank": rank,
                "player_id": "wiki_" + re.sub(r"[^a-z0-9]+", "_", norm_ascii(player)).strip("_"),
                "player_name": player,
                "player_qid": None,
                "club_name": vals[tm_i] if 0 <= tm_i < len(vals) else None,
                "nationality": None,
                "points": None,
                "source": "wikipedia_stage2_6",
                "gender": "men",
            })

if puskas_rows:
    df_p = pd.DataFrame(puskas_rows)
    aw_clean = aw[~((aw["award_id"] == "PUSKAS") & (aw["source"].isin(["wikipedia_stage2", "wikipedia_stage2_5"])))]
    merged = pd.concat([aw_clean, df_p], ignore_index=True)
    merged["_rich"] = (
        merged["player_qid"].notna().astype(int) * 4
        + merged["points"].notna().astype(int) * 2
        + merged["club_name"].notna().astype(int)
        + (merged["source"] == "wikipedia_stage2_6").astype(int) * 2
    )
    merged["_pkey"] = merged["player_name"].map(lambda x: re.sub(r"[^a-z0-9]+", "_", norm_ascii(x)).strip("_"))
    merged = (
        merged.sort_values(["award_id", "year", "rank", "_rich"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["award_id", "year", "rank", "_pkey"], keep="first")
        .drop(columns=["_rich", "_pkey"])
        .reset_index(drop=True)
    )
    merged.to_parquet(aw_path, index=False)
    chk = pd.read_parquet(aw_path)
    pyrs = sorted(chk[chk["award_id"] == "PUSKAS"]["year"].unique().tolist())
    print(f"  [SAVED] awards_history.parquet: {len(aw)} -> {len(chk)} rows | PUSKAS years ({len(pyrs)}): {pyrs}")
else:
    print("  [WARN] Puskas parser found 0 rows")

print("\n=== STAGE 2.6 DONE ===")