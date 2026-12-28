"""PitchAtlas — Stage 2.5 Patch: ESPN v2 standings + UCL live + Puskas/N1/SAU + NFKD dedup"""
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

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GOLD_HISTORY = ROOT / "artifacts" / "gold" / "history"
GOLD_LIVE = ROOT / "artifacts" / "gold" / "live"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 PitchAtlasBot/2.5",
    "Accept": "application/json,text/html,*/*;q=0.8",
    "Accept-Encoding": "gzip",
}

ESPN_LEAGUES = {
    "E0": ["eng.1"],
    "SP1": ["esp.1"],
    "I1": ["ita.1"],
    "D1": ["ger.1"],
    "F1": ["fra.1"],
    "UCL": ["uefa.champions"],
    "EGY": ["egy.1"],
    "SAU": ["ksa.1", "sau.1"],
}

def http_get_bytes(url: str, timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=HEADERS)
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

def http_get_json(url: str, timeout: int = 20) -> tuple[int, Any]:
    code, raw = http_get_bytes(url, timeout=timeout)
    text = raw.decode("utf-8", errors="replace")
    try:
        return code, json.loads(text)
    except Exception:
        return code, {"_raw": text[:200]}

def flat_col(c: Any) -> str:
    if isinstance(c, tuple):
        parts = [str(x) for x in c if "unnamed" not in str(x).lower()]
        s = " ".join(parts)
    else:
        s = str(c)
    s = re.sub(r"\[[^\]]*\]", "", s)
    return re.sub(r"\s+", " ", s).strip().lower()

def clean_text(val: Any) -> str:
    if pd.isna(val):
        return ""
    s = str(val)
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s*\(\d+\)\s*", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def slugify_nfkd(text: Any) -> str:
    s = clean_text(text)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "unknown"

def parse_year_start(label: Any) -> int | None:
    if pd.isna(label):
        return None
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(label))
    return int(m.group(1)) if m else None

def read_wiki_tables(url: str) -> list[pd.DataFrame]:
    code, raw = http_get_bytes(url, timeout=25)
    if code != 200:
        print(f"    [HTTP {code}] {url}")
        return []
    try:
        return pd.read_html(io.StringIO(raw.decode("utf-8", errors="replace")))
    except Exception as exc:
        print(f"    [PARSE ERR] {url}: {exc}")
        return []

def patch_espn_live() -> None:
    print("\n=== [1/4] PATCHING LIVE 2026/27 (ESPN v2 STANDINGS + SCOREBOARD) ===")
    GOLD_LIVE.mkdir(parents=True, exist_ok=True)
    ev_path = GOLD_LIVE / "live_events_2627.parquet"
    std_path = GOLD_LIVE / "live_standings_2627.parquet"
    existing_ev = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
    existing_std = pd.read_parquet(std_path) if std_path.exists() else pd.DataFrame()

    new_events: list[dict[str, Any]] = []
    new_std_frames: list[pd.DataFrame] = []

    for comp_id, slugs in ESPN_LEAGUES.items():
        got_ev: list[dict[str, Any]] = []
        got_std: list[dict[str, Any]] = []
        used_slug = slugs[0]
        sb_err = std_err = ""

        for slug in slugs:
            used_slug = slug
            sb_url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
            sc, sb = http_get_json(sb_url)
            if sc == 200 and isinstance(sb, dict):
                for ev in sb.get("events", []):
                    comp = (ev.get("competitions") or [{}])[0]
                    comps = comp.get("competitors") or []
                    home = next((c for c in comps if c.get("homeAway") == "home"), {})
                    away = next((c for c in comps if c.get("homeAway") == "away"), {})
                    got_ev.append({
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
            else:
                msg = sb.get("message") if isinstance(sb, dict) else str(sb)[:120]
                sb_err = f"HTTP {sc}: {msg}"

            for base in [
                f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
                f"https://site.web.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
            ]:
                tc, st = http_get_json(base)
                if tc == 200 and isinstance(st, dict):
                    children = st.get("children") or [st]
                    for grp in children:
                        grp_name = grp.get("name") or ""
                        entries = (grp.get("standings") or {}).get("entries") or []
                        for idx, entry in enumerate(entries, start=1):
                            stats = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
                            got_std.append({
                                "comp_id": comp_id,
                                "season_label": "2026/27",
                                "group_name": grp_name,
                                "pos": int(stats.get("rank", idx) or idx),
                                "club_name": (entry.get("team") or {}).get("displayName"),
                                "played": int(stats.get("gamesPlayed", 0) or 0),
                                "won": int(stats.get("wins", 0) or 0),
                                "drawn": int(stats.get("ties", 0) or 0),
                                "lost": int(stats.get("losses", 0) or 0),
                                "gf": int(stats.get("pointsFor", 0) or 0),
                                "ga": int(stats.get("pointsAgainst", 0) or 0),
                                "gd": int(stats.get("pointDifferential", 0) or 0),
                                "points": int(stats.get("points", 0) or 0),
                                "source": "espn_live_v2",
                            })
                    if got_std:
                        break
                else:
                    msg = st.get("message") if isinstance(st, dict) else str(st)[:120]
                    std_err = f"HTTP {tc}: {msg}"

            if got_ev or got_std:
                break

        if got_ev:
            new_events.extend(got_ev)
        elif not existing_ev.empty:
            new_events.extend(existing_ev[existing_ev["comp_id"] == comp_id].to_dict("records"))

        if got_std:
            df_std = pd.DataFrame(got_std)
            new_std_frames.append(df_std)
            df_std.to_parquet(GOLD_LIVE / f"standings_{comp_id}.parquet", index=False)
        elif not existing_std.empty:
            sub_std = existing_std[existing_std["comp_id"] == comp_id]
            if not sub_std.empty:
                new_std_frames.append(sub_std)

        note = (f" | sb={sb_err}" if not got_ev and sb_err else "") + (f" | std={std_err}" if not got_std and std_err else "")
        print(f"  [LIVE] {comp_id:4s} ({used_slug:14s}) | espn_ev={len(got_ev):2d} | espn_std={len(got_std):2d}{note}")

    if new_events:
        pd.DataFrame(new_events).to_parquet(ev_path, index=False)
    if new_std_frames:
        pd.concat([f for f in new_std_frames if not f.empty], ignore_index=True).to_parquet(std_path, index=False)

    ev_chk = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
    std_chk = pd.read_parquet(std_path) if std_path.exists() else pd.DataFrame()
    print(f"  [DISK VERIFY] live_events={len(ev_chk)} ({ev_chk['comp_id'].nunique() if not ev_chk.empty else 0} comps) | live_standings={len(std_chk)} ({std_chk['comp_id'].nunique() if not std_chk.empty else 0} comps)")

def scrape_league_scorers(comp_id: str, urls: list[str]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for url in urls:
        tables = read_wiki_tables(url)
        found = 0
        for tbl in tables:
            cols = [flat_col(c) for c in tbl.columns]
            s_i = next((i for i, c in enumerate(cols) if "season" in c or "year" in c), -1)
            p_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["player", "scorer", "topscorer", "name", "winner", "footballer"])), -1)
            g_i = next((i for i, c in enumerate(cols) if "goal" in c), -1)
            c_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["club", "team"])), -1)
            if s_i < 0 or p_i < 0 or g_i < 0:
                continue
            last_ys = None
            for _, r in tbl.iterrows():
                vals = [clean_text(x) for x in r.values]
                if max(s_i, p_i, g_i) >= len(vals):
                    continue
                ys = parse_year_start(vals[s_i])
                if ys and 1920 <= ys <= 2026:
                    last_ys = ys
                elif last_ys is not None and not vals[s_i]:
                    ys = last_ys
                else:
                    continue
                player = vals[p_i]
                if not player or player.lower() in {"nan", "player", "scorer", "top scorer", "—", "-", "not held", "cancelled", "canceled"} or re.match(r"^\d+$", player):
                    continue
                m_g = re.search(r"\d+", vals[g_i])
                if not m_g:
                    continue
                goals = int(m_g.group(0))
                if not (5 <= goals <= 90):
                    continue
                lbl = f"{ys}/{str(ys + 1)[-2:]}"
                rows.append({
                    "edition_id": f"{comp_id}_{ys}_{str(ys + 1)[-2:]}",
                    "comp_id": comp_id,
                    "season_label": lbl,
                    "year_start": ys,
                    "rank": 1,
                    "player_id": f"wiki_{slugify_nfkd(player)}",
                    "player_name": player,
                    "player_qid": None,
                    "espn_athlete_id": None,
                    "club_name": vals[c_i] if 0 <= c_i < len(vals) else None,
                    "goals": goals,
                    "penalties": np.nan,
                    "assists": np.nan,
                    "matches": np.nan,
                    "minutes": np.nan,
                    "direct_headshot_url": None,
                    "source": "wikipedia_stage2_5",
                    "gender": "men",
                })
                found += 1
        print(f"  [WIKI {comp_id:3s}] {url.split('/wiki/')[-1]} -> {found} rows")
        if found >= 15:
            break
    return pd.DataFrame(rows)

def scrape_puskas_full() -> pd.DataFrame:
    url = "https://en.wikipedia.org/wiki/FIFA_Pusk%C3%A1s_Award"
    tables = read_wiki_tables(url)
    rows: list[dict[str, Any]] = []
    for t_idx, tbl in enumerate(tables):
        cols = [flat_col(c) for c in tbl.columns]
        yr_i = next((i for i, c in enumerate(cols) if "year" in c or "edition" in c), -1)
        pl_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["player", "scorer", "winner", "nominee"])), -1)
        tm_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["team", "club"])), -1)
        rk_i = next((i for i, c in enumerate(cols) if any(k in c for k in ["rank", "place", "pos"])), -1)
        if pl_i < 0 or yr_i < 0:
            continue
        print(f"    [PUSKAS TBL {t_idx}] cols={cols} shape={tbl.shape}")
        last_yr = None
        for _, r in tbl.iterrows():
            vals = [clean_text(x) for x in r.values]
            yr = parse_year_start(vals[yr_i]) if yr_i < len(vals) else None
            if yr and 2009 <= yr <= 2026:
                last_yr = yr
            elif last_yr is not None:
                yr = last_yr
            else:
                continue
            player = vals[pl_i] if pl_i < len(vals) else ""
            if not player or player.lower() in {"nan", "player", "winner", "—", "-", "n/a", "tbd"}:
                continue
            rank = 1
            if 0 <= rk_i < len(vals):
                m_rk = re.search(r"\d+", vals[rk_i])
                if m_rk:
                    rank = int(m_rk.group(0))
            if rank > 3:
                continue
            rows.append({
                "award_id": "PUSKAS",
                "award_name": "FIFA Puskás Award",
                "year": yr,
                "season_label": f"{yr - 1}/{str(yr)[-2:]}",
                "rank": rank,
                "player_id": f"wiki_{slugify_nfkd(player)}",
                "player_name": player,
                "player_qid": None,
                "club_name": vals[tm_i] if 0 <= tm_i < len(vals) else None,
                "nationality": None,
                "points": None,
                "source": "wikipedia_stage2_5",
                "gender": "men",
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        print(f"    [PUSKAS PARSED] rows={len(df)} | years={sorted(df['year'].unique().tolist())}")
    else:
        print("    [PUSKAS PARSED] 0 rows")
    return df

def patch_awards() -> None:
    print("\n=== [2/4] PATCHING awards_history.parquet (PUSKAS + NFKD DEDUP) ===")
    path = GOLD_HISTORY / "awards_history.parquet"
    df = pd.read_parquet(path)
    before_n = len(df)
    puskas_new = scrape_puskas_full()
    if not puskas_new.empty:
        df = pd.concat([df, puskas_new], ignore_index=True)

    df["player_name"] = df["player_name"].map(clean_text)
    df = df[df["player_name"].ne("") & df["year"].notna()].copy()
    df["year"] = df["year"].astype(int)
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce").fillna(1).astype(int)
    df["_rich"] = (
        df["player_qid"].notna().astype(int) * 4
        + df["points"].notna().astype(int) * 2
        + df["club_name"].notna().astype(int)
        + df["nationality"].notna().astype(int)
    )
    df["_pkey"] = df["player_name"].map(slugify_nfkd)
    df = (
        df.sort_values(["award_id", "year", "rank", "_rich"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["award_id", "year", "rank", "_pkey"], keep="first")
        .drop(columns=["_rich", "_pkey"])
        .reset_index(drop=True)
    )
    df.to_parquet(path, index=False)
    chk = pd.read_parquet(path)
    pyrs = sorted(chk[chk["award_id"] == "PUSKAS"]["year"].unique().tolist())
    print(f"  [DISK VERIFY] awards_history: {before_n} -> {len(chk)} rows | PUSKAS years={pyrs}")

def patch_top_scorers() -> None:
    print("\n=== [3/4] PATCHING season_top_scorers.parquet (N1 + SAU + NFKD DEDUP) ===")
    path = GOLD_HISTORY / "season_top_scorers.parquet"
    base = pd.read_parquet(path)
    before_n = len(base)

    n1_df = scrape_league_scorers("N1", [
        "https://en.wikipedia.org/wiki/List_of_Eredivisie_top_scorers",
        "https://en.wikipedia.org/wiki/Eredivisie#Top_scorers",
    ])
    sau_df = scrape_league_scorers("SAU", [
        "https://en.wikipedia.org/wiki/List_of_Saudi_Pro_League_top_scorers",
        "https://en.wikipedia.org/wiki/Saudi_Pro_League_Golden_Boot",
        "https://en.wikipedia.org/wiki/Saudi_Pro_League#Top_scorers",
    ])

    frames = [f for f in [base, n1_df, sau_df] if not f.empty]
    combined = pd.concat(frames, ignore_index=True)
    combined["player_name"] = combined["player_name"].map(clean_text)
    combined = combined[combined["player_name"].ne("")].copy()
    combined["year_start"] = pd.to_numeric(combined["year_start"], errors="coerce").astype(int)

    combined["_prio"] = (
        combined["direct_headshot_url"].notna().astype(int) * 4
        + combined["player_qid"].notna().astype(int) * 3
        + combined["espn_athlete_id"].notna().astype(int) * 2
        + (combined["source"] == "open_matchday_2627").astype(int) * 3
        + combined["assists"].notna().astype(int)
    )
    combined["_pkey"] = combined["player_name"].map(slugify_nfkd)
    combined = (
        combined.sort_values(["comp_id", "year_start", "rank", "_prio"], ascending=[True, True, True, False])
        .drop_duplicates(subset=["comp_id", "year_start", "_pkey"], keep="first")
        .drop(columns=["_prio", "_pkey"])
        .reset_index(drop=True)
    )

    dups_26 = combined[combined["year_start"] == 2026]
    dup_groups = dups_26.groupby(["comp_id", "club_name", "goals"]).filter(lambda g: len(g) > 1)
    if not dup_groups.empty:
        print("  [REVIEW 2026 SAME-CLUB/GOALS PAIRS]:")
        print(dup_groups[["comp_id", "player_name", "club_name", "goals", "source"]].sort_values(["comp_id", "club_name"]).to_string(index=False))

    combined.to_parquet(path, index=False)
    chk = pd.read_parquet(path)
    print(f"  [DISK VERIFY] season_top_scorers: {before_n:,} -> {len(chk):,} rows")
    for c in ["N1", "SAU", "SP1", "I1", "E0"]:
        sub = chk[chk["comp_id"] == c]
        print(f"    {c:4s}: rows={len(sub):3d} | seasons={sub['year_start'].nunique():3d} ({sub['year_start'].min()}..{sub['year_start'].max()})")

def inspect_stage3_routes() -> None:
    print("\n=== [4/4] INSPECTING STAGE 3 ROUTES ===")
    app_dir = ROOT / "app"
    if not app_dir.exists():
        print("  [WARN] app/ directory not found")
        return
    for p in sorted(app_dir.glob("*.py")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        hits = [
            f"  L{i}: {line.strip()}"
            for i, line in enumerate(txt.splitlines(), 1)
            if re.search(r"@(router|app)\.(get|post|put|delete)\(", line)
        ]
        if hits:
            print(f"[{p.relative_to(ROOT)}] {len(hits)} routes:")
            for h in hits:
                print(h)

def main() -> None:
    patch_espn_live()
    patch_awards()
    patch_top_scorers()
    inspect_stage3_routes()
    print("\n=== STAGE 2.5 PATCH COMPLETE ===")

if __name__ == "__main__":
    main()