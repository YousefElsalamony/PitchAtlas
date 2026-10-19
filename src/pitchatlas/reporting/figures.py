"""Ten publication-quality, 300-DPI figures generated strictly from PitchAtlas artifacts."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

from pitchatlas.config import PipelineConfig, get_config
from pitchatlas.logging import get_logger
from pitchatlas.utils import load_json, save_json, sha256_file, utc_now

log = get_logger("pitchatlas.reporting.figures")

DPI = 300

PALETTE = {
    "euro": "#1f4e79",
    "extra": "#c55a11",
    "Europe": "#1f4e79",
    "South America": "#2e7d32",
    "North America": "#6a3d9a",
    "Asia": "#c55a11",
    "accent": "#b2182b",
    "teal": "#1b7837",
    "gold": "#d99a00",
    "grey": "#6b6b6b",
    "light": "#d9d9d9",
}

MODEL_COLORS = {
    "ratings_logit": "#1f4e79",
    "meta_stack": "#b2182b",
    "neural": "#1b7837",
    "gbdt": "#d99a00",
    "dixon_coles": "#6a3d9a",
    "climatology": "#6b6b6b",
}
MODEL_ORDER = ["ratings_logit", "meta_stack", "neural", "gbdt", "dixon_coles", "climatology"]
OBJECTIVE_COLORS = {"title": "#1f4e79", "top_k": "#1b7837", "top_k_alt": "#66a61e", "relegation": "#b2182b"}


def _style() -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10.5,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.labelsize": 10.5,
        "axes.edgecolor": "#333333",
        "axes.linewidth": 0.9,
        "axes.grid": True,
        "grid.color": "#dddddd",
        "grid.linewidth": 0.6,
        "grid.alpha": 0.7,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
        "xtick.labelsize": 9.5,
        "ytick.labelsize": 9.5,
    })


def _save(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI, bbox_inches="tight", pad_inches=0.18,
                pil_kwargs={"dpi": (DPI, DPI)}, facecolor="white")
    plt.close(fig)


def _note(ax: plt.Axes, text: str) -> None:
    ax.text(0.0, -0.16, text, transform=ax.transAxes, fontsize=8, color="#555555", va="top")


def _load(cfg: PipelineConfig, *parts: str) -> pd.DataFrame:
    return pd.read_parquet(cfg.artifact(*parts), engine="pyarrow")


# ---------------------------------------------------------------------------
# Figure 1: data reconciliation
# ---------------------------------------------------------------------------
def fig01_data_reconciliation(cfg: PipelineConfig, out: Path) -> plt.Figure:
    rec = _load(cfg, "silver", "reconciliation.parquet")
    silver = _load(cfg, "silver", "matches.parquet")[["league_code", "season_start_year", "is_partial_season", "is_playoff_match"]]
    dq = load_json(cfg.artifact("silver", "data_quality_report.json"))
    audit = load_json(cfg.artifact("bronze", "ingest_audit.json"))

    fig, axes = plt.subplots(1, 2, figsize=(15.5, 8.2), gridspec_kw={"width_ratios": [1.25, 1.0]})
    ax = axes[0]
    r = rec.sort_values("clean_rows", ascending=False).reset_index(drop=True)
    colors = [PALETTE["euro"] if s == "euro" else PALETTE["extra"] for s in r["source"]]
    ax.barh(np.arange(len(r)), r["clean_rows"], color=colors, height=0.78)
    ax.set_yticks(np.arange(len(r)))
    ax.set_yticklabels(r["league_code"], fontsize=7.2)
    ax.invert_yaxis()
    ax.set_xlabel("Clean matches in Silver")
    ax.set_title("A. Clean matches by league and source (38 leagues)")
    for i, v in enumerate(r["clean_rows"]):
        ax.text(v + 120, i, f"{int(v):,}", va="center", fontsize=6.5, color="#333333")
    ax.set_xlim(0, r["clean_rows"].max() * 1.12)
    handles = [Line2D([0], [0], marker="s", color="none", markerfacecolor=PALETTE["euro"], markersize=8, label="Europe root workbooks (22)"),
               Line2D([0], [0], marker="s", color="none", markerfacecolor=PALETTE["extra"], markersize=8, label="Global extra workbooks (16)")]
    ax.legend(handles=handles, loc="lower right", fontsize=8.5)

    ax = axes[1]
    src = dict(zip(rec["league_code"], rec["source"]))
    s = silver.copy()
    s["source"] = s["league_code"].map(src)
    piv = s.pivot_table(index="season_start_year", columns="source", values="league_code", aggfunc="size", fill_value=0)
    piv = piv.reindex(range(int(s["season_start_year"].min()), int(s["season_start_year"].max()) + 1), fill_value=0)
    years = piv.index.to_numpy()
    ax.bar(years, piv.get("euro", 0), color=PALETTE["euro"], label="Europe (1995/96-2025/26)", width=0.82)
    ax.bar(years, piv.get("extra", 0), bottom=piv.get("euro", 0), color=PALETTE["extra"], label="Global extra (2012-2026/27)", width=0.82)
    ax.set_xlabel("Season start year")
    ax.set_ylabel("Matches")
    ax.set_title("B. Match volume by season and source")
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=12))
    ax.legend(loc="upper left", fontsize=8.5)
    rows = dq["rows"]
    ann = (f"Bronze: {audit['n_files']} workbooks, {audit['n_sheets']} sheets\n"
           f"Raw match rows: {rows['raw_match_rows']:,}\n"
           f"Quarantined: {rows['quarantined']} (missing final score)\n"
           f"Silver clean: {rows['silver_clean_rows']:,}\n"
           f"Partial 2026/27 rows: {dq['flags']['partial_season_rows']:,} (8 leagues)\n"
           f"Playoff rows flagged: {dq['flags']['playoff_match_rows']:,}\n"
           f"Canonical clubs: {dq['entity_resolution']['unique_team_ids']:,}")
    ax.text(0.02, 0.98, ann, transform=ax.transAxes, va="top", ha="left", fontsize=8.3,
            bbox=dict(boxstyle="round,pad=0.45", facecolor="#f7f7f7", edgecolor="#cccccc"))
    _note(ax, "Sources: artifacts/bronze/ingest_audit.json, artifacts/silver/reconciliation.parquet, artifacts/silver/data_quality_report.json")
    fig.suptitle("PitchAtlas data reconciliation: 38 leagues, 296,196 clean matches (1995-2026)", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 2: global club ratings
# ---------------------------------------------------------------------------
def fig02_global_ratings(cfg: PipelineConfig, out: Path) -> plt.Figure:
    latest = _load(cfg, "gold", "team_ratings_latest.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.5, 8.2), gridspec_kw={"width_ratios": [1.05, 1.15]})
    ax = axes[0]
    top = latest.sort_values("elo", ascending=False).head(20)
    cols = [PALETTE.get(c, "#777777") for c in top["continent"]]
    ax.barh(np.arange(len(top)), top["elo"], color=cols, height=0.78)
    ax.set_yticks(np.arange(len(top)))
    ax.set_yticklabels([f"{r.world_rank}. {r.team_name} ({r.country})" for r in top.itertuples()], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(1400, top["elo"].max() + 70)
    ax.set_xlabel("Final global Elo rating")
    ax.set_title("A. Top 20 clubs by global Elo")
    for i, v in enumerate(top["elo"]):
        ax.text(v + 8, i, f"{v:.0f}", va="center", fontsize=7.5)
    conts = sorted({(c if isinstance(c, str) and c else "Unassigned") for c in latest["continent"]})
    cont_handles = [Line2D([0], [0], marker="s", color="none", markerfacecolor=PALETTE.get(c, "#777777"), markersize=8, label=c)
                    for c in conts]
    ax.legend(handles=cont_handles, loc="lower right", fontsize=8)

    ax = axes[1]
    for cont, g in latest.groupby("continent"):
        ax.scatter(g["elo"], g["glicko"], s=14, alpha=0.45, color=PALETTE.get(cont, "#777777"), label=cont, edgecolors="none")
    for r in latest.sort_values("elo", ascending=False).head(8).itertuples():
        ax.annotate(r.team_name, (r.elo, r.glicko), xytext=(4, 3), textcoords="offset points", fontsize=7.2, color="#222222")
    ax.set_xlabel("Global Elo")
    ax.set_ylabel("Glicko-2 rating")
    ax.set_title("B. Elo vs Glicko-2 across all 1,290 canonical clubs")
    ax.legend(loc="upper left", fontsize=8, markerscale=1.6)
    _note(ax, "Source: artifacts/gold/team_ratings_latest.parquet (final club state after 296,196 matches)")
    fig.suptitle("Global club strength: Elo peaking above 2,000 and cross-system agreement", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 3: home advantage
# ---------------------------------------------------------------------------
def fig03_home_advantage(cfg: PipelineConfig, out: Path) -> plt.Figure:
    season = _load(cfg, "research", "home_advantage_season.parquet")
    hfa_latest = _load(cfg, "gold", "league_hfa_latest.parquet")
    summ = load_json(cfg.artifact("research", "home_advantage_summary.json"))
    trend = summ["season_home_goal_advantage_trend"]

    fig, axes = plt.subplots(1, 2, figsize=(15.5, 7.8), gridspec_kw={"width_ratios": [1.15, 1.0]})
    ax = axes[0]
    x = season["season_start_year"].to_numpy(dtype=float)
    y = season["home_goal_advantage"].to_numpy(dtype=float)
    ax.plot(x, y, color=PALETTE["euro"], lw=1.8, marker="o", ms=4, label="Season home-goal advantage")
    b, a = np.polyfit(x, y, 1)
    xs = np.linspace(x.min(), x.max(), 100)
    ax.plot(xs, a + b * xs, color=PALETTE["accent"], lw=2.0, ls="--", label="Linear trend")
    ax.axhline(0, color="#888888", lw=0.8)
    ax.annotate(f"Slope = {trend['coef']:+.4f} goals/season\n95% CI [{trend['ci_low']:+.4f}, {trend['ci_high']:+.4f}]\np = {trend['p_value']:.2e}",
                xy=(0.03, 0.06), xycoords="axes fraction", fontsize=8.6,
                bbox=dict(boxstyle="round,pad=0.4", facecolor="#f7f7f7", edgecolor="#cccccc"))
    ax.set_xlabel("Season start year")
    ax.set_ylabel("Home goals minus away goals per match")
    ax.set_title("A. Home-goal advantage by season cohort (32 cohorts)")
    ax.legend(loc="upper right", fontsize=8.5)
    ax.set_xticks(range(1995, 2027, 3))

    ax = axes[1]
    hl = hfa_latest.sort_values("hfa_goals_latest", ascending=True).reset_index(drop=True)
    cols = [PALETTE.get(c, "#777777") for c in hl["continent"]]
    ax.barh(np.arange(len(hl)), hl["hfa_goals_latest"], color=cols, height=0.78)
    ax.set_yticks(np.arange(len(hl)))
    ax.set_yticklabels([f"{r.league_code}" for r in hl.itertuples()], fontsize=6.8)
    ax.set_xlabel("Latest-season home-goal advantage")
    ax.set_title("B. Latest home-goal advantage by league (38)")
    ax.axvline(float(hfa_latest["hfa_goals_latest"].mean()), color="#333333", ls=":", lw=1.1)
    _note(ax, "Sources: artifacts/research/home_advantage_season.parquet, artifacts/gold/league_hfa_latest.parquet")
    fig.suptitle("Home advantage has declined over three decades but remains league-specific", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 4: Dixon-Coles
# ---------------------------------------------------------------------------
def fig04_dixon_coles(cfg: PipelineConfig, out: Path) -> plt.Figure:
    dcp = _load(cfg, "gold", "dc_league_params.parquet")
    hfa_latest = _load(cfg, "gold", "league_hfa_latest.parquet")[["league_code", "continent"]]
    ratings = load_json(cfg.artifact("gold", "ratings_summary.json"))

    fig, axes = plt.subplots(1, 2, figsize=(15.5, 8.0), gridspec_kw={"width_ratios": [1.15, 1.0]})
    ax = axes[0]
    leagues = ["E0", "SP1", "D1", "I1", "F1"]
    colors = {"E0": "#1f4e79", "SP1": "#b2182b", "D1": "#d99a00", "I1": "#1b7837", "F1": "#6a3d9a"}
    for lc in leagues:
        g = dcp[dcp["league_code"] == lc]
        ax.scatter(g["attack"], g["defence_weakness"], s=22, alpha=0.6, color=colors[lc], label=f"{lc} ({len(g)})", edgecolors="none")
        for r in g.sort_values("attack", ascending=False).head(2).itertuples():
            ax.annotate(r.team, (r.attack, r.defence_weakness), xytext=(3, 3), textcoords="offset points", fontsize=7)
    ax.set_xlabel("Dixon-Coles attack strength (log scale)")
    ax.set_ylabel("Defence weakness (higher = more goals conceded)")
    ax.set_title("A. Club attack vs defence weakness in Europe's top five leagues")
    ax.legend(loc="best", fontsize=8, markerscale=1.3)

    ax = axes[1]
    gamma = dcp.groupby("league_code", as_index=False)["gamma"].first().merge(hfa_latest, on="league_code", how="left")
    gamma = gamma.sort_values("gamma", ascending=True).reset_index(drop=True)
    cols = [PALETTE.get(c, "#777777") for c in gamma["continent"]]
    ax.barh(np.arange(len(gamma)), gamma["gamma"], color=cols, height=0.78)
    ax.set_yticks(np.arange(len(gamma)))
    ax.set_yticklabels(gamma["league_code"], fontsize=6.8)
    ax.set_xlabel("Dixon-Coles home-advantage gamma (log goals)")
    ax.set_title("B. League home-advantage parameter (38 fits)")
    chk = ratings["dc_checks"]
    txt = (f"38 league fits | rho in [{chk['rho_range'][0]:.3f}, {chk['rho_range'][1]:.3f}]\n"
           f"max |matrix sum - 1| = {chk['max_abs_matrix_sum_error']:.2e}")
    ax.text(0.98, 0.03, txt, transform=ax.transAxes, ha="right", va="bottom", fontsize=8,
            bbox=dict(boxstyle="round,pad=0.4", facecolor="#f7f7f7", edgecolor="#cccccc"))
    _note(ax, "Sources: artifacts/gold/dc_league_params.parquet, artifacts/gold/ratings_summary.json")
    fig.suptitle("Time-decayed Dixon-Coles fits: club strength structure and league home advantage", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 5: arena leaderboard
# ---------------------------------------------------------------------------
def fig05_arena_leaderboard(cfg: PipelineConfig, out: Path) -> plt.Figure:
    lb = _load(cfg, "models", "arena_leaderboard.parquet").sort_values("rank")
    sm = _load(cfg, "models", "arena_season_metrics.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.5, 7.2), gridspec_kw={"width_ratios": [1.1, 1.1]})
    ax = axes[0]
    models = lb["model"].tolist()
    x = np.arange(len(models))
    w = 0.37
    ax.bar(x - w / 2, lb["raw_rps"], width=w, color="#9ecae1", label="Raw RPS", edgecolor="#555555", lw=0.5)
    ax.bar(x + w / 2, lb["rps"], width=w, color="#1f4e79", label="Post-hoc calibrated RPS", edgecolor="#555555", lw=0.5)
    for i, (rv, cv) in enumerate(zip(lb["raw_rps"], lb["rps"])):
        ax.text(i - w / 2, rv + 0.0006, f"{rv:.4f}", ha="center", fontsize=7.2, rotation=90, va="bottom")
        ax.text(i + w / 2, cv + 0.0006, f"{cv:.4f}", ha="center", fontsize=7.2, rotation=90, va="bottom")
    ax.set_xticks(x)
    ax.set_xticklabels(models, rotation=18, ha="right")
    lo = float(lb[["raw_rps", "rps"]].min().min()) - 0.003
    hi = float(lb[["raw_rps", "rps"]].max().max()) + 0.004
    ax.set_ylim(lo, hi)
    ax.set_ylabel("Ranked Probability Score (lower is better)")
    ax.set_title("A. Out-of-sample RPS: raw vs calibrated (62,130 matches)")
    ax.legend(loc="upper left", fontsize=8.5)
    ax.annotate(f"Winner: {lb.iloc[0]['model']} ({lb.iloc[0]['rps']:.5f})", xy=(0.98, 0.96), xycoords="axes fraction",
                ha="right", va="top", fontsize=8.5, bbox=dict(boxstyle="round,pad=0.35", facecolor="#f7f7f7", edgecolor="#cccccc"))

    ax = axes[1]
    def skey(s: str) -> float:
        parts = str(s).split("/")
        return float(parts[0]) + (0.5 if len(parts) > 1 else 0.0)

    seasons = sorted(sm["season_label"].unique(), key=skey)
    xs = np.arange(len(seasons))
    for model in MODEL_ORDER:
        g = sm[sm["model"] == model].set_index("season_label").reindex(seasons)
        if g["rps"].notna().any():
            ax.plot(xs, g["rps"], marker="o", ms=4.5, lw=1.8, color=MODEL_COLORS[model], label=model)
    ax.set_xticks(xs)
    ax.set_xticklabels(seasons, rotation=35, ha="right", fontsize=8.5)
    ax.set_ylabel("RPS by OOS season cohort")
    ax.set_title("B. Season-by-season out-of-sample RPS")
    ax.legend(loc="upper right", fontsize=8, ncol=2)
    _note(ax, "Sources: artifacts/models/arena_leaderboard.parquet, artifacts/models/arena_season_metrics.parquet")
    fig.suptitle("Model arena: calibrated ratings-logit leads, meta-stack has lowest log-loss and ECE", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 6: calibration
# ---------------------------------------------------------------------------
def fig06_calibration_reliability(cfg: PipelineConfig, out: Path) -> plt.Figure:
    rel = _load(cfg, "models", "arena_reliability.parquet")
    cv = _load(cfg, "models", "calibration_variants.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.0, 6.8), gridspec_kw={"width_ratios": [1.0, 1.1]})
    ax = axes[0]
    ax.plot([0.3, 0.75], [0.3, 0.75], color="#444444", ls="--", lw=1.1, label="Perfect reliability")
    for model in MODEL_ORDER:
        g = rel[rel["model"] == model].sort_values("mean_confidence")
        ax.plot(g["mean_confidence"], g["accuracy"], marker="o", ms=4, lw=1.6, color=MODEL_COLORS[model], label=model)
    ax.set_xlabel("Mean predicted top-class confidence")
    ax.set_ylabel("Observed accuracy")
    ax.set_title("A. Reliability curves on calibrated OOS predictions")
    ax.legend(loc="upper left", fontsize=7.8, ncol=2)

    ax = axes[1]
    models = [m for m in MODEL_ORDER if m in set(cv["model"])]
    variants = ["raw", "temperature", "dirichlet"]
    vcols = {"raw": "#9ecae1", "temperature": "#1f4e79", "dirichlet": "#b2182b"}
    x = np.arange(len(models))
    w = 0.26
    for j, v in enumerate(variants):
        g = cv[cv["variant"] == v].set_index("model").reindex(models)
        ax.bar(x + (j - 1) * w, g["ece"], width=w, color=vcols[v], label=v, edgecolor="#555555", lw=0.5)
    ax.set_xticks(x)
    ax.set_xticklabels(models, rotation=18, ha="right")
    ax.set_ylabel("Expected Calibration Error (lower is better)")
    ax.set_title("B. ECE by calibration variant")
    ax.legend(loc="upper left", fontsize=8.5)
    _note(ax, "Sources: artifacts/models/arena_reliability.parquet, artifacts/models/calibration_variants.parquet")
    fig.suptitle("Probability calibration: Dirichlet scaling sharply improves Dixon-Coles reliability", fontsize=14.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 7: conformal coverage
# ---------------------------------------------------------------------------
def fig07_conformal_coverage(cfg: PipelineConfig, out: Path) -> plt.Figure:
    cs = _load(cfg, "models", "conformal_sets.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.0, 6.6))
    models = [m for m in MODEL_ORDER if m in set(cs["model"])]
    combos = [("LAC", 0.9), ("LAC", 0.95), ("APS", 0.9), ("APS", 0.95)]
    labels = ["LAC 90%", "LAC 95%", "APS 90%", "APS 95%"]
    cols = ["#9ecae1", "#1f4e79", "#f4a582", "#b2182b"]
    x = np.arange(len(models))
    w = 0.2
    ax = axes[0]
    for j, ((method, cov), lab, col) in enumerate(zip(combos, labels, cols)):
        g = cs[(cs["method"] == method) & (np.isclose(cs["target_coverage"], cov))].set_index("model").reindex(models)
        dev = (g["empirical_coverage"] - g["target_coverage"]) * 100.0
        ax.bar(x + (j - 1.5) * w, dev, width=w, color=col, label=lab, edgecolor="#555555", lw=0.4)
    ax.axhspan(-2.0, 2.0, color="#dff0d8", alpha=0.55, zorder=0)
    ax.axhline(0, color="#333333", lw=1.0)
    ax.set_xticks(x)
    ax.set_xticklabels(models, rotation=18, ha="right")
    ax.set_ylabel("Coverage deviation (percentage points)")
    ax.set_title("A. Empirical minus target coverage (green band = +/-2 pp)")
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    ax = axes[1]
    for j, ((method, cov), lab, col) in enumerate(zip(combos, labels, cols)):
        g = cs[(cs["method"] == method) & (np.isclose(cs["target_coverage"], cov))].set_index("model").reindex(models)
        ax.bar(x + (j - 1.5) * w, g["avg_set_size"], width=w, color=col, label=lab, edgecolor="#555555", lw=0.4)
    ax.set_xticks(x)
    ax.set_xticklabels(models, rotation=18, ha="right")
    ax.set_ylabel("Average prediction set size")
    ax.set_title("B. Average conformal set size")
    ax.legend(loc="lower right", fontsize=8, ncol=2)
    _note(ax, "Source: artifacts/models/conformal_sets.parquet (pooled split-conformal calibration/test halves)")
    fig.suptitle("Split-conformal uncertainty: 90% and 95% coverage achieved across all six models", fontsize=14.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 8: live At-Stake
# ---------------------------------------------------------------------------
def fig08_live_at_stake(cfg: PipelineConfig, out: Path) -> plt.Figure:
    live = load_json(cfg.artifact("simulation", "live_summary.json"))
    at = _load(cfg, "simulation", "live_at_stake.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.5, 7.8), gridspec_kw={"width_ratios": [1.05, 1.15]})
    ax = axes[0]
    leagues = live["leagues"]
    y = np.arange(len(leagues))
    fav = [r["title_favourite_prob"] for r in leagues]
    sec = [r["second_favourite_prob"] for r in leagues]
    ax.barh(y - 0.18, fav, height=0.34, color="#1f4e79", label="Title favourite")
    ax.barh(y + 0.18, sec, height=0.34, color="#9ecae1", label="Second favourite")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r['league_code']} | {r['title_favourite']}" for r in leagues], fontsize=8.2)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.08)
    ax.set_xlabel("Simulated 2026/27 title probability (10,000 runs)")
    ax.set_title("A. Live title probabilities: leader vs runner-up favourite")
    for i, (_r, p1, p2) in enumerate(zip(leagues, fav, sec)):
        ax.text(p1 + 0.012, i - 0.18, f"{p1:.3f}", va="center", fontsize=7.4)
        ax.text(p2 + 0.012, i + 0.18, f"{p2:.3f}", va="center", fontsize=7.4, color="#333333")
    ax.legend(loc="lower right", fontsize=8)

    ax = axes[1]
    top = at.sort_values("leverage", ascending=False).drop_duplicates(["league_code", "match_id", "objective"]).head(12).reset_index(drop=True)
    cols = [OBJECTIVE_COLORS.get(o, "#777777") for o in top["objective"]]
    ax.barh(np.arange(len(top)), top["leverage"], color=cols, height=0.75)
    ax.set_yticks(np.arange(len(top)))
    ax.set_yticklabels([f"{r.league_code} | {r.team} vs {r.opponent} ({r.objective})" for r in top.itertuples()], fontsize=7.4)
    ax.invert_yaxis()
    ax.set_xlabel("At-Stake leverage = |P(objective | win) - P(objective | loss)|")
    ax.set_title("B. Highest-leverage remaining fixtures (all objectives)")
    for i, (lv, un) in enumerate(zip(top["leverage"], top["p_objective_unconditional"])):
        ax.text(lv + 0.004, i, f"{lv:.3f} (base {un:.2f})", va="center", fontsize=6.8)
    ax.set_xlim(0, top["leverage"].max() * 1.38)
    handles = [Line2D([0], [0], marker="s", color="none", markerfacecolor=OBJECTIVE_COLORS[o], markersize=8, label=o)
               for o in ["title", "top_k", "top_k_alt", "relegation"]]
    ax.legend(handles=handles, loc="lower right", fontsize=8)
    _note(ax, "Sources: artifacts/simulation/live_summary.json, artifacts/simulation/live_at_stake.parquet")
    fig.suptitle("Live 2026/27 season twin: title races and match-level At-Stake leverage", fontsize=14.5, fontweight="bold", y=1.01)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 9: back-validation and counterfactuals
# ---------------------------------------------------------------------------
def fig09_backvalidation_counterfactuals(cfg: PipelineConfig, out: Path) -> plt.Figure:
    bv = _load(cfg, "simulation", "backvalidation_by_objective.parquet")
    cf = _load(cfg, "simulation", "counterfactual_aggregate.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(15.2, 6.6))
    ax = axes[0]
    objs = ["title", "top_k", "top_k_alt", "relegation"]
    case_types = ["historical_at_stake", "backtest_season"]
    ccols = {"historical_at_stake": "#1f4e79", "backtest_season": "#d99a00"}
    x = np.arange(len(objs))
    w = 0.36
    for j, ct in enumerate(case_types):
        g = bv[bv["case_type"] == ct].set_index("objective").reindex(objs)
        vals = g["mean_brier_skill_vs_base"].to_numpy(dtype=float)
        ax.bar(x + (j - 0.5) * w, vals, width=w, color=ccols[ct], label=ct, edgecolor="#555555", lw=0.5)
        for i, v in enumerate(vals):
            if np.isfinite(v):
                ax.text(i + (j - 0.5) * w, v + 0.012, f"{v:.2f}", ha="center", fontsize=7.3)
    ax.axhline(0, color="#333333", lw=1.0)
    ax.set_xticks(x)
    ax.set_xticklabels(objs)
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("Mean Brier skill vs uniform base-rate forecast")
    ax.set_title("A. Season-end back-validation of as-of forecasts")
    ax.legend(loc="upper left", fontsize=8.5)
    ax = axes[1]
    sc_order = ["xg_boost_0_2", "neutral_venue", "promotion_shock"]
    scol = {"xg_boost_0_2": "#1b7837", "neutral_venue": "#1f4e79", "promotion_shock": "#b2182b"}
    objs_cf = ["title", "top_k", "relegation"]
    x = np.arange(len(objs_cf))
    w = 0.26
    for j, sc in enumerate(sc_order):
        g = cf[cf["scenario"] == sc].set_index("objective").reindex(objs_cf)
        ax.bar(x + (j - 1) * w, g["mean_abs_delta"], width=w, color=scol[sc], label=sc, edgecolor="#555555", lw=0.5)
        for i, (mean_v, max_v) in enumerate(zip(g["mean_abs_delta"], g["max_abs_delta"])):
            ax.text(i + (j - 1) * w, mean_v + 0.0004, f"max {max_v:.2f}", ha="center", fontsize=6.8, rotation=90, va="bottom")
    ax.set_xticks(x)
    ax.set_xticklabels(objs_cf)
    ax.set_ylabel("Mean |delta probability| across 8 live leagues (124 clubs)")
    ax.set_title("B. Counterfactual effects: mean and maximum absolute change")
    ax.legend(loc="upper right", fontsize=8.3)
    ax.set_ylim(0, float(cf["mean_abs_delta"].max()) * 1.25 + 0.01)
    _note(ax, "Sources: artifacts/simulation/backvalidation_by_objective.parquet, artifacts/simulation/counterfactual_aggregate.parquet")
    fig.suptitle("Season-twin validation and model-conditional counterfactual sensitivities", fontsize=14.5, fontweight="bold", y=1.02)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Figure 10: research synthesis
# ---------------------------------------------------------------------------
def fig10_research_synthesis(cfg: PipelineConfig, out: Path) -> plt.Figure:
    covid = _load(cfg, "research", "covid_forest.parquet")
    refs = _load(cfg, "research", "referee_lab_referees.parquet")
    promo = _load(cfg, "research", "promotion_event_study.parquet")
    rules = load_json(cfg.artifact("research", "rules_summary.json"))
    covid_s = load_json(cfg.artifact("research", "covid_summary.json"))
    ref_s = load_json(cfg.artifact("research", "referee_lab_summary.json"))

    fig, axes = plt.subplots(2, 2, figsize=(15.5, 10.5))
    # A: COVID forest
    ax = axes[0, 0]
    cf = covid.sort_values("effect_goals_per_match").reset_index(drop=True)
    y = np.arange(len(cf))
    colors = ["#b2182b" if e else "#1f4e79" for e in cf["ended_early"]]
    xerr = 1.96 * cf["se_goals"].to_numpy()
    ax.errorbar(cf["effect_goals_per_match"], y, xerr=xerr, fmt="none", ecolor="#999999", elinewidth=0.8, zorder=1)
    ax.scatter(cf["effect_goals_per_match"], y, c=colors, s=16, zorder=2)
    pooled = covid_s["pooled_goals"]
    ax.axvline(0, color="#333333", lw=0.9)
    ax.axvline(pooled["pooled"], color="#b2182b", ls="--", lw=1.4)
    ax.axvline(pooled["ci_low"], color="#b2182b", ls=":", lw=1.0)
    ax.axvline(pooled["ci_high"], color="#b2182b", ls=":", lw=1.0)
    ax.set_yticks([])
    ax.set_xlabel("COVID-window change in home-goal advantage (goals/match, 95% CI)")
    ax.set_title("A. COVID-19 home-advantage effect by league (DL meta-analysis)")
    ax.annotate(f"Pooled = {pooled['pooled']:+.3f} [{pooled['ci_low']:+.3f}, {pooled['ci_high']:+.3f}]\n"
                f"p = {pooled['p_value']:.1e} | I2 = {pooled['I2_percent']:.1f}% | k = {pooled['k']}\n"
                f"Negative in {covid_s['n_leagues_negative_goal_effect']}/38 leagues",
                xy=(0.02, 0.04), xycoords="axes fraction", fontsize=8, va="bottom",
                bbox=dict(boxstyle="round,pad=0.35", facecolor="#f7f7f7", edgecolor="#cccccc"))
    handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor="#1f4e79", markersize=7, label="Full season"),
               Line2D([0], [0], marker="o", color="none", markerfacecolor="#b2182b", markersize=7, label="Ended early")]
    ax.legend(handles=handles, loc="upper left", fontsize=7.6)

    # B: referee EB distribution
    ax = axes[0, 1]
    eb = refs["eb_card_diff"].to_numpy()
    ax.hist(eb, bins=32, color="#9ecae1", edgecolor="#4c78a8", alpha=0.85)
    ax.axvline(eb.mean(), color="#b2182b", lw=1.6, ls="--", label=f"Mean EB = {eb.mean():.3f}")
    vc = ref_s["variance_components"]
    ax.set_xlabel("Empirical-Bayes shrunk card difference (home minus away)")
    ax.set_ylabel("Referees")
    ax.set_title("B. Referee home-card bias (558 referees, 72,949 matches)")
    ax.annotate(f"ICC = {vc['icc']*100:.2f}% | SD(EB) = {ref_s['sd_referee_eb_card_diff']:.3f}\n"
                f"p95 - p05 = {ref_s['p95_minus_p05_eb_card_diff']:.3f}\n"
                f"Eng vs Sco p = {ref_s['england_vs_scotland']['p_value']:.3f}",
                xy=(0.02, 0.96), xycoords="axes fraction", va="top", fontsize=8,
                bbox=dict(boxstyle="round,pad=0.35", facecolor="#f7f7f7", edgecolor="#cccccc"))
    ax.legend(loc="upper right", fontsize=8)

    # C: promotion event study
    ax = axes[1, 0]
    ax.plot(promo["event_time"], promo["mean_ppg_vs_league"], marker="o", ms=6, lw=2, color="#6a3d9a", label="Mean PPG vs league average")
    ax.fill_between(promo["event_time"], promo["mean_ppg_vs_league"] - 1.96 * promo["se_ppg_vs_league"],
                    promo["mean_ppg_vs_league"] + 1.96 * promo["se_ppg_vs_league"], color="#6a3d9a", alpha=0.18)
    ax.axhline(0, color="#333333", lw=0.9)
    ax.axvline(0, color="#888888", ls="--", lw=1.0)
    for e in promo.itertuples():
        ax.annotate(f"{e.mean_ppg_vs_league:+.2f}\nn={e.n_events}", (e.event_time, e.mean_ppg_vs_league),
                    xytext=(0, 10 if e.event_time != 0 else -28), textcoords="offset points", ha="center", fontsize=7.3)
    ax.set_xticks(promo["event_time"])
    ax.set_xlabel("Event time (season relative to first promoted season = 0)")
    ax.set_ylabel("Points per game minus league average")
    ax.set_title("C. Promotion shock: 819 promotions across six pyramids")
    ax.set_ylim(promo["mean_ppg_vs_league"].min() - 0.18, promo["mean_ppg_vs_league"].max() + 0.16)

    # D: rules DiD forest
    ax = axes[1, 1]
    rows = []
    for outcome, r in rules["var_results"].items():
        if r.get("estimable") and r.get("std_err") is not None:
            rows.append(("VAR adoption", outcome, r["coef"], r["ci_low"], r["ci_high"], r["p_value"]))
    for outcome, r in rules["five_subs_results"].items():
        if r.get("estimable") and r.get("std_err") is not None:
            rows.append(("Five subs", outcome, r["coef"], r["ci_low"], r["ci_high"], r["p_value"]))
    rd = pd.DataFrame(rows, columns=["study", "outcome", "coef", "lo", "hi", "p"])
    order = ["goals_total", "home_gd", "home_win", "yellow_total", "home_card_diff"]
    rd["outcome"] = pd.Categorical(rd["outcome"], categories=order, ordered=True)
    rd = rd.sort_values(["outcome", "study"])
    ymap: dict[str, int] = {}
    ypos = []
    labels = []
    idx = 0
    for outcome in order:
        sub = rd[rd["outcome"] == outcome]
        if len(sub) == 0:
            continue
        ymap[outcome] = idx
        for k, r in enumerate(sub.itertuples()):
            offset = (k - (len(sub) - 1) / 2) * 0.24
            ypos.append(idx + offset)
            labels.append(r.study)
            col = "#1f4e79" if r.study == "VAR adoption" else "#c55a11"
            ax.errorbar(r.coef, idx + offset, xerr=[[r.coef - r.lo], [r.hi - r.coef]], fmt="o", color=col,
                        ecolor=col, elinewidth=1.6, capsize=3, ms=5.5)
        idx += 1
    ax.axvline(0, color="#333333", lw=0.9)
    ax.set_yticks(list(ymap.values()))
    ax.set_yticklabels(list(ymap.keys()), fontsize=8.5)
    ax.set_xlabel("DiD coefficient with 95% CI (outcome units)")
    ax.set_title("D. Rules shocks: VAR adoption and five-substitutions DiD")
    handles = [Line2D([0], [0], marker="o", color="#1f4e79", markerfacecolor="#1f4e79", lw=1.5, label="VAR adoption (48,608 matches)"),
               Line2D([0], [0], marker="o", color="#c55a11", markerfacecolor="#c55a11", lw=1.5, label="Five substitutions (132,934 matches)")]
    ax.legend(handles=handles, loc="lower left", fontsize=7.6)
    _note(ax, "Sources: artifacts/research/covid_forest.parquet, referee_lab_referees.parquet, promotion_event_study.parquet, rules_summary.json")
    fig.suptitle("Causal sports-science synthesis across five studies", fontsize=15, fontweight="bold", y=1.005)
    fig.tight_layout()
    return fig


FIGURE_SPECS: list[tuple[str, str, Callable[[PipelineConfig, Path], plt.Figure]]] = [
    ("fig01_data_reconciliation.png", "Data reconciliation: 38 leagues, 296,196 clean matches", fig01_data_reconciliation),
    ("fig02_global_ratings.png", "Global club strength: top-20 Elo and Elo vs Glicko-2", fig02_global_ratings),
    ("fig03_home_advantage.png", "Home advantage: 31-year decline and league levels", fig03_home_advantage),
    ("fig04_dixon_coles.png", "Dixon-Coles club strength structure and league gamma", fig04_dixon_coles),
    ("fig05_arena_leaderboard.png", "Model arena leaderboard and season RPS", fig05_arena_leaderboard),
    ("fig06_calibration_reliability.png", "Reliability curves and calibration variant ECE", fig06_calibration_reliability),
    ("fig07_conformal_coverage.png", "Conformal coverage deviation and set size", fig07_conformal_coverage),
    ("fig08_live_at_stake.png", "Live 2026/27 title probabilities and At-Stake leverage", fig08_live_at_stake),
    ("fig09_backvalidation_counterfactuals.png", "Back-validation Brier skill and counterfactual effects", fig09_backvalidation_counterfactuals),
    ("fig10_research_synthesis.png", "Research synthesis: COVID-19, referees, promotion, rules", fig10_research_synthesis),
]


def run_figures(cfg: PipelineConfig | None = None, force: bool = True) -> dict[str, Any]:
    """Generate all 10 figures into reports/figures/ and write a figure manifest."""
    cfg = cfg or get_config()
    t0 = time.time()
    _style()
    fig_dir = cfg.report("figures")
    fig_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for fname, title, fn in FIGURE_SPECS:
        out = fig_dir / fname
        fig = fn(cfg, out)
        _save(fig, out)
        entries.append({
            "file": fname, "path": str(out.relative_to(cfg.root)).replace("\\", "/"),
            "title": title, "dpi": DPI, "bytes": int(out.stat().st_size), "sha256": sha256_file(out),
        })
        log.info("figure.saved", file=fname, kb=round(out.stat().st_size / 1024, 1))
    manifest = {
        "generated_at": utc_now(),
        "n_figures": len(entries),
        "dpi": DPI,
        "figures_dir": str(fig_dir.relative_to(cfg.root)).replace("\\", "/"),
        "figures": entries,
        "runtime_seconds": round(time.time() - t0, 1),
    }
    save_json(manifest, cfg.report("figures_manifest.json"))
    log.info("figures.done", n=len(entries), seconds=manifest["runtime_seconds"])
    return manifest
