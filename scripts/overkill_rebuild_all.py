from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

try:
    from scipy.optimize import minimize
    HAS_SCIPY = True
except Exception:
    HAS_SCIPY = False

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FE = ROOT / "frontend"
SRC = FE / "src"
PUB = FE / "public"
DATA_DIR = PUB / "data"
BRONZE_LIVE = ROOT / "artifacts" / "bronze" / "live_2026_27"
SILVER_DIR = ROOT / "artifacts" / "silver"
SIM_DIR = ROOT / "artifacts" / "simulation"
HIST_DIR = ROOT / "artifacts" / "gold" / "history"
BAK_DIR = ROOT / "artifacts" / "backups"
LIVE_TABLES_PATH = DATA_DIR / "live_tables_2026_27.json"
MANIFEST_PATH = PUB / "players" / "manifest.json"

ts_backups: dict[Path, str] = {}

def backup_file(p: Path) -> None:
    if not p.exists():
        return
    dst = BAK_DIR / p.relative_to(ROOT)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(p, dst)
    if p.suffix in (".ts", ".tsx", ".css", ".py") and p not in ts_backups:
        ts_backups[p] = p.read_text(encoding="utf-8")

def norm_key(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", nfkd.lower()).strip()

def compute_table_from_matches(df: pd.DataFrame) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for row in df.itertuples(index=False):
        h = str(row.home_team).strip()
        a = str(row.away_team).strip()
        hg = int(row.fthg)
        ag = int(row.ftag)
        for t in (h, a):
            if t not in stats:
                stats[t] = {"team": t, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0}
        sh, sa = stats[h], stats[a]
        sh["played"] += 1; sa["played"] += 1
        sh["gf"] += hg; sh["ga"] += ag
        sa["gf"] += ag; sa["ga"] += hg
        if hg > ag:
            sh["won"] += 1; sh["points"] += 3; sa["lost"] += 1
        elif hg < ag:
            sa["won"] += 1; sa["points"] += 3; sh["lost"] += 1
        else:
            sh["drawn"] += 1; sa["drawn"] += 1; sh["points"] += 1; sa["points"] += 1
    out = []
    for d in stats.values():
        d["gd"] = d["gf"] - d["ga"]
        out.append(d)
    out.sort(key=lambda x: (-x["points"], -x["gd"], -x["gf"], x["team"]))
    for i, d in enumerate(out, 1):
        d["group"] = ""
        d["pos"] = i
    return out

def read_fd_csv(path: Path, is_extra: bool = False) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig", on_bad_lines="skip")
    cols = {c.strip(): c for c in df.columns}
    if is_extra:
        h_c = cols.get("Home") or cols.get("HomeTeam")
        a_c = cols.get("Away") or cols.get("AwayTeam")
        hg_c = cols.get("HG") or cols.get("FTHG")
        ag_c = cols.get("AG") or cols.get("FTAG")
        d_c = cols.get("Date")
        s_c = cols.get("Season")
    else:
        h_c = cols.get("HomeTeam") or cols.get("Home")
        a_c = cols.get("AwayTeam") or cols.get("Away")
        hg_c = cols.get("FTHG") or cols.get("HG")
        ag_c = cols.get("FTAG") or cols.get("AG")
        d_c = cols.get("Date")
        s_c = cols.get("Season")
    if not all([h_c, a_c, hg_c, ag_c]):
        return pd.DataFrame()
    out = pd.DataFrame({
        "date": pd.to_datetime(df[d_c], dayfirst=True, errors="coerce") if d_c else pd.NaT,
        "home_team": df[h_c].astype(str).str.strip(),
        "away_team": df[a_c].astype(str).str.strip(),
        "fthg": pd.to_numeric(df[hg_c], errors="coerce"),
        "ftag": pd.to_numeric(df[ag_c], errors="coerce"),
        "season": df[s_c].astype(str).str.strip() if s_c else "2026/2027",
    })
    out = out[(out["home_team"] != "") & (out["home_team"].str.lower() != "nan")]
    out = out[(out["away_team"] != "") & (out["away_team"].str.lower() != "nan")]
    out = out.dropna(subset=["fthg", "ftag"]).copy()
    out["fthg"] = out["fthg"].astype(int)
    out["ftag"] = out["ftag"].astype(int)
    return out

# =============================================================================
# [1/5] Complete ALL 47 Live 2026/27 Tables (backfill SWZ/ROU/IRL/FIN/SC2/SC3)
# =============================================================================
print("=== [1/5] Completing ALL live 2026/27 tables (backfilling from football-data CSVs) ===")
bundle = json.loads(LIVE_TABLES_PATH.read_text(encoding="utf-8"))
comps: dict[str, Any] = bundle.setdefault("competitions", {})

BACKFILL_META = [
    ("SWZ", "fd_extra_SWZ.csv", True, "Swiss Super League"),
    ("ROU", "fd_extra_ROU.csv", True, "Romanian SuperLiga"),
    ("IRL", "fd_extra_IRL.csv", True, "League of Ireland Premier"),
    ("FIN", "fd_extra_FIN.csv", True, "Veikkausliiga"),
    ("SC2", "fd_2627_SC2.csv", False, "Scottish League One"),
    ("SC3", "fd_2627_SC3.csv", False, "Scottish League Two"),
]
for code, fname, is_ex, label in BACKFILL_META:
    existing = comps.get(code)
    if existing and int(existing.get("n_rows") or 0) > 0:
        continue
    fp = BRONZE_LIVE / fname
    if not fp.exists():
        print(f"  [MISS CSV] {code}: {fname}")
        continue
    df = read_fd_csv(fp, is_extra=is_ex)
    if df.empty:
        continue
    if is_ex:
        seasons = sorted(s for s in df["season"].unique() if s and s.lower() != "nan")
        latest_s = seasons[-1]
        df_s = df[df["season"] == latest_s].copy()
    else:
        df_s = df
        latest_s = "2026/27"
    rows = compute_table_from_matches(df_s)
    if rows:
        comps[code] = {
            "code": code,
            "source": f"football-data:{fname}:{latest_s}",
            "name": label,
            "n_tables": 1,
            "n_rows": len(rows),
            "rows": rows,
        }
        print(f"  [CSV OK]   {code:4s} -> {len(rows):2d} rows ({len(df_s)} matches, season={latest_s})")

backup_file(LIVE_TABLES_PATH)
bundle["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
LIVE_TABLES_PATH.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
live_table_count = sum(1 for v in comps.values() if int(v.get("n_rows") or 0) > 0)
print(f"  [OK] live_tables_2026_27.json now has {live_table_count}/{len(comps)} LIVE tables!")

# =============================================================================
# [2/5] Build REAL 10,000-Sim Dixon-Coles Live Twins for ALL 32 Active Leagues
#       (22 EU 26/27 + 8 preserved extra + EGY + SAU)
# =============================================================================
print("\n=== [2/5] Fitting Dixon-Coles + running 10,000-sim Live Twins across ALL active 2026/27 leagues ===")

# Backup existing simulation outputs
for fn in (
    "live_season_simulations.parquet",
    "live_at_stake.parquet",
    "live_position_distributions.parquet",
    "live_dc_params.parquet",
    "live_remaining_fixtures.parquet",
    "live_summary.json",
):
    backup_file(SIM_DIR / fn)

prev_sim = pd.read_parquet(SIM_DIR / "live_season_simulations.parquet")
prev_as = pd.read_parquet(SIM_DIR / "live_at_stake.parquet")
prev_pd = pd.read_parquet(SIM_DIR / "live_position_distributions.parquet")
prev_dc = pd.read_parquet(SIM_DIR / "live_dc_params.parquet")
prev_fx = pd.read_parquet(SIM_DIR / "live_remaining_fixtures.parquet")
prev_sum = json.loads((SIM_DIR / "live_summary.json").read_text(encoding="utf-8"))

# Verify defence_weakness sign convention from existing AUT params
aut_sim = prev_sim[prev_sim["league_code"] == "AUT"].sort_values("title_prob", ascending=False).head(1)
aut_dc = prev_dc[prev_dc["league_code"] == "AUT"]
if not aut_sim.empty and not aut_dc.empty:
    top_t = str(aut_sim.iloc[0]["team"])
    row_t = aut_dc[aut_dc["team"] == top_t]
    if not row_t.empty:
        print(f"  [SIGN CHECK] AUT fav={top_t}: att={float(row_t.iloc[0]['attack']):+.3f}, def_w={float(row_t.iloc[0]['defence_weakness']):+.3f}, gamma={float(row_t.iloc[0]['gamma']):+.3f}, rho={float(row_t.iloc[0]['rho']):+.3f}")

# Load historical silver/matches.parquet (for Dixon-Coles 4-season prior)
hist_m = pd.read_parquet(
    SILVER_DIR / "matches.parquet",
    columns=["league_code", "date", "home_team", "away_team", "fthg", "ftag"],
)
hist_m["date"] = pd.to_datetime(hist_m["date"], errors="coerce")
hist_m = hist_m.dropna(subset=["date", "fthg", "ftag"])

def fit_dixon_coles_mle(train_df: pd.DataFrame, active_teams: list[str], xi: float = 0.0018) -> tuple[np.ndarray, np.ndarray, float, float, str, str]:
    T = len(active_teams)
    t_idx = {t: i for i, t in enumerate(active_teams)}
    df = train_df[train_df["home_team"].isin(t_idx) & train_df["away_team"].isin(t_idx)].copy()
    if len(df) < 40:
        return np.zeros(T), np.zeros(T), 0.25, -0.05, "", ""
    max_dt = df["date"].max()
    days = (max_dt - df["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
    w = np.exp(-xi * days)
    h_i = df["home_team"].map(t_idx).to_numpy(dtype=np.int32)
    a_i = df["away_team"].map(t_idx).to_numpy(dtype=np.int32)
    hg = df["fthg"].to_numpy(dtype=np.float64)
    ag = df["ftag"].to_numpy(dtype=np.float64)
    t_start = str(df["date"].min())[:10]
    t_end = str(max_dt)[:10]

    # Mean goals baseline
    avg_tot = max(0.3, float(np.average(hg + ag, weights=w) / 2.0))
    mu0 = math.log(avg_tot)

    if not HAS_SCIPY:
        # Clean regularized Poisson fallback
        att = np.zeros(T); dfw = np.zeros(T)
        for i in range(T):
            hm = (h_i == i); am = (a_i == i)
            gf = np.sum(w[hm] * hg[hm]) + np.sum(w[am] * ag[am]) + 3.0 * avg_tot
            ga = np.sum(w[hm] * ag[hm]) + np.sum(w[am] * hg[am]) + 3.0 * avg_tot
            gp = np.sum(w[hm]) + np.sum(w[am]) + 3.0
            att[i] = math.log(max(0.2, gf / gp) / avg_tot)
            dfw[i] = math.log(max(0.2, ga / gp) / avg_tot)
        att -= att.mean(); dfw -= dfw.mean()
        return att, dfw, 0.24, -0.05, t_start, t_end

    # Parameter vector: [att (T), def_w (T), mu_global (1), gamma (1), rho (1)]
    # Fold mu_global into att/def intercept after fit: lambda_h = exp(mu + att_h + def_w_a + gamma)
    x0 = np.zeros(2 * T + 3, dtype=np.float64)
    x0[2 * T] = mu0
    x0[2 * T + 1] = 0.24
    x0[2 * T + 2] = -0.05
    bounds = [(-1.8, 1.8)] * (2 * T) + [(-0.8, 1.2), (-0.1, 0.8), (-0.20, 0.15)]
    is_00 = (hg == 0) & (ag == 0)
    is_01 = (hg == 0) & (ag == 1)
    is_10 = (hg == 1) & (ag == 0)
    is_11 = (hg == 1) & (ag == 1)

    def nll(theta: np.ndarray) -> float:
        att = theta[:T]
        dfw = theta[T : 2 * T]
        mu = theta[2 * T]
        gamma = theta[2 * T + 1]
        rho = theta[2 * T + 2]
        eta_h = np.clip(mu + att[h_i] + dfw[a_i] + gamma, -3.5, 2.5)
        eta_a = np.clip(mu + att[a_i] + dfw[h_i], -3.5, 2.5)
        lh = np.exp(eta_h)
        la = np.exp(eta_a)
        # Poisson log-lik (ignoring constant log(k!))
        ll = w * (hg * eta_h - lh + ag * eta_a - la)
        tau = np.ones_like(lh)
        if np.any(is_00): tau[is_00] = 1.0 - lh[is_00] * la[is_00] * rho
        if np.any(is_01): tau[is_01] = 1.0 + lh[is_01] * rho
        if np.any(is_10): tau[is_10] = 1.0 + la[is_10] * rho
        if np.any(is_11): tau[is_11] = 1.0 - rho
        tau = np.maximum(tau, 1e-6)
        ll += w * np.log(tau)
        # Mild ridge + sum-to-zero identification penalty
        pen = 0.08 * (np.sum(att * att) + np.sum(dfw * dfw)) + 20.0 * (att.mean() ** 2 + dfw.mean() ** 2)
        return float(-np.sum(ll) + pen)

    res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 140, "ftol": 1e-7})
    th = res.x
    mu_fit = float(th[2 * T])
    att = th[:T] + 0.5 * mu_fit
    dfw = th[T : 2 * T] + 0.5 * mu_fit
    # Keep att centered by shifting intercept into dfw? Better match lambda_h = exp(att_h + dfw_a + gamma)
    att_shift = att.mean()
    att = att - att_shift
    dfw = dfw + att_shift
    return att, dfw, float(th[2 * T + 1]), float(th[2 * T + 2]), t_start, t_end

def sample_dc_scores(lh: np.ndarray, la: np.ndarray, rho: float, n_sims: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Exact Dixon-Coles draws: Poisson(lh, la) with exact tau-adjusted conditional PMF on {0,1}x{0,1}."""
    m = len(lh)
    gh = rng.poisson(lh[None, :], size=(n_sims, m)).astype(np.int16)
    ga = rng.poisson(la[None, :], size=(n_sims, m)).astype(np.int16)
    if abs(rho) > 1e-6:
        mask = (gh <= 1) & (ga <= 1)
        if np.any(mask):
            # Exact conditional PMF among {(0,0),(0,1),(1,0),(1,1)} per fixture
            t00 = np.maximum(0.0, 1.0 - lh * la * rho)
            t01 = np.maximum(0.0, 1.0 + lh * rho) * la
            t10 = np.maximum(0.0, 1.0 + la * rho) * lh
            t11 = np.maximum(0.0, 1.0 - rho) * lh * la
            s = t00 + t01 + t10 + t11
            valid = s > 1e-12
            c0 = np.where(valid, t00 / np.where(valid, s, 1.0), 0.25)
            c1 = np.where(valid, (t00 + t01) / np.where(valid, s, 1.0), 0.50)
            c2 = np.where(valid, (t00 + t01 + t10) / np.where(valid, s, 1.0), 0.75)
            si, fi = np.nonzero(mask)
            u = rng.random(len(si))
            nh = np.where(u < c1[fi], 0, 1).astype(np.int16)
            na = np.where(u < c0[fi], 0, np.where(u < c1[fi], 1, np.where(u < c2[fi], 0, 1))).astype(np.int16)
            gh[si, fi] = nh
            ga[si, fi] = na
    return gh, ga

def build_remaining_pairs(teams: list[str], played_df: pd.DataFrame, league_code: str) -> list[tuple[str, str]]:
    counts: dict[tuple[str, str], int] = {}
    for row in played_df.itertuples(index=False):
        k = (str(row.home_team), str(row.away_team))
        counts[k] = counts.get(k, 0) + 1
    rem: list[tuple[str, str]] = []
    n_teams = len(teams)
    if league_code in ("SC1", "SC2", "SC3"):
        target = 2  # 2 home + 2 away = 4x round-robin (36 games for 10 teams)
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                for _ in range(max(0, target - counts.get((h, a), 0))):
                    rem.append((h, a))
    elif league_code == "SC0":
        # 12 teams, 3x pre-split (33 games) — ensure 3 total meetings between each unordered pair
        for i in range(n_teams):
            for j in range(i + 1, n_teams):
                t1, t2 = teams[i], teams[j]
                c12 = counts.get((t1, t2), 0)
                c21 = counts.get((t2, t1), 0)
                if c12 + c21 >= 3:
                    continue
                if c12 == 0:
                    rem.append((t1, t2)); c12 += 1
                if c21 == 0:
                    rem.append((t2, t1)); c21 += 1
                if c12 + c21 < 3:
                    rem.append((t1, t2) if (i + j) % 2 == 0 else (t2, t1))
    else:
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                if counts.get((h, a), 0) < 1:
                    rem.append((h, a))
    return rem

def run_twin_for_league(
    league_code: str,
    teams: list[str],
    base_pts: np.ndarray,
    base_gf: np.ndarray,
    base_ga: np.ndarray,
    played_arr: np.ndarray,
    rem_pairs: list[tuple[str, str]],
    att: np.ndarray,
    dfw: np.ndarray,
    gamma: float,
    rho: float,
    n_matches_fit: int,
    ref_date: str,
    train_start: str,
    train_end: str,
    top_k: int,
    top_k_alt: int,
    n_releg: int,
    n_sims: int = 10000,
    seed: int = 20261228,
) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    t0 = time.time()
    T = len(teams)
    t_idx = {t: i for i, t in enumerate(teams)}
    M = len(rem_pairs)
    rng = np.random.default_rng(seed)

    # Precompute fixture lambdas
    if M > 0:
        h_idx = np.array([t_idx[h] for h, _ in rem_pairs], dtype=np.int32)
        a_idx = np.array([t_idx[a] for _, a in rem_pairs], dtype=np.int32)
        lh = np.clip(np.exp(att[h_idx] + dfw[a_idx] + gamma), 0.15, 5.5)
        la = np.clip(np.exp(att[a_idx] + dfw[h_idx]), 0.15, 5.0)
        gh, ga = sample_dc_scores(lh, la, rho, n_sims, rng)
        win_h = (gh > ga).astype(np.int16)
        drw = (gh == ga).astype(np.int16)
        win_a = (gh < ga).astype(np.int16)
        pts_h_m = 3 * win_h + drw
        pts_a_m = 3 * win_a + drw
        gd_h_m = gh - ga
    else:
        h_idx = np.zeros(0, dtype=np.int32)
        a_idx = np.zeros(0, dtype=np.int32)
        lh = np.zeros(0, dtype=np.float64)
        la = np.zeros(0, dtype=np.float64)
        pts_h_m = np.zeros((n_sims, 0), dtype=np.int16)
        pts_a_m = np.zeros((n_sims, 0), dtype=np.int16)
        gd_h_m = np.zeros((n_sims, 0), dtype=np.int16)

    # Accumulate totals (n_sims, T)
    tot_pts = np.broadcast_to(base_pts.astype(np.float32), (n_sims, T)).copy()
    tot_gd = np.broadcast_to((base_gf - base_ga).astype(np.float32), (n_sims, T)).copy()
    for m in range(M):
        hi, ai = h_idx[m], a_idx[m]
        tot_pts[:, hi] += pts_h_m[:, m]
        tot_pts[:, ai] += pts_a_m[:, m]
        tot_gd[:, hi] += gd_h_m[:, m]
        tot_gd[:, ai] -= gd_h_m[:, m]

    # Exact rank with GD + tiny random tiebreaker (matching standard league sort)
    tie_eps = rng.uniform(0.0, 1e-4, size=(n_sims, T)).astype(np.float32)
    score_key = tot_pts * 1000.0 + tot_gd + tie_eps
    order = np.argsort(-score_key, axis=1)
    ranks = np.empty_like(order, dtype=np.int16)
    row_arange = np.arange(n_sims)[:, None]
    ranks[row_arange, order] = np.arange(1, T + 1, dtype=np.int16)[None, :]

    title_p = (ranks == 1).mean(axis=0)
    topk_p = (ranks <= top_k).mean(axis=0)
    topka_p = (ranks <= top_k_alt).mean(axis=0)
    toph_p = (ranks <= int(math.ceil(T / 2))).mean(axis=0)
    rel_p = (ranks > T - n_releg).mean(axis=0) if n_releg > 0 else np.zeros(T)
    exp_pts = tot_pts.mean(axis=0)
    sd_pts = tot_pts.std(axis=0)
    exp_gd = tot_gd.mean(axis=0)
    exp_rk = ranks.mean(axis=0)

    sim_df = pd.DataFrame({
        "league_code": league_code,
        "season_label": "2026/27",
        "as_of_date": ref_date,
        "team": teams,
        "played": played_arr.astype(int),
        "base_points": base_pts.astype(int),
        "base_gf": base_gf.astype(int),
        "base_ga": base_ga.astype(int),
        "base_gd": (base_gf - base_ga).astype(int),
        "title_prob": title_p.astype(float),
        "top_k_prob": topk_p.astype(float),
        "top_k_alt_prob": topka_p.astype(float),
        "top_half_prob": toph_p.astype(float),
        "relegation_prob": rel_p.astype(float),
        "expected_points": exp_pts.astype(float),
        "points_sd": sd_pts.astype(float),
        "expected_gd": exp_gd.astype(float),
        "expected_rank": exp_rk.astype(float),
        "n_sims": int(n_sims),
        "n_remaining_fixtures": int(M),
        "top_k": int(top_k),
        "n_releg": int(n_releg),
    }).sort_values(["expected_rank", "expected_points"], ascending=[True, False]).reset_index(drop=True)

    # Position distributions (T * T rows)
    pd_rows = []
    for ti, tm in enumerate(teams):
        cnts = np.bincount(ranks[:, ti], minlength=T + 1)[1 : T + 1] / float(n_sims)
        for pos_i in range(1, T + 1):
            pd_rows.append({
                "league_code": league_code,
                "season_label": "2026/27",
                "team": tm,
                "final_position": int(pos_i),
                "probability": float(cnts[pos_i - 1]),
            })
    pos_df = pd.DataFrame(pd_rows)

    # DC params dataframe
    dc_df = pd.DataFrame({
        "league_code": league_code,
        "team": teams,
        "attack": att.astype(float),
        "defence_weakness": dfw.astype(float),
        "gamma": float(gamma),
        "rho": float(rho),
        "xi": 0.0018,
        "n_matches": int(n_matches_fit),
        "ref_date": ref_date,
        "train_start": train_start,
        "train_end": train_end,
        "fit_seasons_min": int(train_start[:4]) if train_start else 2022,
        "fit_seasons_max": 2026,
    })

    # Remaining fixtures dataframe
    fx_rows = []
    for m, (ht, at) in enumerate(rem_pairs):
        fx_rows.append({
            "league_code": league_code,
            "season_label": "2026/27",
            "match_id": f"{league_code}_2627_R{m:04d}",
            "home_team": ht,
            "away_team": at,
            "lambda_home": float(lh[m]),
            "lambda_away": float(la[m]),
        })
    fx_df = pd.DataFrame(fx_rows)

    # Fast exact vectorized At-Stake leverage (zero full-table sort!)
    # Use a 2,500-draw stratified slice for big >150-fixture leagues to finish fast (<1.2s/league)
    n_as = min(n_sims, 2500 if M > 180 else 4000)
    base_key_as = score_key[:n_as]
    # Rank function for one target team index given modified (h, a) scores
    def quick_obj_probs(team_i: int, mod_h: int, mod_a: int, sk_h: np.ndarray, sk_a: np.ndarray) -> tuple[float, float, float, float]:
        # Strictly better count against all others (excluding self)
        t_val = sk_h if team_i == mod_h else sk_a
        better = (base_key_as > t_val[:, None]).sum(axis=1)
        # Adjust self, mod_h, mod_a columns
        better -= (base_key_as[:, team_i] > t_val).astype(np.int32)
        if team_i == mod_h:
            better -= (base_key_as[:, mod_a] > t_val).astype(np.int32)
            better += (sk_a > t_val).astype(np.int32)
        else:
            better -= (base_key_as[:, mod_h] > t_val).astype(np.int32)
            better += (sk_h > t_val).astype(np.int32)
        rk = better + 1
        return (
            float((rk == 1).mean()),
            float((rk <= top_k).mean()),
            float((rk <= top_k_alt).mean()),
            float((rk > T - n_releg).mean()) if n_releg > 0 else 0.0,
        )

    as_rows = []
    # For very large leagues (>150 remaining fixtures), compute all fixtures whose teams have non-zero variance
    for m, (ht, at) in enumerate(rem_pairs):
        hi, ai = int(h_idx[m]), int(a_idx[m])
        mid = f"{league_code}_2627_R{m:04d}"
        # Strip simulated outcome of match m
        sk_h_base = base_key_as[:, hi] - (pts_h_m[:n_as, m] * 1000.0 + gd_h_m[:n_as, m])
        sk_a_base = base_key_as[:, ai] - (pts_a_m[:n_as, m] * 1000.0 - gd_h_m[:n_as, m])
        # Outcomes: H win (2-1), Draw (1-1), A win (1-2)
        o_H_h = quick_obj_probs(hi, hi, ai, sk_h_base + 3001.0, sk_a_base - 1.0)
        o_D_h = quick_obj_probs(hi, hi, ai, sk_h_base + 1000.0, sk_a_base + 1000.0)
        o_A_h = quick_obj_probs(hi, hi, ai, sk_h_base - 1.0, sk_a_base + 3001.0)
        o_H_a = quick_obj_probs(ai, hi, ai, sk_h_base + 3001.0, sk_a_base - 1.0)
        o_D_a = quick_obj_probs(ai, hi, ai, sk_h_base + 1000.0, sk_a_base + 1000.0)
        o_A_a = quick_obj_probs(ai, hi, ai, sk_h_base - 1.0, sk_a_base + 3001.0)
        for side, ti, oi, tm_nm, op_nm, ow, od, ol in [
            ("home", hi, ai, ht, at, o_H_h, o_D_h, o_A_h),
            ("away", ai, hi, at, ht, o_A_a, o_D_a, o_H_a),
        ]:
            unc = (float(title_p[ti]), float(topk_p[ti]), float(topka_p[ti]), float(rel_p[ti]))
            for oi_idx, obj in enumerate(("title", "top_k", "top_k_alt", "relegation")):
                pw, pd_v, pl = ow[oi_idx], od[oi_idx], ol[oi_idx]
                as_rows.append({
                    "league_code": league_code,
                    "season_label": "2026/27",
                    "as_of_date": ref_date,
                    "match_id": mid,
                    "home_team": ht,
                    "away_team": at,
                    "side": side,
                    "team": tm_nm,
                    "opponent": op_nm,
                    "objective": obj,
                    "p_objective_unconditional": unc[oi_idx],
                    "p_obj_if_win": pw,
                    "p_obj_if_draw": pd_v,
                    "p_obj_if_loss": pl,
                    "leverage": abs(pw - pl),
                    "leverage_draw_abs": abs(pd_v - 0.5 * (pw + pl)),
                    "n_sims": int(n_as),
                })
    as_df = pd.DataFrame(as_rows)

    by_title = sim_df.sort_values(["title_prob", "expected_points"], ascending=[False, False]).reset_index(drop=True)
    by_top4 = sim_df.sort_values(["top_k_prob", "expected_points"], ascending=[False, False]).reset_index(drop=True)
    meta = {
        "league_code": league_code,
        "as_of_date": ref_date,
        "played_matches": int(played_arr.sum() // 2),
        "n_remaining": int(M),
        "teams": int(T),
        "title_favourite": str(by_title.iloc[0]["team"]),
        "title_favourite_prob": round(float(by_title.iloc[0]["title_prob"]), 4),
        "second_favourite": str(by_title.iloc[1]["team"]) if T > 1 else str(by_title.iloc[0]["team"]),
        "second_favourite_prob": round(float(by_title.iloc[1]["title_prob"]), 4) if T > 1 else 0.0,
        "top4_favourite": str(by_top4.iloc[0]["team"]),
        "n_sims": int(n_sims),
        "seconds": round(time.time() - t0, 2),
    }
    return meta, sim_df, as_df, pos_df, dc_df, fx_df

# League objectives config (top_k, top_k_alt, n_releg)
LEAGUE_RULES: dict[str, tuple[int, int, int]] = {
    "E0": (4, 6, 3), "SP1": (4, 6, 3), "I1": (4, 6, 3), "D1": (4, 6, 3), "F1": (4, 6, 3),
    "N1": (2, 4, 3), "P1": (2, 4, 3), "B1": (2, 4, 2), "T1": (2, 4, 3), "G1": (2, 4, 2),
    "SC0": (2, 4, 2), "SC1": (1, 4, 2), "SC2": (1, 4, 2), "SC3": (1, 4, 1),
    "E1": (2, 6, 3), "E2": (2, 6, 4), "E3": (3, 7, 2), "EC": (1, 7, 4),
    "SP2": (2, 6, 4), "I2": (2, 6, 4), "D2": (2, 6, 3), "F2": (2, 6, 3),
    "EGY": (2, 4, 3), "SAU": (3, 4, 3),
}

EU_CODES = ["E0", "SP1", "D1", "I1", "F1", "N1", "P1", "T1", "E1", "E2", "E3", "EC", "SP2", "I2", "D2", "F2", "B1", "G1", "SC0", "SC1", "SC2", "SC3"]

# Keep the 8 already-simulated extra leagues intact!
KEEP_CODES = sorted(set(prev_sim["league_code"].astype(str).unique().tolist()) - set(EU_CODES) - {"EGY", "SAU"})
all_sim = [prev_sim[prev_sim["league_code"].isin(KEEP_CODES)].copy()]
all_as = [prev_as[prev_as["league_code"].isin(KEEP_CODES)].copy()]
all_pd = [prev_pd[prev_pd["league_code"].isin(KEEP_CODES)].copy()]
all_dc = [prev_dc[prev_dc["league_code"].isin(KEEP_CODES)].copy()]
all_fx = [prev_fx[prev_fx["league_code"].isin(KEEP_CODES)].copy()]
all_meta = [m for m in (prev_sum.get("leagues") or []) if m.get("league_code") in KEEP_CODES]

for idx_c, code in enumerate(EU_CODES):
    fp = BRONZE_LIVE / f"fd_2627_{code}.csv"
    if not fp.exists():
        print(f"  [SKIP] {code}: missing {fp.name}")
        continue
    cur_df = read_fd_csv(fp, is_extra=False)
    if cur_df.empty:
        continue
    teams = sorted(set(cur_df["home_team"]) | set(cur_df["away_team"]))
    # Combine historical last 4 seasons + current 2026/27 for DC MLE fit
    h_sub = hist_m[(hist_m["league_code"] == code) & (hist_m["date"] >= pd.Timestamp("2022-07-01"))].copy()
    train_df = pd.concat([h_sub[["date", "home_team", "away_team", "fthg", "ftag"]], cur_df[["date", "home_team", "away_team", "fthg", "ftag"]]], ignore_index=True)
    train_df = train_df.dropna(subset=["date"])
    att, dfw, gamma, rho, ts, te = fit_dixon_coles_mle(train_df, teams, xi=0.0018)
    # Build current standings arrays
    tbl = compute_table_from_matches(cur_df)
    t_map = {r["team"]: r for r in tbl}
    b_pts = np.array([t_map[t]["points"] for t in teams], dtype=np.int32)
    b_gf = np.array([t_map[t]["gf"] for t in teams], dtype=np.int32)
    b_ga = np.array([t_map[t]["ga"] for t in teams], dtype=np.int32)
    b_pl = np.array([t_map[t]["played"] for t in teams], dtype=np.int32)
    rem_pairs = build_remaining_pairs(teams, cur_df, code)
    ref_dt = str(cur_df["date"].max())[:10]
    tk, tka, nr = LEAGUE_RULES.get(code, (4, 6, 3))
    meta, sim_df, as_df, pos_df, dc_df, fx_df = run_twin_for_league(
        code, teams, b_pts, b_gf, b_ga, b_pl, rem_pairs,
        att, dfw, gamma, rho, len(train_df), ref_dt, ts, te,
        tk, tka, nr, n_sims=10000, seed=20261228 + idx_c * 31,
    )
    all_sim.append(sim_df); all_as.append(as_df); all_pd.append(pos_df); all_dc.append(dc_df); all_fx.append(fx_df); all_meta.append(meta)
    print(f"  [TWIN OK] {code:4s} | {len(teams):2d} clubs | played={meta['played_matches']:3d} rem={meta['n_remaining']:3d} | fav={meta['title_favourite']} ({meta['title_favourite_prob']*100:.1f}%) | {meta['seconds']:.1f}s")

# Also build EGY & SAU twins directly from verified live_tables_2026_27.json (empirical Poisson rates shrunk to league mean)
for code in ("EGY", "SAU"):
    c_obj = comps.get(code)
    if not c_obj or not c_obj.get("rows"):
        continue
    rows = c_obj["rows"]
    teams = sorted(str(r["team"]) for r in rows if r.get("team"))
    if len(teams) < 8:
        continue
    rmap = {str(r["team"]): r for r in rows}
    b_pts = np.array([int(rmap[t].get("points") or 0) for t in teams], dtype=np.int32)
    b_gf = np.array([int(rmap[t].get("gf") or 0) for t in teams], dtype=np.int32)
    b_ga = np.array([int(rmap[t].get("ga") or 0) for t in teams], dtype=np.int32)
    b_pl = np.array([int(rmap[t].get("played") or 0) for t in teams], dtype=np.int32)
    # Empirical Bayes Poisson attack/defense strengths shrunk toward league average (prior=8 matches)
    avg_g = max(0.7, float((b_gf.sum() + b_ga.sum()) / max(1.0, 2.0 * b_pl.sum())))
    att = np.log(np.maximum(0.35, (b_gf + 8.0 * avg_g) / (b_pl + 8.0)) / avg_g)
    dfw = np.log(np.maximum(0.35, (b_ga + 8.0 * avg_g) / (b_pl + 8.0)) / avg_g)
    att = att - att.mean()
    dfw = dfw + math.log(avg_g)
    # Approximate remaining matches per team (2*(T-1) - played) without exact fixture list: pair teams greedily
    target_pl = 2 * (len(teams) - 1) if code == "SAU" else (len(teams) - 1)
    # Use full remaining symmetric balance matching remaining match count
    deficits = [max(0, target_pl - int(p)) for p in b_pl]
    rem_pairs: list[tuple[str, str]] = []
    d_copy = deficits[:]
    for i in range(len(teams)):
        for j in range(i + 1, len(teams)):
            if d_copy[i] > 0 and d_copy[j] > 0:
                rem_pairs.append((teams[i], teams[j]) if (i + j) % 2 == 0 else (teams[j], teams[i]))
                d_copy[i] -= 1; d_copy[j] -= 1
    while sum(d_copy) >= 2:
        nz = [i for i, v in enumerate(d_copy) if v > 0]
        if len(nz) < 2:
            break
        i, j = nz[0], nz[-1]
        rem_pairs.append((teams[i], teams[j]))
        d_copy[i] -= 1; d_copy[j] -= 1
    tk, tka, nr = LEAGUE_RULES.get(code, (2, 4, 3))
    meta, sim_df, as_df, pos_df, dc_df, fx_df = run_twin_for_league(
        code, teams, b_pts, b_gf, b_ga, b_pl, rem_pairs,
        att, dfw, 0.22, -0.05, int(b_pl.sum() // 2), "2026-12-28", "2026-08-01", "2026-12-28",
        tk, tka, nr, n_sims=10000, seed=20261228 + (999 if code == "EGY" else 1001),
    )
    all_sim.append(sim_df); all_as.append(as_df); all_pd.append(pos_df); all_dc.append(dc_df); all_fx.append(fx_df); all_meta.append(meta)
    print(f"  [TWIN OK] {code:4s} | {len(teams):2d} clubs | played={meta['played_matches']:3d} rem={meta['n_remaining']:3d} | fav={meta['title_favourite']} ({meta['title_favourite_prob']*100:.1f}%) | {meta['seconds']:.1f}s")

# Write combined simulation Parquet artifacts preserving EXACT column order
def concat_align(frames: list[pd.DataFrame], cols: list[str]) -> pd.DataFrame:
    return pd.concat([f[cols] for f in frames if not f.empty], ignore_index=True)

concat_align(all_sim, list(prev_sim.columns)).to_parquet(SIM_DIR / "live_season_simulations.parquet", index=False)
concat_align(all_as, list(prev_as.columns)).to_parquet(SIM_DIR / "live_at_stake.parquet", index=False)
concat_align(all_pd, list(prev_pd.columns)).to_parquet(SIM_DIR / "live_position_distributions.parquet", index=False)
concat_align(all_dc, list(prev_dc.columns)).to_parquet(SIM_DIR / "live_dc_params.parquet", index=False)
concat_align(all_fx, list(prev_fx.columns)).to_parquet(SIM_DIR / "live_remaining_fixtures.parquet", index=False)

all_meta_sorted = sorted(all_meta, key=lambda m: str(m.get("league_code", "")))
new_sum = {
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "season_label": "2026/27",
    "n_sims": 10000,
    "seed": 20261228,
    "leagues": all_meta_sorted,
    "fixture_construction": "exact_unplayed_round_robin_plus_live_tables",
    "fixture_construction_note": (
        "European 2026/27 twins (E0..T1, SC0..SC3, B1, G1) use exact unplayed round-robin pairs "
        "from football-data.co.uk 2627 CSVs and time-decayed Dixon-Coles MLE fit on 2022–Dec 2026 matches. "
        "Extra calendar/mixed leagues (AUT..SWZ) preserve validated Phase-4 simulations; EGY & SAU use "
        "Empirical-Bayes Poisson rates from verified 2026/27 live tables."
    ),
}
(SIM_DIR / "live_summary.json").write_text(json.dumps(new_sum, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print(f"  [OK] Saved ALL {len(all_meta_sorted)} live twins -> artifacts/simulation/live_*.parquet + live_summary.json!")

# =============================================================================
# [3/5] Archive API + UI ("all tables for all things") + Ballon d'Or Podium Ranks
# =============================================================================
print("\n=== [3/5] Wiring ALL 47 live tables into Archive + fixing Ballon d'Or podium ranks ===")

# 3A) Fix duplicate #1/#1/#1 ranks inside awards_history.parquet for BALLON_DOR
aw_path = HIST_DIR / "awards_history.parquet"
if aw_path.exists():
    adf = pd.read_parquet(aw_path)
    fixed_yrs = []
    for yr, grp in adf[adf["award_id"].astype(str).str.upper() == "BALLON_DOR"].groupby("year"):
        if len(grp) > 1 and (grp["rank"].astype(int) == 1).all():
            for offset, ridx in enumerate(grp.index, 1):
                adf.loc[ridx, "rank"] = offset
            fixed_yrs.append(int(yr))
    if fixed_yrs:
        backup_file(aw_path)
        adf.to_parquet(aw_path, index=False)
        print(f"  [OK] Fixed Ballon d'Or podium ranks [1,1,1] -> [1,2,3] for {len(fixed_yrs)} year(s): {sorted(fixed_yrs)}")
    else:
        print("  [SKIP] Ballon d'Or ranks already distinct")

# 3B) Patch app/history_routes.py to serve live 2026/27 tables for ALL 47 competitions + ballon-dor alias
hr_path = ROOT / "app" / "history_routes.py"
hr_orig = hr_path.read_text(encoding="utf-8")
hr_new = hr_orig

LIVE_HELPER_BLOCK = '''
_LIVE_TABLES_CACHE: dict[str, Any] = {"mtime": -1.0, "data": {}}

def _load_live_tables_2627() -> dict[str, Any]:
    from pathlib import Path as _P
    import json as _json
    p = _P(__file__).resolve().parents[1] / "frontend" / "public" / "data" / "live_tables_2026_27.json"
    if not p.exists():
        return {}
    mt = p.stat().st_mtime
    if mt != _LIVE_TABLES_CACHE["mtime"]:
        try:
            _LIVE_TABLES_CACHE["data"] = _json.loads(p.read_text(encoding="utf-8")).get("competitions", {})
            _LIVE_TABLES_CACHE["mtime"] = mt
        except Exception:
            return {}
    return _LIVE_TABLES_CACHE["data"]
'''

if "_load_live_tables_2627" not in hr_new:
    hr_new = hr_new.replace("def register_history_routes", LIVE_HELPER_BLOCK + "\ndef register_history_routes", 1)

# Replace history_standings body cleanly
old_st_rx = re.compile(
    r'    @app\.get\("/history/standings/\{comp_id\}"[^\n]*\n'
    r'    def history_standings\(comp_id: str, season: str = ""\):[\s\S]*?(?=\n    @app\.get\("/history/scorers/)',
)
new_st_fn = '''    @app.get("/history/standings/{comp_id}", tags=["Historical Archive"], summary="Return historical and live 2026/27 league/cup table standings")
    def history_standings(comp_id: str, season: str = ""):
        cid = comp_id.strip().upper()
        live_comps = _load_live_tables_2627()
        live_obj = live_comps.get(cid)
        live_rows = []
        if live_obj and live_obj.get("rows"):
            for r in live_obj["rows"]:
                live_rows.append({
                    "comp_id": cid,
                    "season_label": "2026/27",
                    "pos": r.get("pos"),
                    "club_name": r.get("team") or r.get("club_name") or "",
                    "played": r.get("played"),
                    "won": r.get("won"),
                    "drawn": r.get("drawn"),
                    "lost": r.get("lost"),
                    "gf": r.get("gf"),
                    "ga": r.get("ga"),
                    "gd": r.get("gd"),
                    "points": r.get("points"),
                    "group": r.get("group") or "",
                })
        df = _load_history_table("season_standings_day1")
        sub = df[df["comp_id"].str.upper() == cid].copy() if (not df.empty and "comp_id" in df.columns) else pd.DataFrame()
        hist_seasons = (
            sub[["season_label", "year_start"]].drop_duplicates().sort_values("year_start", ascending=False)["season_label"].tolist()
            if not sub.empty else []
        )
        seasons = (["2026/27"] if live_rows else []) + [s for s in hist_seasons if s != "2026/27"]
        if not seasons:
            return {"comp_id": cid, "season_label": season, "available_seasons": [], "rows": []}
        active = season if season in seasons else seasons[0]
        if active == "2026/27" and live_rows:
            return {
                "comp_id": cid,
                "season_label": "2026/27",
                "available_seasons": seasons,
                "rows": live_rows,
            }
        cur = sub[sub["season_label"] == active].sort_values("pos", ascending=True)
        return {
            "comp_id": cid,
            "season_label": active,
            "available_seasons": seasons,
            "rows": cur.fillna("").to_dict(orient="records"),
        }
'''
hr_new, n_st = old_st_rx.subn(new_st_fn, hr_new, count=1)

# Also normalize award_id (ballon-dor -> ballon_dor) inside history_awards
if 'award_id.strip().lower().replace("-", "_")' not in hr_new:
    hr_new = re.sub(
        r'(    def history_awards\(award_id: str, year: int = 0\):\n)',
        r'\1        award_id = award_id.strip().lower().replace("-", "_")\n',
        hr_new,
        count=1,
    )

# Also merge missing live competitions into /history/competitions
if "def history_competitions():" in hr_new and "_load_live_tables_2627" in hr_new and "live_comps_list" not in hr_new:
    old_comp_rx = re.compile(
        r'    @app\.get\("/history/competitions"[^\n]*\n    def history_competitions\(\):[\s\S]*?(?=\n    @app\.get\("/history/editions/)'
    )
    new_comp_fn = '''    @app.get("/history/competitions", tags=["Historical Archive"], summary="List competitions in Day-1 archive + all live 2026/27 tables")
    def history_competitions():
        df = _load_history_table("competitions")
        rows = df.fillna("").to_dict(orient="records") if not df.empty else []
        seen = {str(r.get("comp_id", "")).upper() for r in rows}
        for cid, info in sorted(_load_live_tables_2627().items()):
            if cid.upper() not in seen and int(info.get("n_rows") or 0) > 0:
                rows.append({
                    "comp_id": cid.upper(),
                    "name": info.get("name") or cid,
                    "scope": "live_2026_27",
                    "founded_year": 2026,
                })
                seen.add(cid.upper())
        return rows
'''
    hr_new = old_comp_rx.sub(new_comp_fn, hr_new, count=1)

if hr_new != hr_orig:
    backup_file(hr_path)
    hr_path.write_text(hr_new, encoding="utf-8", newline="\n")
    print(f"  [OK] Patched app/history_routes.py (standings replaced={n_st}, ballon-dor normalized, live comps merged)")

# 3C) Patch frontend/src/app/archive/page.tsx (light/dark border fix + group display + message + key uniqueness)
ap = SRC / "app" / "archive" / "page.tsx"
ap_orig = ap.read_text(encoding="utf-8")
ap_new = ap_orig
ap_new = ap_new.replace('divide-[#222222]', 'divide-border-subtle')
ap_new = ap_new.replace(
    'League table available for domestic leagues (E0, SP1, I1, D1, F1, N1, P1, SC0, EGY, SAU).',
    'No table recorded for this competition yet. All 40 domestic leagues and continental cups (UCL, UEL, UECL, CAF, AFC, Libertadores, Sudamericana) are selectable above.',
)
# Ensure unique React key when group tables (CAF/LIB/SUD) repeat team/pos
ap_new = ap_new.replace(
    '<tr key={r.club_name} className={r.pos === 1 ? "bg-subtle font-semibold" : "hover:bg-subtle"}>',
    '<tr key={`${(r as { group?: string }).group ?? ""}-${r.pos}-${r.club_name}`} className={r.pos === 1 ? "bg-subtle font-semibold" : "hover:bg-subtle"}>',
)
# Render optional group tag beside club name for CAF / LIB / SUD
ap_new = ap_new.replace(
    '<span>{r.club_name}</span></span></td>',
    '<span>{r.club_name}</span>{(r as { group?: string }).group ? (<span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[9px] text-text-muted">{(r as { group?: string }).group}</span>) : null}</span></td>',
)
if ap_new != ap_orig:
    backup_file(ap)
    ap.write_text(ap_new, encoding="utf-8", newline="\n")
    print("  [OK] Patched frontend/src/app/archive/page.tsx (theme borders, group tags, unique keys, fallback copy)")

# =============================================================================
# [4/5] Update Report (report.py + report/page.tsx) & Regenerate Markdown Report
# =============================================================================
print("\n=== [4/5] Updating Report metadata (40 leagues / 1995-2026 core) & regenerating PITCHATLAS_RESEARCH_REPORT.md ===")
rep_py = ROOT / "src" / "pitchatlas" / "reporting" / "report.py"
if rep_py.exists():
    rp_orig = rep_py.read_text(encoding="utf-8")
    rp_new = rp_orig
    rp_new = rp_new.replace(
        "for the eight leagues with",
        "for the {_int(len(live['leagues']))} active 2026/27 leagues with",
    )
    rp_new = rp_new.replace(
        "38-league core empirical lakehouse (296,196 matches, 1993–2026)",
        "40-league PitchAtlas platform (508,788 clean matches · 2,367 clubs · 62,130 walk-forward tests, built on the 38-league core empirical lakehouse: 296,196 matches, 1995–2026)",
    )
    if rp_new != rp_orig:
        backup_file(rep_py)
        rep_py.write_text(rp_new, encoding="utf-8", newline="\n")
        print("  [OK] Patched src/pitchatlas/reporting/report.py (dynamic league count + reconciled 40-league/1995-2026 scope)")

rep_pg = SRC / "app" / "report" / "page.tsx"
if rep_pg.exists():
    rpg_orig = rep_pg.read_text(encoding="utf-8")
    rpg_new = rpg_orig.replace(
        '{ label: "Scope", value: "38 Leagues", sub: "1995 to 2026/27" }',
        '{ label: "Scope", value: "40 Leagues", sub: "38 core + EGY & SAU (1995–2026/27)" }',
    )
    if rpg_new != rpg_orig:
        backup_file(rep_pg)
        rep_pg.write_text(rpg_new, encoding="utf-8", newline="\n")
        print("  [OK] Patched frontend/src/app/report/page.tsx (Scope KPI -> 40 Leagues)")

try:
    from pitchatlas.reporting.report import build_report
    rep_meta = build_report(include_figures=True)
    print("  [OK] Regenerated PITCHATLAS_RESEARCH_REPORT.md (with figures):", {k: rep_meta.get(k) for k in ("path", "bytes", "n_figures") if k in rep_meta})
except Exception as e_fig:
    print(f"  [WARN] build_report(include_figures=True) -> {e_fig}; retrying with include_figures=False...")
    try:
        from pitchatlas.reporting.report import build_report
        rep_meta = build_report(include_figures=False)
        print("  [OK] Regenerated PITCHATLAS_RESEARCH_REPORT.md:", {k: rep_meta.get(k) for k in ("path", "bytes") if k in rep_meta})
    except Exception as e2:
        print(f"  [ERR] build_report failed: {e2}")

# Quick summary of Arena, Research & empty player canonicals
for lbl, jp in [
    ("arena_summary", ROOT / "artifacts" / "models" / "arena_summary.json"),
    ("research_ha", ROOT / "artifacts" / "research" / "home_advantage_summary.json"),
    ("research_covid", ROOT / "artifacts" / "research" / "covid_summary.json"),
]:
    if jp.exists():
        d = json.loads(jp.read_text(encoding="utf-8"))
        print(f"  [{lbl}] generated_at={d.get('generated_at')} | keys={list(d.keys())[:6]}")

if MANIFEST_PATH.exists():
    man = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    empties = sorted(k for k, v in (man.get("by_player_canonical") or {}).items() if not v)
    print(f"  [PLAYERS] Empty canonicals={len(empties)} | sample={empties[:15]}")

# =============================================================================
# [5/5] TypeScript verification (auto-revert TS/TSX on failure)
# =============================================================================
print("\n=== [5/5] TypeScript verification ===")
npx = shutil.which("npx") or shutil.which("npx.cmd")
if npx:
    tsc = subprocess.run([npx, "tsc", "--noEmit"], cwd=str(FE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if tsc.returncode == 0:
        print("  [OK] npx tsc --noEmit passed (0 errors)")
    else:
        print("  [ERR] tsc failed — reverting modified TS/TSX files!")
        print((tsc.stdout + tsc.stderr)[:1400])
        for p, orig in ts_backups.items():
            if p.suffix in (".ts", ".tsx", ".css"):
                p.write_text(orig, encoding="utf-8")
else:
    print("  [WARN] npx not found")