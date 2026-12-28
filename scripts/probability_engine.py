import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

def compute_dynamic_elo(matches_df: pd.DataFrame, k_base: float = 22.0, home_adv: float = 65.0) -> dict[str, float]:
    """Compute chronological Elo ratings from historical + live matches."""
    ratings: dict[str, float] = {}
    df = matches_df.dropna(subset=["home_team", "away_team", "home_goals", "away_goals"]).sort_values("date")
    for row in df.itertuples(index=False):
        h, a = row.home_team, row.away_team
        rh = ratings.get(h, 1500.0)
        ra = ratings.get(a, 1500.0)
        neutral = bool(getattr(row, "is_neutral", False))
        eh = 1.0 / (1.0 + 10.0 ** (-((rh + (0.0 if neutral else home_adv) - ra) / 400.0)))
        hg, ag = int(row.home_goals), int(row.away_goals)
        sh = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        mov = np.log(gd + 1.0) * (2.2 / (abs(rh - ra) * 0.001 + 2.2)) if gd > 0 else 1.0
        k = float(getattr(row, "comp_k", k_base))
        delta = k * mov * (sh - eh)
        ratings[h] = rh + delta
        ratings[a] = ra - delta
    return ratings

def dixon_coles_tau(x: np.ndarray, y: np.ndarray, lam: np.ndarray, mu: np.ndarray, rho: float) -> np.ndarray:
    tau = np.ones_like(lam, dtype=float)
    m00 = (x == 0) & (y == 0)
    m10 = (x == 1) & (y == 0)
    m01 = (x == 0) & (y == 1)
    m11 = (x == 1) & (y == 1)
    tau[m00] = np.maximum(1e-6, 1.0 - lam[m00] * mu[m00] * rho)
    tau[m10] = np.maximum(1e-6, 1.0 + mu[m10] * rho)
    tau[m01] = np.maximum(1e-6, 1.0 + lam[m01] * rho)
    tau[m11] = np.maximum(1e-6, 1.0 - rho)
    return tau

def fit_dixon_coles(matches_df: pd.DataFrame, half_life_days: float = 180.0) -> dict:
    """Fit time-decayed Dixon-Coles attack/defense/home/rho parameters."""
    df = matches_df.dropna(subset=["home_team", "away_team", "home_goals", "away_goals"]).copy()
    df["date"] = pd.to_datetime(df["date"])
    t_now = df["date"].max()
    xi = np.log(2.0) / half_life_days
    weights = np.exp(-xi * (t_now - df["date"]).dt.days.clip(lower=0).to_numpy())

    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    t_idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)

    h_i = df["home_team"].map(t_idx).to_numpy()
    a_i = df["away_team"].map(t_idx).to_numpy()
    hg = df["home_goals"].astype(int).to_numpy()
    ag = df["away_goals"].astype(int).to_numpy()

    def neg_log_lik(params):
        att = params[:n]
        dfn = params[n:2 * n]
        home_g = params[2 * n]
        rho = params[2 * n + 1]
        lam = np.exp(att[h_i] + dfn[a_i] + home_g)
        mu = np.exp(att[a_i] + dfn[h_i])
        tau = dixon_coles_tau(hg, ag, lam, mu, rho)
        ll = weights * (
            np.log(tau)
            + hg * np.log(np.maximum(lam, 1e-8)) - lam
            + ag * np.log(np.maximum(mu, 1e-8)) - mu
        )
        # Small L2 regularization prevents extreme parameters for newly promoted teams
        reg = 0.01 * (np.sum(att ** 2) + np.sum(dfn ** 2))
        return -np.sum(ll) + reg

    x0 = np.zeros(2 * n + 2)
    x0[2 * n] = 0.25      # initial home advantage
    x0[2 * n + 1] = -0.08 # initial rho
    cons = [{"type": "eq", "fun": lambda p: np.mean(p[:n])}]
    bounds = [(-2.5, 2.5)] * (2 * n) + [(0.0, 0.8), (-0.25, 0.25)]
    res = minimize(neg_log_lik, x0, method="SLSQP", bounds=bounds, constraints=cons, options={"maxiter": 150})
    p = res.x
    return {
        "teams": teams,
        "attack": dict(zip(teams, p[:n])),
        "defense": dict(zip(teams, p[n:2 * n])),
        "home_adv": float(p[2 * n]),
        "rho": float(p[2 * n + 1]),
    }

def match_probabilities(model: dict, home: str, away: str, neutral: bool = False, max_goals: int = 8) -> dict:
    att, dfn = model["attack"], model["defense"]
    ha = 0.0 if neutral else model["home_adv"]
    lam = float(np.exp(att.get(home, 0.0) + dfn.get(away, 0.0) + ha))
    mu = float(np.exp(att.get(away, 0.0) + dfn.get(home, 0.0)))
    xs = np.arange(max_goals)
    px = poisson.pmf(xs, lam)
    py = poisson.pmf(xs, mu)
    grid = np.outer(px, py)
    # Apply Dixon-Coles low-score adjustment
    rho = model["rho"]
    grid[0, 0] *= max(1e-6, 1.0 - lam * mu * rho)
    grid[1, 0] *= max(1e-6, 1.0 + mu * rho)
    grid[0, 1] *= max(1e-6, 1.0 + lam * rho)
    grid[1, 1] *= max(1e-6, 1.0 - rho)
    grid /= grid.sum()

    p_home = float(np.tril(grid, -1).sum())
    p_draw = float(np.trace(grid))
    p_away = float(np.triu(grid, 1).sum())
    return {"home_win": p_home, "draw": p_draw, "away_win": p_away, "exp_home_goals": lam, "exp_away_goals": mu}

def simulate_season_monte_carlo(
    current_table: pd.DataFrame,
    remaining_fixtures: pd.DataFrame,
    model: dict,
    n_sims: int = 10000,
    ucl_spots: int = 4,
    relegation_spots: int = 3,
    seed: int = 42,
) -> pd.DataFrame:
    """Vectorized 10,000-run Monte Carlo simulator (<0.2s per league)."""
    rng = np.random.default_rng(seed)
    teams = list(current_table["team"])
    n_teams = len(teams)
    t_idx = {t: i for i, t in enumerate(teams)}

    pts = np.broadcast_to(current_table["points"].to_numpy(dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gd = np.broadcast_to(current_table["gd"].to_numpy(dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gf = np.broadcast_to(current_table["gf"].to_numpy(dtype=np.int32)[:, None], (n_teams, n_sims)).copy()

    att, dfn, ha = model["attack"], model["defense"], model["home_adv"]
    for fx in remaining_fixtures.itertuples(index=False):
        if fx.home_team not in t_idx or fx.away_team not in t_idx:
            continue
        hi, ai = t_idx[fx.home_team], t_idx[fx.away_team]
        lam = float(np.exp(att.get(fx.home_team, 0.0) + dfn.get(fx.away_team, 0.0) + ha))
        mu = float(np.exp(att.get(fx.away_team, 0.0) + dfn.get(fx.home_team, 0.0)))
        hg = rng.poisson(lam, size=n_sims)
        ag = rng.poisson(mu, size=n_sims)

        pts[hi] += (hg > ag) * 3 + (hg == ag)
        pts[ai] += (ag > hg) * 3 + (hg == ag)
        gd[hi] += (hg - ag)
        gd[ai] += (ag - hg)
        gf[hi] += hg
        gf[ai] += ag

    # Composite sort key: points -> GD -> GF -> tiny random tiebreak
    score = pts * 1_000_000.0 + gd * 1_000.0 + gf + rng.uniform(0, 0.01, size=(n_teams, n_sims))
    order = np.argsort(-score, axis=0)
    ranks = np.empty_like(order)
    ranks[order, np.arange(n_sims)[None, :]] = np.arange(1, n_teams + 1)[:, None]

    out = pd.DataFrame({
        "team": teams,
        "current_pts": current_table["points"].to_numpy(),
        "expected_pts": np.round(pts.mean(axis=1), 1),
        "expected_gd": np.round(gd.mean(axis=1), 1),
        "title_prob": np.round((ranks == 1).mean(axis=1) * 100, 2),
        "ucl_prob": np.round((ranks <= ucl_spots).mean(axis=1) * 100, 2),
        "relegation_prob": np.round((ranks > n_teams - relegation_spots).mean(axis=1) * 100, 2),
    })
    return out.sort_values(["expected_pts", "expected_gd"], ascending=False).reset_index(drop=True)
