import json
import math
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

USER_AGENT = "PitchAtlasLiveSync/2.2 (https://github.com/pitchatlas) python-urllib"
ROOT = Path(__file__).resolve().parent.parent
LIVE_DIR = ROOT / "artifacts/gold/live"
LIVE_DIR.mkdir(parents=True, exist_ok=True)

LEAGUES = [
    {"comp_id": "EPL", "name": "Premier League",          "espn": "eng.1",          "ucl": 4, "rel": 3},
    {"comp_id": "SP1", "name": "La Liga",                 "espn": "esp.1",          "ucl": 4, "rel": 3},
    {"comp_id": "SA",  "name": "Serie A",                 "espn": "ita.1",          "ucl": 4, "rel": 3},
    {"comp_id": "BL1", "name": "Bundesliga",              "espn": "ger.1",          "ucl": 4, "rel": 3},
    {"comp_id": "FL1", "name": "Ligue 1",                 "espn": "fra.1",          "ucl": 3, "rel": 3},
    {"comp_id": "UCL", "name": "UEFA Champions League",   "espn": "uefa.champions", "ucl": 8, "rel": 0},
    {"comp_id": "EGY", "name": "Egyptian Premier League", "espn": "egy.1",          "ucl": 2, "rel": 3},
    {"comp_id": "SAU", "name": "Saudi Pro League",        "espn": "ksa.1",          "ucl": 3, "rel": 3},
]

def build_date_windows(start_d: date, end_d: date, step_days: int = 20) -> list[str]:
    windows = []
    cur = start_d
    while cur <= end_d:
        nxt = min(end_d, cur + timedelta(days=step_days - 1))
        windows.append(f"{cur.strftime('%Y%m%d')}-{nxt.strftime('%Y%m%d')}")
        cur = nxt + timedelta(days=1)
    return windows

def fetch_json(url: str) -> tuple[int, dict | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return -1, None

def fetch_espn_window(espn_code: str, date_rng: str) -> list[dict]:
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={date_rng}&limit=100"
    code, data = fetch_json(url)
    if code != 200 or not data:
        # Fallback: drop limit param
        code2, data2 = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={date_rng}")
        if code2 != 200 or not data2:
            return []
        data = data2
    rows = []
    for ev in data.get("events", []):
        comps = ev.get("competitions") or []
        if not comps:
            continue
        c = comps[0]
        teams = c.get("competitors") or []
        if len(teams) != 2:
            continue
        home = next((t for t in teams if t.get("homeAway") == "home"), teams[0])
        away = next((t for t in teams if t.get("homeAway") == "away"), teams[1])
        st = (ev.get("status") or {}).get("type") or {}
        completed = bool(st.get("completed", False))
        hg = int(home["score"]) if completed and str(home.get("score", "")).isdigit() else None
        ag = int(away["score"]) if completed and str(away.get("score", "")).isdigit() else None
        rows.append({
            "event_id": str(ev.get("id", "")),
            "date": str(ev.get("date", ""))[:10],
            "state": st.get("state", "pre"),
            "completed": completed,
            "is_neutral": bool(c.get("neutralSite", False)),
            "home_team": (home.get("team") or {}).get("displayName", ""),
            "away_team": (away.get("team") or {}).get("displayName", ""),
            "home_goals": hg,
            "away_goals": ag,
        })
    return rows

def fetch_espn_standings(espn_code: str) -> list[dict]:
    code, data = fetch_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_code}/standings?season=2026")
    if code != 200 or not data:
        code, data = fetch_json(f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_code}/standings")
    if code != 200 or not data:
        return []
    out = []
    for child in data.get("children", []):
        for entry in (child.get("standings") or {}).get("entries", []):
            team_name = (entry.get("team") or {}).get("displayName", "")
            st = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
            if team_name:
                out.append({
                    "team": team_name,
                    "mp": int(st.get("gamesPlayed", 0) or 0),
                    "w": int(st.get("wins", 0) or 0),
                    "d": int(st.get("ties", 0) or 0),
                    "l": int(st.get("losses", 0) or 0),
                    "gf": int(st.get("pointsFor", 0) or 0),
                    "ga": int(st.get("pointsAgainst", 0) or 0),
                    "gd": int(st.get("pointDifferential", 0) or 0),
                    "pts": int(st.get("points", 0) or 0),
                })
    return out

def fit_dc_numpy(played: pd.DataFrame, half_life_days: float = 150.0) -> dict:
    df = played.dropna(subset=["home_goals", "away_goals"]).copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    t_idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    if n < 2 or len(df) < 10:
        return {"attack": {t: 0.0 for t in teams}, "defense": {t: 0.0 for t in teams}, "home_adv": 0.22, "rho": -0.08}
    dates = pd.to_datetime(df["date"], errors="coerce")
    t_now = dates.max()
    days_ago = (t_now - dates).dt.days.fillna(0).clip(lower=0).to_numpy(dtype=float)
    w = np.exp(-(math.log(2.0) / half_life_days) * days_ago)
    hi = df["home_team"].map(t_idx).to_numpy()
    ai = df["away_team"].map(t_idx).to_numpy()
    hg = df["home_goals"].astype(float).to_numpy()
    ag = df["away_goals"].astype(float).to_numpy()
    avg_g = max(0.8, float(np.average(np.concatenate([hg, ag]), weights=np.concatenate([w, w]))))
    ha = math.log(max(1.05, float(np.average(hg, weights=w) / max(0.3, np.average(ag, weights=w)))))
    att, dfn = np.zeros(n), np.zeros(n)
    for _ in range(20):
        for i in range(n):
            hm, am = (hi == i), (ai == i)
            sc = np.sum(w[hm] * hg[hm]) + np.sum(w[am] * ag[am]) + 1.5 * avg_g
            es = np.sum(w[hm] * np.exp(dfn[ai[hm]] + ha)) + np.sum(w[am] * np.exp(dfn[hi[am]])) + 1.5
            att[i] = math.log(max(0.15, sc / max(0.15, es)))
            co = np.sum(w[hm] * ag[hm]) + np.sum(w[am] * hg[am]) + 1.5 * avg_g
            ec = np.sum(w[hm] * np.exp(att[ai[hm]])) + np.sum(w[am] * np.exp(att[hi[am]] + ha)) + 1.5
            dfn[i] = math.log(max(0.15, co / max(0.15, ec)))
        att -= att.mean()
    return {"attack": dict(zip(teams, att)), "defense": dict(zip(teams, dfn)), "home_adv": ha, "rho": -0.08}

def compute_elo(played: pd.DataFrame) -> dict[str, float]:
    ratings = {}
    for r in played.dropna(subset=["home_goals", "away_goals"]).sort_values("date").itertuples(index=False):
        rh, ra = ratings.get(r.home_team, 1500.0), ratings.get(r.away_team, 1500.0)
        eh = 1.0 / (1.0 + 10.0 ** (-((rh + (0.0 if r.is_neutral else 65.0) - ra) / 400.0)))
        hg, ag = int(r.home_goals), int(r.away_goals)
        sh = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        mov = math.log(gd + 1.0) * (2.2 / (abs(rh - ra) * 0.001 + 2.2)) if gd > 0 else 1.0
        d = 24.0 * mov * (sh - eh)
        ratings[r.home_team] = rh + d
        ratings[r.away_team] = ra - d
    return ratings

def match_probs_dc(model: dict, home: str, away: str, neutral: bool = False) -> dict:
    ha = 0.0 if neutral else model["home_adv"]
    lam = float(np.exp(np.clip(model["attack"].get(home, 0.0) + model["defense"].get(away, 0.0) + ha, -3.5, 2.5)))
    mu = float(np.exp(np.clip(model["attack"].get(away, 0.0) + model["defense"].get(home, 0.0), -3.5, 2.5)))
    ks = np.arange(8)
    facts = np.array([math.factorial(k) for k in ks], dtype=float)
    grid = np.outer(np.exp(-lam) * (lam ** ks) / facts, np.exp(-mu) * (mu ** ks) / facts)
    rho = model["rho"]
    grid[0, 0] *= max(1e-6, 1.0 - lam * mu * rho)
    grid[1, 0] *= max(1e-6, 1.0 + mu * rho)
    grid[0, 1] *= max(1e-6, 1.0 + lam * rho)
    grid[1, 1] *= max(1e-6, 1.0 - rho)
    grid /= grid.sum()
    return {
        "p_home": round(float(np.tril(grid, -1).sum()) * 100, 1),
        "p_draw": round(float(np.trace(grid)) * 100, 1),
        "p_away": round(float(np.triu(grid, 1).sum()) * 100, 1),
        "xG_home": round(lam, 2), "xG_away": round(mu, 2),
    }

def simulate_league(lg: dict, df: pd.DataFrame, official_st: list[dict], n_sims: int = 10000):
    played = df[df["completed"]].copy()
    rem = df[~df["completed"]].copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    if not teams or played.empty:
        return pd.DataFrame(), pd.DataFrame()

    # Prefer ESPN official standings if available (captures point deductions!)
    if official_st:
        stats = {r["team"]: r for r in official_st}
        for t in teams:
            stats.setdefault(t, {"team": t, "mp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0})
        teams = sorted(stats.keys())
    else:
        stats = {t: {"team": t, "mp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0} for t in teams}
        for r in played.itertuples(index=False):
            if pd.isna(r.home_goals) or pd.isna(r.away_goals):
                continue
            hg, ag = int(r.home_goals), int(r.away_goals)
            sh, sa = stats[r.home_team], stats[r.away_team]
            sh["mp"] += 1; sa["mp"] += 1
            sh["gf"] += hg; sh["ga"] += ag; sh["gd"] = sh["gf"] - sh["ga"]
            sa["gf"] += ag; sa["ga"] += hg; sa["gd"] = sa["gf"] - sa["ga"]
            if hg > ag:
                sh["w"] += 1; sh["pts"] += 3; sa["l"] += 1
            elif ag > hg:
                sa["w"] += 1; sa["pts"] += 3; sh["l"] += 1
            else:
                sh["d"] += 1; sh["pts"] += 1; sa["d"] += 1; sa["pts"] += 1

    model = fit_dc_numpy(played)
    elo = compute_elo(played)
    n_teams = len(teams)
    t_idx = {t: i for i, t in enumerate(teams)}
    pts = np.broadcast_to(np.array([stats[t]["pts"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gd = np.broadcast_to(np.array([stats[t]["gd"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gf = np.broadcast_to(np.array([stats[t]["gf"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    rng = np.random.default_rng(42)
    att, dfn, ha = model["attack"], model["defense"], model["home_adv"]
    upcoming = []
    for fx in rem.sort_values("date").itertuples(index=False):
        if fx.home_team not in t_idx or fx.away_team not in t_idx:
            continue
        hi, ai = t_idx[fx.home_team], t_idx[fx.away_team]
        lam = float(np.exp(np.clip(att.get(fx.home_team, 0.0) + dfn.get(fx.away_team, 0.0) + (0.0 if fx.is_neutral else ha), -3.5, 2.5)))
        mu = float(np.exp(np.clip(att.get(fx.away_team, 0.0) + dfn.get(fx.home_team, 0.0), -3.5, 2.5)))
        hg_s, ag_s = rng.poisson(lam, size=n_sims), rng.poisson(mu, size=n_sims)
        pts[hi] += (hg_s > ag_s) * 3 + (hg_s == ag_s)
        pts[ai] += (ag_s > hg_s) * 3 + (hg_s == ag_s)
        gd[hi] += (hg_s - ag_s); gd[ai] += (ag_s - hg_s)
        gf[hi] += hg_s; gf[ai] += ag_s
        if len(upcoming) < 12:
            upcoming.append({"comp_id": lg["comp_id"], "date": fx.date, "home_team": fx.home_team, "away_team": fx.away_team, **match_probs_dc(model, fx.home_team, fx.away_team, fx.is_neutral)})

    score = pts * 1_000_000.0 + gd * 1_000.0 + gf + rng.uniform(0, 0.01, size=(n_teams, n_sims))
    order = np.argsort(-score, axis=0)
    ranks = np.empty_like(order)
    ranks[order, np.arange(n_sims)[None, :]] = np.arange(1, n_teams + 1)[:, None]
    out_rows = []
    for i, t in enumerate(teams):
        st = stats[t]
        out_rows.append({
            "comp_id": lg["comp_id"], "comp_name": lg["name"], "team": t,
            "mp": st["mp"], "w": st["w"], "d": st["d"], "l": st["l"],
            "gf": st["gf"], "ga": st["ga"], "gd": st["gd"], "pts": st["pts"],
            "elo": round(elo.get(t, 1500.0), 1),
            "exp_pts": round(float(pts[i].mean()), 1),
            "title_prob": round(float((ranks[i] == 1).mean()) * 100, 2),
            "ucl_prob": round(float((ranks[i] <= lg["ucl"]).mean()) * 100, 2) if lg["ucl"] else 0.0,
            "relegation_prob": round(float((ranks[i] > n_teams - lg["rel"]).mean()) * 100, 2) if lg["rel"] else 0.0,
        })
    tdf = pd.DataFrame(out_rows).sort_values(["pts", "gd", "gf", "exp_pts"], ascending=False).reset_index(drop=True)
    tdf.insert(2, "pos", np.arange(1, len(tdf) + 1))
    return tdf, pd.DataFrame(upcoming)

def main():
    t0 = time.time()
    windows = build_date_windows(date(2026, 8, 1), date(2027, 6, 5), step_days=20)
    by_comp = {lg["comp_id"]: {} for lg in LEAGUES}
    official_st = {}

    with ThreadPoolExecutor(max_workers=12) as ex:
        ev_futs = {ex.submit(fetch_espn_window, lg["espn"], w): lg for lg in LEAGUES for w in windows}
        st_futs = {ex.submit(fetch_espn_standings, lg["espn"]): lg for lg in LEAGUES}
        for fut in as_completed(ev_futs):
            lg = ev_futs[fut]
            for r in fut.result():
                r["comp_id"] = lg["comp_id"]
                by_comp[lg["comp_id"]][r["event_id"]] = r
        for fut in as_completed(st_futs):
            official_st[st_futs[fut]["comp_id"]] = fut.result()

    all_m, all_t, all_u = [], [], []
    for lg in LEAGUES:
        rows = list(by_comp[lg["comp_id"]].values())
        if not rows:
            print(f"  [LIVE] {lg['comp_id']:4s}: 0 events | standings={len(official_st.get(lg['comp_id'], []))}")
            continue
        df = pd.DataFrame(rows)
        all_m.append(df)
        tdf, udf = simulate_league(lg, df, official_st.get(lg["comp_id"], []), n_sims=10000)
        if not tdf.empty:
            all_t.append(tdf)
        if not udf.empty:
            all_u.append(udf)
        print(f"  [LIVE] {lg['comp_id']:4s}: played={int(df['completed'].sum()):3d} | rem={int((~df['completed']).sum()):3d} | teams={len(tdf)}")

    updated_at = datetime.now(timezone.utc).isoformat()
    if all_m:
        pd.concat(all_m, ignore_index=True).to_parquet(LIVE_DIR / "live_matches_current.parquet", index=False)
    if all_t:
        t_all = pd.concat(all_t, ignore_index=True)
        t_all.to_parquet(LIVE_DIR / "live_standings_probs.parquet", index=False)
        (LIVE_DIR / "live_standings_probs.json").write_text(json.dumps({"updated_at": updated_at, "rows": t_all.to_dict("records")}, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n--- LIVE EPL TOP 6 (2026/27 + 10k Monte Carlo) ---")
        print(t_all[t_all["comp_id"] == "EPL"].head(6)[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob", "ucl_prob"]].to_string(index=False))
        egy = t_all[t_all["comp_id"] == "EGY"].head(5)
        if not egy.empty:
            print("\n--- LIVE EGYPTIAN PREMIER LEAGUE TOP 5 ---")
            print(egy[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob"]].to_string(index=False))
    if all_u:
        u_all = pd.concat(all_u, ignore_index=True)
        u_all.to_parquet(LIVE_DIR / "upcoming_match_probs.parquet", index=False)
        (LIVE_DIR / "upcoming_match_probs.json").write_text(json.dumps({"updated_at": updated_at, "rows": u_all.to_dict("records")}, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n--- NEXT UPCOMING MATCH PROBS (Dixon-Coles) ---")
        print(u_all.head(6).to_string(index=False))
    print(f"\n[LIVE SYNC DONE] {time.time()-t0:.1f}s -> {LIVE_DIR}")

if __name__ == "__main__":
    main()
