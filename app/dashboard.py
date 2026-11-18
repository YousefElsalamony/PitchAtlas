"""PitchAtlas · Editorial Quant Cockpit (read-only Streamlit dashboard).

Run from the repository root with::

    streamlit run app/dashboard.py

Every panel reads precomputed artifacts under ``artifacts/`` and ``reports/``.
Nothing is fitted, trained or mutated at view time; Parquet reads use column
projection and predicate filters and are cached by file modification time.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.assets import components as C  # noqa: E402
from pitchatlas.config import get_config  # noqa: E402
from pitchatlas.ingest.contracts import ALLOWED_DERIVED_PREFIXES, SILVER_COLUMNS, mask_forbidden_terms  # noqa: E402
from pitchatlas.ratings.dixon_coles import scoreline_matrix_from_lambdas  # noqa: E402


@st.cache_resource(show_spinner=False)
def _cached_config():
    """Process-wide immutable pipeline configuration (no re-read on rerun)."""
    return get_config()


CFG = _cached_config()
CSS_TEXT = (ROOT / "app" / "assets" / "styles.css").read_text(encoding="utf-8")

ACCENTS = ["#10B981", "#38BDF8", "#F59E0B", "#F43F5E", "#A78BFA", "#94A3B8"]
CONTINENT_COLORS = {
    "Europe": "#38BDF8",
    "South America": "#10B981",
    "North America": "#F59E0B",
    "Asia": "#F43F5E",
    "Unassigned": "#94A3B8",
}
MODEL_COLORS = {
    "ratings_logit": "#10B981",
    "meta_stack": "#38BDF8",
    "neural": "#A78BFA",
    "gbdt": "#F59E0B",
    "dixon_coles": "#F43F5E",
    "climatology": "#94A3B8",
}
OBJECTIVE_LABELS = {
    "title": "Title",
    "top_k": "Top-k",
    "top_k_alt": "Top-k alt",
    "relegation": "Relegation",
}

st.set_page_config(
    page_title="PitchAtlas | Editorial Quant Cockpit",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ---------------------------------------------------------------------------
# Cached, read-only artifact loaders
# ---------------------------------------------------------------------------
def _artifact(rel: str) -> Path:
    return CFG.artifact(*rel.split("/"))


@st.cache_data(show_spinner=False)
def _read_json_cached(rel: str, mtime_ns: int) -> Any:
    with open(_artifact(rel), "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_json(rel: str) -> Any:
    p = _artifact(rel)
    return _read_json_cached(rel, p.stat().st_mtime_ns)


@st.cache_data(show_spinner=False)
def _read_parquet_cached(
    rel: str,
    mtime_ns: int,
    columns: tuple[str, ...] | None,
    filters: tuple[tuple[str, str, Any], ...] | None,
) -> pd.DataFrame:
    kwargs: dict[str, Any] = {"engine": "pyarrow"}
    if columns:
        kwargs["columns"] = list(columns)
    if filters:
        kwargs["filters"] = [tuple(f) for f in filters]
    return pd.read_parquet(_artifact(rel), **kwargs)


def load_df(
    rel: str,
    columns: Sequence[str] | None = None,
    filters: Sequence[tuple[str, str, Any]] | None = None,
) -> pd.DataFrame:
    p = _artifact(rel)
    cols = tuple(columns) if columns else None
    flt = tuple((str(k), str(op), v) for k, op, v in filters) if filters else None
    return _read_parquet_cached(rel, p.stat().st_mtime_ns, cols, flt).copy()


# ---------------------------------------------------------------------------
# Formatting, HTML and Plotly helpers
# ---------------------------------------------------------------------------
def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def fmt_int(value: Any) -> str:
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "n/a"


def fmt_pct(value: Any, digits: int = 1) -> str:
    return f"{_num(value) * 100:.{digits}f}%"


def fmt_num(value: Any, digits: int = 3) -> str:
    v = _num(value)
    return f"{v:+.{digits}f}" if digits < 0 else f"{v:.{digits}f}"


def fmt_signed(value: Any, digits: int = 3) -> str:
    return f"{_num(value):+.{digits}f}"


def h(html: str) -> None:
    st.markdown(html, unsafe_allow_html=True)


def _table(df: pd.DataFrame, fmt: dict[str, str] | None = None, height: int | None = None) -> None:
    view: Any = df.style.format(fmt) if fmt else df
    kwargs: dict[str, Any] = {"hide_index": True, "width": "stretch"}
    if height:
        kwargs["height"] = int(height)
    st.dataframe(view, **kwargs)


def _style_fig(fig: go.Figure, height: int = 380, title: str | None = None, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#E8EEF8", size=12),
        margin=dict(l=14, r=14, t=54 if title else 24, b=16),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=11),
        ),
        showlegend=legend,
    )
    if title:
        fig.update_layout(
            title=dict(
                text=title,
                x=0,
                xanchor="left",
                font=dict(family="Space Grotesk, sans-serif", size=15, color="#E8EEF8"),
            )
        )
    axis_style = dict(
        gridcolor="rgba(148,163,184,0.12)",
        zerolinecolor="rgba(148,163,184,0.22)",
        linecolor="rgba(148,163,184,0.22)",
        tickfont=dict(color="#94A3B8", size=11),
        title_font=dict(color="#94A3B8", size=11),
    )
    fig.update_xaxes(**axis_style)
    fig.update_yaxes(**axis_style)
    return fig


def render_fig(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=key)


def section(kicker: str, title: str, subtitle: str | None = None, meta: Sequence[str] = ()) -> None:
    meta_html = "".join(C.pill(m, "slate") for m in meta)
    h(C.section_header(kicker, title, subtitle, meta_html))


def page_footer(tag: str) -> None:
    h(C.footer(f"PitchAtlas v{CFG.project.version} · {tag}", "Read-only · precomputed artifacts · pure-football audit"))


def _display_league(code: str) -> str:
    meta = CFG.leagues.get(code, {})
    name = meta.get("name") if isinstance(meta, dict) else None
    return f"{code} · {name}" if name else str(code)


# ---------------------------------------------------------------------------
# Module 1 · Global Command Center
# ---------------------------------------------------------------------------
def page_command_center() -> None:
    dq = load_json("silver/data_quality_report.json")
    ratings = load_json("gold/ratings_summary.json")
    arena = load_json("models/arena_summary.json")
    guard = load_json("features/leakage_guard_report.json")
    live = load_json("simulation/live_summary.json")
    ha = load_json("research/home_advantage_summary.json")
    covid = load_json("research/covid_summary.json")
    referee = load_json("research/referee_lab_summary.json")
    promo = load_json("research/promotion_summary.json")
    rules = load_json("research/rules_summary.json")
    fm = load_json("audit/forensic_remediation_report.json")
    handoff = load_json("handoff_manifest.json")
    conformal = load_df(
        "models/conformal_sets.parquet",
        columns=["model", "method", "target_coverage", "empirical_coverage", "avg_set_size"],
    )
    aps95 = conformal.loc[
        (conformal["model"] == "meta_stack") & (conformal["method"] == "APS")
        & np.isclose(conformal["target_coverage"], 0.95)
    ]
    aps95_text = (
        f"conformal APS 95% coverage {aps95['empirical_coverage'].iloc[0] * 100:.1f}% with {aps95['avg_set_size'].iloc[0]:.2f} average set size"
        if not aps95.empty
        else "conformal coverage artifacts available in the arena module"
    )

    ticker = [
        {
            "code": lg["league_code"],
            "label": lg.get("title_favourite", ""),
            "prob": fmt_pct(lg.get("title_favourite_prob", 0.0)),
        }
        for lg in live.get("leagues", [])
    ]
    hero_stats = [
        {"label": "Clean Silver matches", "value": fmt_int(dq["rows"]["silver_clean_rows"]), "sub": "1995/96 → 2026/27"},
        {"label": "Canonical clubs", "value": fmt_int(dq["entity_resolution"]["unique_team_ids"]), "sub": f"{dq['coverage']['n_leagues']} leagues · {dq['coverage']['n_continents']} continents"},
        {"label": "Out-of-sample matches", "value": fmt_int(arena["n_oos_matches"]), "sub": f"{len(arena['models'])} models · 2021–2025"},
        {"label": "Live 2026/27 twins", "value": fmt_int(len(live.get("leagues", []))), "sub": f"{fmt_int(live.get('n_sims', 0))} sims per league"},
    ]
    badge = C.pill("PURE-FOOTBALL AUDIT", "emerald") + C.pill("READ-ONLY ARTIFACTS", "cyan")
    h(
        C.telemetry_hero(
            "PitchAtlas · Editorial Quant Cockpit",
            "Football intelligence, <span class='pa-hero-accent'>without the noise</span>.",
            "A probabilistic digital twin of 296,196 matches across 38 leagues — dynamic ratings, a walk-forward model arena, "
            "live 2026/27 title races and five causal sports-science studies, all computed from one reconciled archive.",
            hero_stats,
            badge,
            ticker,
        )
    )

    sections = [
        {"label": "Bronze", "value": f"{fmt_int(dq['rows']['excel_rows_read'])} Excel rows"},
        {"label": "Silver", "value": f"{fmt_int(dq['rows']['silver_clean_rows'])} clean · {fmt_int(dq['rows']['quarantined'])} quarantined"},
        {"label": "Ratings", "value": f"{fmt_int(ratings['n_clubs'])} clubs"},
        {"label": "Features", "value": f"{guard['n_features']} leak-free features"},
        {"label": "Arena", "value": f"{len(arena['models'])} models · {fmt_int(arena['n_oos_matches'])} OOS"},
        {"label": "Live twin", "value": f"{len(live.get('leagues', []))} leagues · 10k runs"},
        {"label": "Research", "value": "5 causal studies"},
        {"label": "Audit", "value": f"{handoff.get('terminology_scan', {}).get('n_hits', 0)} terminology hits"},
    ]
    h(C.pipeline_strip(sections))

    top = ratings.get("top25_global", [])
    leader = top[0] if top else {}
    winner = arena.get("winner_by_rps") or arena.get("winner", "")
    live_leagues = live.get("leagues", [])
    kpis = [
        {"label": "Global Elo leader", "value": f"{leader.get('team_name', 'n/a')} · {_num(leader.get('elo')):.1f}", "sub": f"{leader.get('country', '')} · {leader.get('last_league', '')}", "tone": "emerald"},
        {"label": "Arena leader", "value": f"{winner}", "sub": f"calibrated RPS {_num(arena.get('winner_rps')):.5f}", "tone": "cyan"},
        {"label": "Leakage firewall", "value": f"{sum(bool(v.get('passed')) for v in [guard.get('temporal_guard', {}), guard.get('self_row_invariance', {}), guard.get('future_perturbation', {}), guard.get('forbidden_feature_scan', {}), guard.get('target_shuffle_canary', {})])}/5 passed", "sub": f"{guard['n_features']} features · 0 temporal violations", "tone": "emerald"},
        {"label": "Live title favourite", "value": fmt_pct(live_leagues[0].get("title_favourite_prob", 0.0)) if live_leagues else "n/a", "sub": f"{live_leagues[0].get('title_favourite', '')} · {live_leagues[0].get('league_code', '')}" if live_leagues else "", "tone": "amber"},
        {"label": "Home advantage trend", "value": f"{fmt_signed(ha['season_home_goal_advantage_trend']['coef'], 4)} / season", "sub": f"p = {ha['season_home_goal_advantage_trend']['p_value']:.2e} · {ha['n_matches']:,} matches", "tone": "crimson"},
        {"label": "COVID-19 home dip", "value": f"{fmt_signed(covid['pooled_goals']['pooled'], 3)} goals", "sub": f"95% CI [{covid['pooled_goals']['ci_low']:+.3f}, {covid['pooled_goals']['ci_high']:+.3f}]", "tone": "amber"},
    ]
    h(C.kpi_grid(kpis, columns=3))

    five = [
        {
            "title": "Home advantage is eroding",
            "headline": f"{fmt_signed(ha['season_home_goal_advantage_trend']['coef'], 4)} goals per season",
            "detail": f"League random-effects pooled slope {fmt_signed(ha['league_slope_meta']['pooled'], 4)} per decade (I² = {ha['league_slope_meta']['I2_percent']:.1f}%); first-10 mean {ha['first10_mean_home_goal_advantage']:.3f} vs last-10 {ha['last10_mean_home_goal_advantage']:.3f}.",
            "tone": "emerald",
        },
        {
            "title": "COVID-19 compressed the home edge",
            "headline": f"{fmt_signed(covid['pooled_goals']['pooled'], 3)} goals per match",
            "detail": f"p = {covid['pooled_goals']['p_value']:.1e}; home-win shift {fmt_signed(covid['pooled_home_win']['pooled'], 4)}; home points share shift {fmt_signed(covid['pooled_home_pts_share']['pooled'], 4)} across {covid['n_leagues']} leagues.",
            "tone": "cyan",
        },
        {
            "title": "VAR did not shift home advantage",
            "headline": f"Home-fouls diff {rules['var_results']['home_fouls_diff']['coef']:+.3f}",
            "detail": f"Staggered adoption difference-in-differences over {rules['var_sample_matches']:,} matches: goals {rules['var_results']['goals_total']['coef']:+.4f} (p = {rules['var_results']['goals_total']['p_value']:.3f}), yellow cards {rules['var_results']['yellow_total']['coef']:+.3f} (p = {rules['var_results']['yellow_total']['p_value']:.3f}); home fouls differential {rules['var_results']['home_fouls_diff']['coef']:+.3f} (p = {rules['var_results']['home_fouls_diff']['p_value']:.1e}).",
            "tone": "amber",
        },
        {
            "title": "Referee card bias is real but small",
            "headline": f"ICC {referee['variance_components']['icc']:.4f}",
            "detail": f"{referee['n_referees_total']} referees, {referee['n_referees_analysed']} analysed over {referee['n_matches']:,} matches; empirical-Bayes card-difference sd {referee['sd_referee_eb_card_diff']:.3f}, p95−p05 gap {referee['p95_minus_p05_eb_card_diff']:.3f}.",
            "tone": "crimson",
        },
        {
            "title": "Promotion is a structural shock",
            "headline": f"{fmt_signed(promo['pre_to_first_paired']['mean_ppg_drop'], 3)} PPG drop",
            "detail": f"{promo['n_promotion_events']} promotions: {fmt_pct(promo['survival']['share_still_in_promoted_league_year1'])} stay in the promoted tier at year 1; {fmt_pct(promo['survival']['share_relegated_within_3_seasons'])} are relegated within three seasons.",
            "tone": "cyan",
        },
        {
            "title": "One leak-free model arena",
            "headline": f"{winner} wins on RPS",
            "detail": f"Walk-forward {arena['n_oos_matches']:,} out-of-sample matches, {arena['n_features']} pre-match features; {aps95_text}.",
            "tone": "emerald",
        },
    ]
    h(C.discovery_grid(five))

    st.markdown("### Club power index")
    latest = load_df(
        "gold/team_ratings_latest.parquet",
        columns=["world_rank", "team_id", "team_name", "country", "last_league", "elo", "elo_sigma", "glicko", "golo_net", "pi_overall_post", "n_matches"],
    ).sort_values("world_rank")
    h(C.club_card_grid(latest.head(3).to_dict("records"), "three"))

    left, right = st.columns([1.15, 1.0])
    with left:
        lsim = load_df(
            "simulation/live_season_simulations.parquet",
            columns=["league_code", "team", "title_prob", "expected_rank", "n_sims"],
        )
        leaders = (
            lsim.sort_values(["league_code", "title_prob"], ascending=[True, False])
            .groupby("league_code", as_index=False)
            .head(1)
            .sort_values("title_prob", ascending=True)
        )
        fig = px.bar(
            leaders,
            x="title_prob",
            y="league_code",
            orientation="h",
            color="title_prob",
            color_continuous_scale=["#1E3A4A", "#38BDF8", "#10B981"],
            text=leaders["title_prob"].map(lambda v: f"{v * 100:.1f}%"),
            hover_data=["team", "n_sims"],
            labels={"title_prob": "Title probability", "league_code": ""},
            title="Live 2026/27 title favourites · 10,000 simulations",
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        fig.update_layout(coloraxis_showscale=False)
        render_fig(_style_fig(fig, 410), key="cc_live_title")
    with right:
        lb = load_df("models/arena_leaderboard.parquet", columns=["rank", "model", "raw_rps", "rps", "logloss", "ece", "accuracy"]).sort_values("rank")
        fig = go.Figure()
        fig.add_bar(x=lb["model"], y=lb["raw_rps"], name="Raw RPS", marker_color="#475569")
        fig.add_bar(x=lb["model"], y=lb["rps"], name="Calibrated RPS", marker_color="#10B981")
        fig.update_layout(barmode="group", title="Out-of-sample model arena · RPS (lower is better)")
        render_fig(_style_fig(fig, 410), key="cc_arena")

    left2, right2 = st.columns([1.1, 1.0])
    with left2:
        season = load_df("research/home_advantage_season.parquet", columns=["season_start_year", "season_label", "home_goal_advantage", "home_win_pct", "home_pts_share"])
        fig = go.Figure()
        fig.add_scatter(x=season["season_start_year"], y=season["home_goal_advantage"], mode="lines+markers", name="Home goal advantage", line=dict(color="#10B981", width=2.5), marker=dict(size=5))
        fig.add_scatter(x=season["season_start_year"], y=season["home_win_pct"], mode="lines", name="Home win share", line=dict(color="#38BDF8", width=1.8, dash="dot"))
        fig.update_layout(title="31-year home advantage curve · all 38 leagues")
        render_fig(_style_fig(fig, 350, legend=True), key="cc_hfa")
    with right2:
        audit = fm.get("checks", {})
        audit_items = [
            {"label": k.replace("_", " ").title(), "passed": bool(v), "evidence": "verified by forensic audit"}
            for k, v in audit.items()
        ]
        if audit_items:
            h(C.check_grid(audit_items[:6]))

    page_footer("Global Command Center")


# ---------------------------------------------------------------------------
# Module 2 · Club Deep-Dive & 31-Year Trajectory Lab
# ---------------------------------------------------------------------------
def page_club_lab() -> None:
    latest = load_df("gold/team_ratings_latest.parquet").sort_values("world_rank")
    labels = {
        r.team_id: f"#{int(r.world_rank):>4} · {r.team_name} · {r.country} · {r.last_league} (Elo {r.elo:.1f})"
        for r in latest.itertuples()
    }
    options = latest["team_id"].tolist()
    selected = st.selectbox(
        "Select a club",
        options,
        index=0,
        format_func=lambda tid: labels.get(tid, tid),
        key="club_select",
    )
    row = latest.loc[latest["team_id"] == selected].iloc[0]

    hist = load_df(
        "gold/ratings_history.parquet",
        columns=[
            "match_id", "date", "league_code", "season_label", "season_start_year",
            "team_id", "team_name", "side", "elo_pre", "elo_post", "world_rank_post",
            "points_share", "ftr",
        ],
        filters=[("team_id", "==", selected)],
    ).sort_values(["date", "match_id"])
    glick = load_df(
        "gold/glicko_history.parquet",
        columns=["match_id", "glicko_post", "glicko_rd_post"],
        filters=[("team_id", "==", selected)],
    )
    pi = load_df(
        "gold/pi_history.parquet",
        columns=["match_id", "pi_overall_post"],
        filters=[("team_id", "==", selected)],
    )
    df = hist.merge(glick, on="match_id", how="left").merge(pi, on="match_id", how="left")
    if df.empty:
        h(C.callout("No rating history is stored for this club yet.", amber=True))
        return

    if "ftr" in df.columns:
        df["result"] = np.where(
            df["ftr"] == "D",
            "D",
            np.where(
                ((df["side"] == "H") & (df["ftr"] == "H")) | ((df["side"] == "A") & (df["ftr"] == "A")),
                "W",
                "L",
            ),
        )
    else:
        df["result"] = "?"

    league_code = str(row.get("last_league", ""))
    league_meta = CFG.leagues.get(league_code, {})
    n_seasons = int(df["season_start_year"].nunique())
    peak_elo = float(df["elo_post"].max())
    kpis = [
        {"label": "World rank", "value": f"#{int(row['world_rank'])}", "sub": f"of {len(latest):,} canonical clubs", "tone": "emerald"},
        {"label": "Global Elo", "value": f"{_num(row.get('elo')):.1f}", "sub": f"peak in archive {peak_elo:.1f} · σ {_num(row.get('elo_sigma')):.1f}", "tone": "cyan"},
        {"label": "Glicko-2 rating", "value": f"{_num(row.get('glicko')):.1f}", "sub": f"latest RD {_num(df['glicko_rd_post'].iloc[-1]):.1f}", "tone": "amber"},
        {"label": "Pi rating", "value": f"{_num(row.get('pi_overall_post')):.3f}", "sub": "Points-share / Glicko / Elo composite", "tone": "emerald"},
        {"label": "Archive matches", "value": fmt_int(len(df)), "sub": f"{n_seasons} seasons rated · {df['league_code'].nunique()} league codes", "tone": "cyan"},
        {"label": "Last league", "value": f"{league_code}", "sub": f"{league_meta.get('name', league_code)} · {row.get('country', '')}", "tone": "amber"},
    ]
    h(C.kpi_grid(kpis, columns=3))

    chart_df = df.sort_values("date")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_scatter(
        x=chart_df["date"], y=chart_df["elo_post"], name="Global Elo",
        mode="lines", line=dict(color="#10B981", width=2.6),
    )
    fig.add_scatter(
        x=chart_df["date"], y=chart_df["glicko_post"], name="Glicko-2",
        mode="lines", line=dict(color="#38BDF8", width=1.9, dash="dot"), secondary_y=True,
    )
    fig.update_yaxes(title_text="Elo", secondary_y=False)
    fig.update_yaxes(title_text="Glicko-2", secondary_y=True, showgrid=False)
    render_fig(_style_fig(fig, 430, title=f"{row.get('team_name', selected)} · rating trajectory across {n_seasons} seasons"), key="club_traj")

    left, right = st.columns([1.0, 1.35])
    with left:
        st.markdown("#### Club power profile")
        h(C.club_power_card(row.to_dict()))
        st.markdown("#### Home / away split")
        split = (
            df.groupby("side", as_index=False)
            .agg(
                matches=("match_id", "count"),
                wins=("result", lambda s: int((s == "W").sum())),
                draws=("result", lambda s: int((s == "D").sum())),
                losses=("result", lambda s: int((s == "L").sum())),
                avg_elo=("elo_post", "mean"),
                avg_rank=("world_rank_post", "mean"),
            )
        )
        side_labels = {"H": "Home", "A": "Away"}
        split.insert(0, "Venue", split["side"].map(side_labels).fillna(split["side"]))
        split["PPG"] = (split["wins"] * 3 + split["draws"]) / split["matches"].clip(lower=1)
        split = split[["Venue", "matches", "wins", "draws", "losses", "PPG", "avg_elo", "avg_rank"]]
        _table(split, {"PPG": "{:.2f}", "avg_elo": "{:.1f}", "avg_rank": "{:.1f}"})
    with right:
        st.markdown("#### Season-by-season rollup")
        roll = (
            df.groupby(["season_start_year", "season_label", "league_code"], as_index=False)
            .agg(
                matches=("match_id", "count"),
                wins=("result", lambda s: int((s == "W").sum())),
                draws=("result", lambda s: int((s == "D").sum())),
                losses=("result", lambda s: int((s == "L").sum())),
                elo_start=("elo_pre", "first"),
                elo_end=("elo_post", "last"),
                elo_peak=("elo_post", "max"),
                elo_low=("elo_post", "min"),
                glicko_end=("glicko_post", "last"),
                best_rank=("world_rank_post", "min"),
                avg_rank=("world_rank_post", "mean"),
            )
            .sort_values(["season_start_year", "league_code"], ascending=[False, True])
        )
        roll["elo_delta"] = roll["elo_end"] - roll["elo_start"]
        roll["PPG"] = (roll["wins"] * 3 + roll["draws"]) / roll["matches"].clip(lower=1)
        view = roll.rename(
            columns={
                "season_label": "Season", "league_code": "League", "matches": "P",
                "wins": "W", "draws": "D", "losses": "L", "elo_end": "Elo", "elo_delta": "Δ Elo",
                "best_rank": "Best rank", "glicko_end": "Glicko",
            }
        )[["Season", "League", "P", "W", "D", "L", "PPG", "Elo", "Δ Elo", "Glicko", "Best rank"]]
        _table(
            view,
            {"PPG": "{:.2f}", "Elo": "{:.1f}", "Δ Elo": "{:+.1f}", "Glicko": "{:.1f}", "Best rank": "{:.0f}"},
            height=360,
        )

    st.markdown("#### 31-year home-advantage lab")
    season = load_df(
        "research/home_advantage_season.parquet",
        columns=["season_start_year", "season_label", "home_goal_advantage", "home_win_pct", "home_pts_share"],
    ).sort_values("season_start_year")
    trends = load_df("research/home_advantage_league_trends.parquet")
    ha = load_json("research/home_advantage_summary.json")
    hfa = load_df("gold/league_hfa_latest.parquet")
    league_row = hfa.loc[hfa["league_code"] == league_code]
    dc_params = load_df("gold/dc_league_params.parquet", columns=["league_code", "gamma"])
    gamma_rows = dc_params.loc[dc_params["league_code"] == league_code, "gamma"]
    gamma_value = float(gamma_rows.iloc[0]) if not gamma_rows.empty else float("nan")
    ha_left, ha_right = st.columns([1.15, 1.0])
    with ha_left:
        fig2 = go.Figure()
        fig2.add_scatter(
            x=season["season_start_year"], y=season["home_goal_advantage"],
            mode="lines+markers", name="Home goal advantage",
            line=dict(color="#10B981", width=2.4), marker=dict(size=5),
        )
        fig2.add_scatter(
            x=season["season_start_year"], y=season["home_pts_share"],
            mode="lines", name="Home points share",
            line=dict(color="#F59E0B", width=1.8, dash="dot"),
        )
        fig2.add_vline(x=2020, line_dash="dash", line_color="#F43F5E", opacity=0.6)
        if not league_row.empty:
            lr = league_row.iloc[0]
            fig2.add_hline(
                y=lr["hfa_goals_latest"], line_dash="dot", line_color="#38BDF8", opacity=0.75,
                annotation_text=f"{league_code} latest HFA {lr['hfa_goals_latest']:.3f}",
                annotation_font_color="#38BDF8",
            )
        render_fig(_style_fig(fig2, 360, title="Home advantage by season · 1995/96 → 2026/27"), key="club_lab_ha")
        if not league_row.empty:
            lr = league_row.iloc[0]
            chips = C.chip_row(
                [
                    f"{league_code} · {lr.get('country', '')}",
                    f"Latest season {lr.get('latest_season', '')}",
                    f"Home win {fmt_pct(lr.get('home_win_pct_latest', 0))}",
                    f"Home points share {fmt_pct(lr.get('home_points_share_latest', 0))}",
                    f"Dixon-Coles γ {gamma_value:.3f}" if math.isfinite(gamma_value) else "Dixon-Coles γ n/a",
                ]
            )
            h(chips)
    with ha_right:
        trend_sorted = trends.sort_values("slope_per_decade", ascending=True).copy()
        trend_sorted["highlight"] = np.where(trend_sorted["league_code"] == league_code, "Selected club league", "Other leagues")
        fig3 = px.bar(
            trend_sorted,
            x="slope_per_decade", y="league_code", orientation="h",
            color="highlight",
            color_discrete_map={"Selected club league": "#10B981", "Other leagues": "#475569"},
            hover_data=["country", "tier", "mean_home_goal_advantage", "q_value_fdr", "sig_fdr_05"],
            labels={"slope_per_decade": "Home-goal advantage slope per decade", "league_code": "", "highlight": ""},
            title="League trend slopes per decade · selected league highlighted",
        )
        render_fig(_style_fig(fig3, 360, legend=True), key="club_lab_trends")
    h(
        C.callout(
            f"<b>Meta-analysis:</b> league random-effects pooled slope {ha['league_slope_meta']['pooled']:+.4f} goals per decade "
            f"(95% CI [{ha['league_slope_meta']['ci_low']:+.4f}, {ha['league_slope_meta']['ci_high']:+.4f}], "
            f"I² = {ha['league_slope_meta']['I2_percent']:.1f}%); {ha['n_leagues_negative_slope']}/{ha['n_leagues']} leagues negative, "
            f"{ha['n_leagues_trend_sig_fdr_05']} FDR-significant."
        )
    )
    page_footer("Club Deep-Dive & 31-Year Trajectory Lab")


# ---------------------------------------------------------------------------
# Module 3 · Match Digital Twin / What-If Sandbox
# ---------------------------------------------------------------------------
def _matrix_outcomes(mat: np.ndarray) -> dict[str, float]:
    n = mat.shape[0]
    i, j = np.indices((n, n))
    return {
        "home": float(mat[i > j].sum()),
        "draw": float(mat[i == j].sum()),
        "away": float(mat[i < j].sum()),
        "over25": float(mat[(i + j) >= 3].sum()),
        "btts": float(mat[(i > 0) & (j > 0)].sum()),
    }


def _top_scorelines(mat: np.ndarray, limit: int = 8) -> list[tuple[int, int, float]]:
    rows = [(int(i), int(j), float(mat[i, j])) for i in range(mat.shape[0]) for j in range(mat.shape[1])]
    rows.sort(key=lambda t: t[2], reverse=True)
    return rows[:limit]


def page_match_twin() -> None:
    fixtures = load_df("simulation/live_remaining_fixtures.parquet")
    params = load_df("simulation/live_dc_params.parquet")
    conformal = load_df("models/conformal_sets.parquet")
    live = load_json("simulation/live_summary.json")
    dc_ref = load_json("gold/dc_matrices/leagues.json")
    if fixtures.empty:
        h(C.callout("No live fixtures are present in the artifact archive yet.", amber=True))
        return

    league_list = sorted(fixtures["league_code"].dropna().unique().tolist())
    c1, c2 = st.columns([1.0, 2.2])
    with c1:
        league_code = st.selectbox("Live league", league_list, format_func=_display_league, key="twin_league")
    lf = fixtures.loc[fixtures["league_code"] == league_code].sort_values(["match_id"]).reset_index(drop=True)
    fx_labels = {str(r.match_id): f"{r.home_team} vs {r.away_team}" for r in lf.itertuples()}
    with c2:
        match_id = st.selectbox(
            "Remaining fixture · constructed from prior-season pair counts",
            lf["match_id"].astype(str).tolist(),
            format_func=lambda m: fx_labels.get(m, m),
            key="twin_fixture",
        )
    fx = lf.loc[lf["match_id"].astype(str) == str(match_id)].iloc[0]
    home_team = str(fx["home_team"])
    away_team = str(fx["away_team"])
    lam_home = float(fx["lambda_home"])
    lam_away = float(fx["lambda_away"])

    lp = params.loc[params["league_code"] == league_code]
    rho_fit = float(lp["rho"].iloc[0])
    gamma_fit = float(lp["gamma"].iloc[0])
    xi_fit = float(lp["xi"].iloc[0])

    section(
        "Match Digital Twin · What-If Lab",
        f"{home_team} vs {away_team}",
        "An exact Dixon-Coles scoreline engine built from stored live expected goals and league low-score dependence. "
        "Move the expected-goals multipliers and ρ shift to see how the 1X2 distribution and 0–5 scoreline grid respond.",
        [
            f"{_display_league(league_code)}",
            f"Season {fx['season_label']}",
            f"Match {fx['match_id']}",
            f"Fitted ρ {rho_fit:+.4f}",
            f"γ {gamma_fit:.4f}",
            f"ξ {xi_fit:.4f}",
        ],
    )
    h(C.callout(f"<b>Fixture construction note:</b> {live.get('fixture_construction_note', '')}", amber=True))

    ref_entries = dc_ref.get(league_code, {}).get("matrices", []) if isinstance(dc_ref.get(league_code), dict) else []
    ref_match = next((e for e in ref_entries if e.get("home") == home_team and e.get("away") == away_team), None)
    ref_exact = False
    ref_delta = 0.0
    if ref_match and abs(_num(ref_match.get("lambda_home")) - lam_home) < 1e-6 and abs(_num(ref_match.get("lambda_away")) - lam_away) < 1e-6:
        ref_exact = True

    sl1, sl2, sl3 = st.columns(3)
    home_mult = sl1.slider("Home expected-goals multiplier", 0.5, 1.5, 1.0, 0.05, key="twin_home_mult")
    away_mult = sl2.slider("Away expected-goals multiplier", 0.5, 1.5, 1.0, 0.05, key="twin_away_mult")
    rho_shift = sl3.slider("Dixon-Coles ρ shift", -0.10, 0.10, 0.0, 0.01, key="twin_rho_shift")

    max_goals = 10
    mat_base = scoreline_matrix_from_lambdas(lam_home, lam_away, rho_fit, max_goals=max_goals, normalize=True)
    lam_h_what = max(lam_home * float(home_mult), 0.01)
    lam_a_what = max(lam_away * float(away_mult), 0.01)
    rho_what = float(np.clip(rho_fit + float(rho_shift), -0.20, 0.15))
    mat_what = scoreline_matrix_from_lambdas(lam_h_what, lam_a_what, rho_what, max_goals=max_goals, normalize=True)

    base = _matrix_outcomes(mat_base)
    what = _matrix_outcomes(mat_what)
    top_base = _top_scorelines(mat_base, 10)
    top_what = _top_scorelines(mat_what, 10)
    base_top = top_base[0]
    what_top = top_what[0]

    if ref_exact and ref_match is not None:
        ref_delta = max(
            abs(_num(ref_match.get("p_home")) - base["home"]),
            abs(_num(ref_match.get("p_draw")) - base["draw"]),
            abs(_num(ref_match.get("p_away")) - base["away"]),
        )
        meta_html = C.pill(f"Stored DC matrix reconciled · max Δ {ref_delta:.2e}", "emerald")
    elif ref_match is not None:
        meta_html = C.pill("Stored fit reference differs from live fixture λ · live λ + league ρ used", "amber")
    else:
        meta_html = C.pill("Computed from live λ + fitted league ρ via exact DC matrix", "cyan")
    h(f'<div class="pa-chip-row">{meta_html}</div>')

    left, right = st.columns(2)
    with left:
        st.markdown("##### Baseline")
        h(
            C.probability_gauges(
                base["home"], base["draw"], base["away"], home_team, away_team,
                title="Baseline 1X2 · exact scoreline matrix", subtitle=f"λ {lam_home:.3f} – {lam_away:.3f} · ρ {rho_fit:+.3f}",
            )
        )
        h(C.xg_gauges(home_team, lam_home, away_team, lam_away, max_value=3.0))
    with right:
        st.markdown("##### What-if")
        h(
            C.probability_gauges(
                what["home"], what["draw"], what["away"], home_team, away_team,
                title=f"What-if 1X2 · ×{home_mult:.2f} home / ×{away_mult:.2f} away", subtitle=f"λ {lam_h_what:.3f} – {lam_a_what:.3f} · ρ {rho_what:+.3f}",
            )
        )
        h(C.xg_gauges(home_team, lam_h_what, away_team, lam_a_what, max_value=3.0))

    delta_kpis = [
        {"label": "Δ Home win", "value": f"{(what['home'] - base['home']) * 100:+.2f} pp", "sub": f"{base['home'] * 100:.1f}% → {what['home'] * 100:.1f}%", "tone": "emerald"},
        {"label": "Δ Draw", "value": f"{(what['draw'] - base['draw']) * 100:+.2f} pp", "sub": f"{base['draw'] * 100:.1f}% → {what['draw'] * 100:.1f}%", "tone": "amber"},
        {"label": "Δ Away win", "value": f"{(what['away'] - base['away']) * 100:+.2f} pp", "sub": f"{base['away'] * 100:.1f}% → {what['away'] * 100:.1f}%", "tone": "cyan"},
        {"label": "Δ Total xG", "value": f"{(lam_h_what + lam_a_what) - (lam_home + lam_away):+.2f}", "sub": f"{(lam_h_what + lam_a_what):.2f} total expected goals", "tone": "cyan"},
        {"label": "Over 2.5 goals", "value": f"{what['over25'] * 100:.1f}%", "sub": f"baseline {base['over25'] * 100:.1f}% · {(what['over25'] - base['over25']) * 100:+.2f} pp", "tone": "amber"},
        {"label": "Both teams score", "value": f"{what['btts'] * 100:.1f}%", "sub": f"baseline {base['btts'] * 100:.1f}% · {(what['btts'] - base['btts']) * 100:+.2f} pp", "tone": "emerald"},
    ]
    h(C.kpi_grid(delta_kpis, columns=3))

    st.markdown("##### Split-conformal uncertainty badges · meta_stack")
    ms_conf = conformal.loc[conformal["model"] == "meta_stack"].sort_values(["method", "target_coverage"])
    if not ms_conf.empty:
        h(C.conformal_badges(ms_conf.to_dict("records")))
    else:
        h(C.callout("Conformal set artifacts are not available for meta_stack.", amber=True))

    hm1, hm2 = st.columns(2)
    base_top_cell = np.unravel_index(int(np.argmax(mat_base[:6, :6])), (6, 6))
    what_top_cell = np.unravel_index(int(np.argmax(mat_what[:6, :6])), (6, 6))
    with hm1:
        h(
            C.scoreline_heatmap(
                mat_base[:6, :6].tolist(), home_team, away_team,
                top_cell=(int(base_top_cell[0]), int(base_top_cell[1])), max_goals=5,
            )
        )
    with hm2:
        h(
            C.scoreline_heatmap(
                mat_what[:6, :6].tolist(), home_team, away_team,
                top_cell=(int(what_top_cell[0]), int(what_top_cell[1])), max_goals=5,
            )
        )

    left_tbl, right_tbl = st.columns([1.0, 1.0])
    with left_tbl:
        st.markdown("##### Most likely scorelines · baseline vs what-if")
        b_map = {(i, j): p for i, j, p in top_base}
        w_map = {(i, j): p for i, j, p in top_what}
        keys = sorted(set(b_map) | set(w_map), key=lambda k: max(b_map.get(k, 0.0), w_map.get(k, 0.0)), reverse=True)[:10]
        rows = [
            {
                "Scoreline": f"{h}-{a}", "Baseline": b_map.get((h, a), 0.0),
                "What-if": w_map.get((h, a), 0.0), "Δ": w_map.get((h, a), 0.0) - b_map.get((h, a), 0.0),
            }
            for h, a in keys
        ]
        _table(pd.DataFrame(rows), {"Baseline": "{:.2%}", "What-if": "{:.2%}", "Δ": "{:+.2%}"})
    with right_tbl:
        st.markdown("##### Distribution diagnostics")
        diag = pd.DataFrame(
            [
                {"Metric": "Most likely scoreline (full grid)", "Baseline": f"{base_top[0]}-{base_top[1]} ({base_top[2] * 100:.2f}%)", "What-if": f"{what_top[0]}-{what_top[1]} ({what_top[2] * 100:.2f}%)"},
                {"Metric": "Over 2.5 goals", "Baseline": f"{base['over25'] * 100:.2f}%", "What-if": f"{what['over25'] * 100:.2f}%"},
                {"Metric": "Under 2.5 goals", "Baseline": f"{(1 - base['over25']) * 100:.2f}%", "What-if": f"{(1 - what['over25']) * 100:.2f}%"},
                {"Metric": "Both teams score", "Baseline": f"{base['btts'] * 100:.2f}%", "What-if": f"{what['btts'] * 100:.2f}%"},
                {"Metric": "Home clean sheet", "Baseline": f"{mat_base[:, 0].sum() * 100:.2f}%", "What-if": f"{mat_what[:, 0].sum() * 100:.2f}%"},
                {"Metric": "Away clean sheet", "Baseline": f"{mat_base[0, :].sum() * 100:.2f}%", "What-if": f"{mat_what[0, :].sum() * 100:.2f}%"},
                {"Metric": "Total expected goals", "Baseline": f"{lam_home + lam_away:.3f}", "What-if": f"{lam_h_what + lam_a_what:.3f}"},
                {"Metric": "Dixon-Coles ρ", "Baseline": f"{rho_fit:+.4f}", "What-if": f"{rho_what:+.4f}"},
                {"Metric": "Grid mass 0–5 cells", "Baseline": f"{mat_base[:6, :6].sum() * 100:.2f}%", "What-if": f"{mat_what[:6, :6].sum() * 100:.2f}%"},
            ]
        )
        _table(diag)
    h(
        C.callout(
            f"<b>Exact matrix identity:</b> each 11×11 baseline matrix sums to {mat_base.sum():.6f} and the what-if matrix to {mat_what.sum():.6f}; "
            f"the low-score τ correction is applied to (0,0), (1,0), (0,1) and (1,1) using the fitted league ρ."
        )
    )
    page_footer("Match Digital Twin / What-If")


# ---------------------------------------------------------------------------
# Module 4 · Live At-Stake & 10k-run Season Simulator
# ---------------------------------------------------------------------------
def page_live_twin() -> None:
    live = load_json("simulation/live_summary.json")
    hist = load_json("simulation/historical_summary.json")
    cf_summary = load_json("simulation/counterfactual_summary.json")
    lsim = load_df("simulation/live_season_simulations.parquet")
    lpos = load_df("simulation/live_position_distributions.parquet")
    at_stake = load_df("simulation/live_at_stake.parquet")
    back_overall = load_df("simulation/backvalidation_overall.parquet")
    back_by_obj = load_df("simulation/backvalidation_by_objective.parquet")
    cf_eff = load_df("simulation/counterfactual_effects.parquet")
    cf_agg = load_df("simulation/counterfactual_aggregate.parquet")

    league_meta = {lg["league_code"]: lg for lg in live.get("leagues", [])}
    leagues = list(league_meta.keys())
    if not leagues:
        h(C.callout("No live season twin artifacts found.", amber=True))
        return

    def _league_fmt(code: str) -> str:
        m = league_meta.get(code, {})
        return f"{_display_league(code)} · {m.get('title_favourite', '')} {fmt_pct(m.get('title_favourite_prob', 0))}"

    section(
        "Live At-Stake · 10,000-run Season Simulator",
        "2026/27 title races, position distributions and swing matches",
        "Monte Carlo rollouts of every remaining fixture from stored time-decayed Dixon-Coles parameters. "
        "Leverage measures how much a team's objective probability swings between winning and losing that fixture.",
        [f"{len(leagues)} live leagues", f"{fmt_int(live.get('n_sims', 0))} simulations per league", f"Seed {live.get('seed')}"],
    )
    sel_league = st.selectbox("Live league", leagues, format_func=_league_fmt, key="live_league")
    lmeta = league_meta[sel_league]
    lsim_league = lsim.loc[lsim["league_code"] == sel_league].sort_values("title_prob", ascending=False)
    kpis = [
        {"label": "Teams", "value": fmt_int(lmeta.get("teams", len(lsim_league))), "sub": f"As of {lmeta.get('as_of_date', '')}", "tone": "slate"},
        {"label": "Matches played", "value": fmt_int(lmeta.get("played_matches", 0)), "sub": "2026/27 season to date", "tone": "cyan"},
        {"label": "Remaining fixtures", "value": fmt_int(lmeta.get("n_remaining", 0)), "sub": "constructed from prior-season pair counts", "tone": "amber"},
        {"label": "Simulations", "value": fmt_int(lmeta.get("n_sims", live.get("n_sims", 0))), "sub": f"common seed {live.get('seed')}", "tone": "emerald"},
        {"label": "Title favourite", "value": f"{lmeta.get('title_favourite', '')}", "sub": fmt_pct(lmeta.get("title_favourite_prob", 0)), "tone": "emerald"},
        {"label": "Top-4 favourite", "value": f"{lmeta.get('top4_favourite', '')}", "sub": f"second favourite {lmeta.get('second_favourite', '')} {fmt_pct(lmeta.get('second_favourite_prob', 0))}", "tone": "cyan"},
    ]
    h(C.kpi_grid(kpis, columns=3))

    left, right = st.columns([1.05, 1.15])
    with left:
        top_n = lsim_league.head(10).sort_values("title_prob", ascending=True)
        fig = px.bar(
            top_n, x="title_prob", y="team", orientation="h",
            color="title_prob", color_continuous_scale=["#1E3A4A", "#38BDF8", "#10B981"],
            text=top_n["title_prob"].map(lambda v: f"{v * 100:.1f}%"),
            hover_data=["expected_rank", "expected_points", "top_k_prob", "relegation_prob"],
            labels={"title_prob": "Title probability", "team": ""},
            title=f"{sel_league} · title probability",
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        fig.update_layout(coloraxis_showscale=False, xaxis=dict(range=[0, min(1.0, float(top_n["title_prob"].max()) * 1.25 + 0.02)]))
        render_fig(_style_fig(fig, 380), key="live_title_bars")
    with right:
        team_order = lsim_league.sort_values("expected_rank", ascending=True)["team"].tolist()
        pos_pivot = (
            lpos.loc[lpos["league_code"] == sel_league]
            .pivot_table(index="team", columns="final_position", values="probability", aggfunc="sum")
            .reindex(team_order)
        )
        fig2 = go.Figure(
            data=go.Heatmap(
                z=pos_pivot.values,
                x=[f"P{int(c)}" for c in pos_pivot.columns],
                y=pos_pivot.index.tolist(),
                colorscale=[[0.0, "#111824"], [0.35, "#1E3A4A"], [0.7, "#0F766E"], [1.0, "#10B981"]],
                colorbar=dict(title=dict(text="Prob", font=dict(color="#94A3B8")), tickfont=dict(color="#94A3B8")),
                hovertemplate="%{y}<br>%{x}: %{z:.3f}<extra></extra>",
            )
        )
        fig2.update_layout(title=f"{sel_league} · final-position distribution")
        _style_fig(fig2, 380)
        fig2.update_yaxes(autorange="reversed")
        render_fig(fig2, key="live_pos_heatmap")

    locations = lsim_league.sort_values("expected_rank", ascending=True).head(5)
    h(
        C.callout(
            "<b>Projected order:</b> "
            + " · ".join(
                f"{int(r.expected_rank) if float(r.expected_rank).is_integer() else r.expected_rank:.1f} {r.team} "
                f"({fmt_pct(r.title_prob)} title, {r.expected_points:.1f} xPts)"
                for r in locations.itertuples()
            )
        )
    )

    st.markdown("##### At-Stake spotlight matches")
    objectives = [o for o in ["title", "top_k", "top_k_alt", "relegation"] if o in set(at_stake["objective"])]
    obj_default = objectives.index("relegation") if sel_league == "SWZ" and "relegation" in objectives else 0
    objective = st.selectbox(
        "Objective", objectives, index=obj_default,
        format_func=lambda o: OBJECTIVE_LABELS.get(o, o.replace("_", " ").title()), key="live_objective",
    )
    sel_at = (
        at_stake.loc[(at_stake["league_code"] == sel_league) & (at_stake["objective"] == objective)]
        .sort_values("leverage", ascending=False)
        .drop_duplicates(subset=["team", "opponent"])
        .reset_index(drop=True)
    )
    if not sel_at.empty:
        h(C.at_stake_cards(sel_at.head(6).to_dict("records"), limit=6))
        view_cols = [
            "match_id", "team", "opponent", "p_objective_unconditional", "p_obj_if_win",
            "p_obj_if_draw", "p_obj_if_loss", "leverage", "leverage_draw_abs",
        ]
        _table(
            sel_at[view_cols].head(20),
            {
                "p_objective_unconditional": "{:.3f}", "p_obj_if_win": "{:.3f}",
                "p_obj_if_draw": "{:.3f}", "p_obj_if_loss": "{:.3f}",
                "leverage": "{:.3f}", "leverage_draw_abs": "{:.3f}",
            },
            height=330,
        )
        h(
            C.callout(
                f"<b>Leverage:</b> max {sel_at['leverage'].iloc[0] * 100:.1f}% for {sel_at['team'].iloc[0]} vs {sel_at['opponent'].iloc[0]} "
                f"(conditional {OBJECTIVE_LABELS.get(objective, objective)} probability: win {sel_at['p_obj_if_win'].iloc[0] * 100:.1f}% · "
                f"draw {sel_at['p_obj_if_draw'].iloc[0] * 100:.1f}% · loss {sel_at['p_obj_if_loss'].iloc[0] * 100:.1f}%)."
            )
        )
    else:
        h(C.callout("No at-stake rows are stored for this league and objective.", amber=True))

    tabs = st.tabs(["Back-validation", "Counterfactual scenarios", "Historical cases"])
    with tabs[0]:
        hist_row = back_overall.loc[back_overall["case_type"] == "historical_at_stake"]
        bt_row = back_overall.loc[back_overall["case_type"] == "backtest_season"]
        b_kpis = [
            {"label": "Historical Brier skill", "value": f"{_num(hist_row['mean_brier_skill_vs_base'].iloc[0]) * 100:.1f}%" if not hist_row.empty else "n/a", "sub": f"{int(hist_row['n_cases'].iloc[0]) if not hist_row.empty else 0} as-of cases · {fmt_int(hist_row['n_objective_rows'].iloc[0]) if not hist_row.empty else 0} league objectives", "tone": "emerald"},
            {"label": "Backtest Brier skill", "value": f"{_num(bt_row['mean_brier_skill_vs_base'].iloc[0]) * 100:.1f}%" if not bt_row.empty else "n/a", "sub": f"{int(bt_row['n_cases'].iloc[0]) if not bt_row.empty else 0} historical seasons", "tone": "cyan"},
            {"label": "Historical mean Brier", "value": f"{_num(hist_row['mean_brier'].iloc[0]):.4f}" if not hist_row.empty else "n/a", "sub": "vs uniform base rate " + (f"{_num(hist_row['mean_brier_uniform_base_rate'].iloc[0]):.4f}" if not hist_row.empty else "n/a"), "tone": "amber"},
            {"label": "Historical cases stored", "value": fmt_int(len(hist.get("cases", []))), "sub": "4 as-of seasons + 2 full-season backtests", "tone": "slate"},
        ]
        h(C.kpi_grid(b_kpis, columns=2))
        fig = px.bar(
            back_by_obj, x="objective", y="mean_brier_skill_vs_base", color="case_type", barmode="group",
            color_discrete_sequence=["#38BDF8", "#10B981"],
            labels={"mean_brier_skill_vs_base": "Brier skill vs uniform base rate", "objective": "", "case_type": ""},
            title="Back-validation skill by objective",
        )
        fig.update_yaxes(tickformat=".0%")
        render_fig(_style_fig(fig, 340), key="live_backval_chart")
        _table(
            back_by_obj,
            {"mean_brier": "{:.4f}", "mean_brier_uniform_base_rate": "{:.4f}", "mean_brier_skill_vs_base": "{:.2%}"},
        )
        if hist.get("definition"):
            h(C.callout(f"<b>Definition:</b> {hist['definition']}"))
    with tabs[1]:
        h(C.callout(f"<b>Seed policy:</b> {cf_summary.get('seed_policy', '')}"))
        cf1, cf2, cf3 = st.columns(3)
        cf_leagues = sorted(cf_eff["league_code"].unique().tolist())
        cf_league = cf1.selectbox(
            "League", cf_leagues, index=cf_leagues.index(sel_league) if sel_league in cf_leagues else 0,
            format_func=_display_league, key="cf_league",
        )
        scenarios = sorted(cf_eff["scenario"].unique().tolist())
        scen = cf2.selectbox("Scenario", scenarios, key="cf_scenario")
        cf_objectives = sorted(cf_eff["objective"].unique().tolist())
        cf_obj = cf3.selectbox(
            "Objective", cf_objectives, format_func=lambda o: OBJECTIVE_LABELS.get(o, o.replace("_", " ").title()), key="cf_objective",
        )
        definitions = cf_summary.get("scenario_definitions", {})
        h(C.callout(f"<b>{scen}:</b> {definitions.get(scen, '')}", amber=True))
        entry = next((x for x in cf_summary.get("leagues", []) if x.get("league_code") == cf_league), {})
        detail = entry.get(scen, {}) if isinstance(entry.get(scen), dict) else {}
        cf_kpis = []
        if scen == "xg_boost_0_2":
            cf_kpis = [
                {"label": "Focal team", "value": str(detail.get("focal_team", "")), "sub": "receives +0.2 expected goals per remaining fixture", "tone": "emerald"},
                {"label": "Title probability before", "value": fmt_pct(detail.get("title_prob_before", 0)), "sub": cf_league, "tone": "slate"},
                {"label": "Title probability after", "value": fmt_pct(detail.get("title_prob_after", 0)), "sub": f"Δ {_num(detail.get('delta_title_prob')) * 100:+.1f} pp", "tone": "cyan"},
            ]
        elif scen == "neutral_venue":
            cf_kpis = [
                {"label": "League γ removed", "value": f"{_num(detail.get('gamma')):.4f}", "sub": "home λ × exp(−γ) for all remaining fixtures", "tone": "amber"},
                {"label": "Mean |Δ title prob|", "value": f"{_num(detail.get('mean_abs_delta_title_prob')) * 100:.3f} pp", "sub": "average absolute shift across teams", "tone": "cyan"},
                {"label": "Largest title drop", "value": f"{_num(detail.get('largest_title_prob_drop')) * 100:+.2f} pp", "sub": cf_league, "tone": "crimson"},
            ]
        elif scen == "promotion_shock":
            cf_kpis = [
                {"label": "Replaced club", "value": str(detail.get("replaced_club", "")), "sub": "synthetic promoted-calibre squad", "tone": "amber"},
                {"label": "Relegation prob before", "value": fmt_pct(detail.get("relegation_prob_before", 0)), "sub": cf_league, "tone": "slate"},
                {"label": "Relegation prob after", "value": fmt_pct(detail.get("promoted_xi_relegation_prob_after", 0)), "sub": f"Δ {_num(detail.get('delta_relegation_prob')) * 100:+.2f} pp", "tone": "cyan"},
            ]
        if cf_kpis:
            h(C.kpi_grid(cf_kpis, columns=3))
        eff = cf_eff.loc[
            (cf_eff["league_code"] == cf_league) & (cf_eff["scenario"] == scen) & (cf_eff["objective"] == cf_obj)
        ].copy()
        eff["abs_delta"] = eff["delta"].abs()
        eff = eff.sort_values("abs_delta", ascending=False)
        top_eff = eff.loc[eff["abs_delta"] > 1e-9].head(12).sort_values("delta")
        if not top_eff.empty:
            fig = px.bar(
                top_eff, x="delta", y="team", orientation="h",
                color="delta", color_continuous_scale=["#F43F5E", "#334155", "#10B981"],
                labels={"delta": "Probability change (after − before)", "team": ""},
                title=f"{scen} · {OBJECTIVE_LABELS.get(cf_obj, cf_obj)} probability shift · {cf_league}",
                hover_data=["prob_before", "prob_after", "focal_team", "replaced_team"],
            )
            fig.update_layout(coloraxis_showscale=False)
            fig.update_xaxes(tickformat=".1%")
            render_fig(_style_fig(fig, 360), key="cf_effect_chart")
        else:
            h(C.callout("No non-zero effects for this scenario/objective/league slice.", amber=True))
        show_cols = ["team", "focal_team", "replaced_team", "prob_before", "prob_after", "delta", "n_sims", "note"]
        _table(
            eff[show_cols].head(20),
            {"prob_before": "{:.3f}", "prob_after": "{:.3f}", "delta": "{:+.3f}"},
            height=330,
        )
        agg_view = cf_agg.loc[cf_agg["scenario"] == scen]
        st.markdown("##### Aggregate scenario effects · all 8 live leagues")
        _table(
            agg_view,
            {"mean_abs_delta": "{:.4f}", "max_abs_delta": "{:.4f}", "mean_delta": "{:+.5f}"},
        )
    with tabs[2]:
        cases = hist.get("cases", [])
        case_rows = [
            {k: v for k, v in c.items() if k != "final_table_top4"} for c in cases
        ]
        _table(pd.DataFrame(case_rows), height=240)
        if cases:
            case_labels = {
                f"{c.get('case_type', '')} · {c.get('league_code', '')} {c.get('season_label', '')} (as of {c.get('as_of_date', '')})": c
                for c in cases
            }
            pick = st.selectbox("Inspect historical case", list(case_labels.keys()), key="hist_case")
            c_sel = case_labels[pick]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Played at as-of", fmt_int(c_sel.get("played_matches", 0)))
            c2.metric("Remaining", fmt_int(c_sel.get("remaining_matches", 0)))
            c3.metric("Teams", fmt_int(c_sel.get("teams", 0)))
            c4.metric("Matchday", fmt_int(c_sel.get("as_of_matchday", 0)))
            top4 = c_sel.get("final_table_top4", [])
            if top4:
                st.markdown("##### Actual final top four")
                _table(pd.DataFrame(top4), {"pts": "{:.0f}", "gd": "{:+.0f}", "gf": "{:.0f}"})
            if c_sel.get("case_type") == "backtest_season":
                h(C.callout("Backtest cases replay the full season from the opening fixture list; historical-at-stake cases start from the stored as-of matchday state."))
        h(
            C.callout(
                f"<b>Back-validation note:</b> mean Brier skill vs the uniform base-rate forecast is "
                f"{_num(hist['backvalidation_overall'][0]['mean_brier_skill_vs_base']) * 100:.1f}% across backtest seasons and "
                f"{_num(hist['backvalidation_overall'][1]['mean_brier_skill_vs_base']) * 100:.1f}% across historical as-of cases."
                if hist.get("backvalidation_overall") else "Back-validation summary unavailable."
            )
        )
    page_footer("Live At-Stake & Season Simulator")


# ---------------------------------------------------------------------------
# Module 5 · Model Arena / Calibration / Explainability Observatory
# ---------------------------------------------------------------------------
def page_arena() -> None:
    arena = load_json("models/arena_summary.json")
    shap_report = load_json("models/shap_report.json")
    lb = load_df("models/arena_leaderboard.parquet").sort_values("rank")
    season_m = load_df("models/arena_season_metrics.parquet")
    reliability = load_df("models/arena_reliability.parquet")
    cal_variants = load_df("models/calibration_variants.parquet")
    conformal = load_df("models/conformal_sets.parquet")
    goals = load_df("models/goal_metrics.parquet")
    dm = load_df("models/dm_tests.parquet")
    shap_g = load_df("models/shap_global.parquet").sort_values("mean_abs_shap", ascending=False)
    feat_imp = load_df("models/feature_importance.parquet").sort_values("gain_share", ascending=False)
    perm_imp = load_df("models/permutation_importance.parquet").sort_values("perm_logloss_increase", ascending=False)

    winner = arena.get("winner_by_rps", "")
    meta_row = lb.loc[lb["model"] == "meta_stack"]
    aps95 = conformal.loc[(conformal["model"] == "meta_stack") & (conformal["method"] == "APS") & (np.isclose(conformal["target_coverage"], 0.95))]
    best_goal = goals.sort_values("mae_goals").iloc[0]
    kpis = [
        {"label": "Arena winner by RPS", "value": winner, "sub": f"calibrated RPS {_num(arena.get('winner_rps')):.5f}", "tone": "emerald"},
        {"label": "Best log-loss · meta_stack", "value": f"{_num(meta_row['logloss'].iloc[0]):.5f}" if not meta_row.empty else "n/a", "sub": f"ECE {_num(meta_row['ece'].iloc[0]):.5f} · accuracy {fmt_pct(meta_row['accuracy'].iloc[0], 2)}" if not meta_row.empty else "", "tone": "cyan"},
        {"label": "Out-of-sample matches", "value": fmt_int(arena["n_oos_matches"]), "sub": f"{arena['n_features']} pre-match features · seasons {arena['oos_years'][0]}–{arena['oos_years'][-1]}", "tone": "amber"},
        {"label": "APS 95% empirical coverage", "value": fmt_pct(aps95["empirical_coverage"].iloc[0], 2) if not aps95.empty else "n/a", "sub": f"avg set size {_num(aps95['avg_set_size'].iloc[0]):.2f} · target 95%" if not aps95.empty else "", "tone": "emerald"},
        {"label": "Goal MAE leader", "value": f"{best_goal['model']} · {_num(best_goal['mae_goals']):.3f}", "sub": f"Poisson deviance {_num(best_goal['poisson_deviance']):.3f}", "tone": "cyan"},
        {"label": "Conformal grids", "value": fmt_int(len(conformal)), "sub": f"{conformal['model'].nunique()} models × 2 methods × 2 coverage levels", "tone": "slate"},
    ]
    h(C.kpi_grid(kpis, columns=3))
    section(
        "Model Arena · Calibration · Explainability",
        "Six forecasters judged walk-forward on 62,130 unseen matches",
        "Burn-in season 2020/21; out-of-sample seasons 2021/22–2025/26 and calendar-year 2021–2025. "
        "All probabilities are pure football 1X2 distributions; lower RPS, log-loss and Brier are better.",
        [f"Winner: {winner}", f"n = {arena['n_oos_matches']:,}", f"{arena['n_features']} features"],
    )

    tabs = st.tabs(["Leaderboard & discrimination", "Calibration & conformal", "Goals & significance", "Explainability"])

    with tabs[0]:
        st.markdown("##### Calibrated leaderboard")
        _table(
            lb[["rank", "model", "n", "rps", "logloss", "brier", "ece", "accuracy", "raw_rps", "raw_logloss", "dir_rps", "dir_ece"]],
            {
                "rps": "{:.5f}", "logloss": "{:.5f}", "brier": "{:.5f}", "ece": "{:.5f}",
                "accuracy": "{:.2%}", "raw_rps": "{:.5f}", "raw_logloss": "{:.5f}",
                "dir_rps": "{:.5f}", "dir_ece": "{:.5f}",
            },
            height=250,
        )
        c1, c2 = st.columns([1.0, 1.12])
        with c1:
            fig = go.Figure()
            fig.add_bar(x=lb["model"], y=lb["raw_rps"], name="Raw", marker_color="#475569")
            fig.add_bar(x=lb["model"], y=lb["rps"], name="Calibrated", marker_color="#10B981")
            fig.add_bar(x=lb["model"], y=lb["dir_rps"], name="Dirichlet", marker_color="#38BDF8")
            fig.update_layout(barmode="group", title="RPS by model · lower is better")
            fig.update_yaxes(range=[0.19, 0.235])
            render_fig(_style_fig(fig, 360), key="arena_lb_rps")
        with c2:
            fig = px.line(
                season_m.sort_values("season_label"), x="season_label", y="rps", color="model", markers=True,
                color_discrete_map=MODEL_COLORS,
                labels={"season_label": "", "rps": "RPS", "model": ""},
                title="Out-of-sample RPS by season cohort",
            )
            render_fig(_style_fig(fig, 360), key="arena_season_rps")
        rel_left, rel_right = st.columns([1.3, 1.0])
        with rel_left:
            fig = go.Figure()
            for model in lb["model"].tolist():
                sub = reliability.loc[reliability["model"] == model].sort_values("mean_confidence")
                if sub.empty:
                    continue
                fig.add_scatter(
                    x=sub["mean_confidence"], y=sub["accuracy"], mode="lines+markers", name=model,
                    line=dict(color=MODEL_COLORS.get(model, "#94A3B8"), width=2),
                    marker=dict(size=5),
                )
            lo, hi = float(reliability["mean_confidence"].min()), float(reliability["mean_confidence"].max())
            fig.add_scatter(x=[lo, hi], y=[lo, hi], mode="lines", name="Perfect calibration", line=dict(color="#E8EEF8", dash="dash", width=1.2))
            fig.update_layout(title="Reliability curves · confidence vs observed accuracy")
            fig.update_xaxes(tickformat=".0%", title="Mean top-class confidence")
            fig.update_yaxes(tickformat=".0%", title="Observed accuracy")
            render_fig(_style_fig(fig, 380), key="arena_reliability")
        with rel_right:
            st.markdown("##### Meta-stack summary")
            if not meta_row.empty:
                m = meta_row.iloc[0]
                h(
                    C.kpi_grid(
                        [
                            {"label": "RPS", "value": f"{m['rps']:.5f}", "sub": f"raw {m['raw_rps']:.5f}", "tone": "emerald"},
                            {"label": "Log-loss", "value": f"{m['logloss']:.5f}", "sub": f"dirichlet {m['dir_rps']:.5f} RPS", "tone": "cyan"},
                            {"label": "ECE", "value": f"{m['ece']:.5f}", "sub": f"equal-width {m['ece_equal_width']:.5f}", "tone": "amber"},
                            {"label": "Brier", "value": f"{m['brier']:.5f}", "sub": f"accuracy {m['accuracy']:.2%}", "tone": "slate"},
                        ],
                        columns=2,
                    )
                )
            h(
                C.callout(
                    f"<b>Scoring rules:</b> calibrated log-loss winner is meta_stack "
                    f"({_num(meta_row['logloss'].iloc[0]):.5f}); RPS winner is {winner} ({_num(arena.get('winner_rps')):.5f}). "
                    f"Dixon-Coles and climatology complete the six-model field; every model is scored on exactly the same {fmt_int(arena['n_oos_matches'])} matches."
                )
            )

    with tabs[1]:
        st.markdown("##### Split-conformal coverage · 6 models × LAC/APS × 90/95%")
        ms_conf = conformal.loc[conformal["model"] == "meta_stack"].sort_values(["method", "target_coverage"])
        h(C.conformal_badges(ms_conf.to_dict("records")))
        c_left, c_right = st.columns([1.0, 1.15])
        with c_left:
            conf_view = conformal.copy()
            conf_view["coverage_gap"] = conf_view["empirical_coverage"] - conf_view["target_coverage"]
            conf_view = conf_view[["model", "method", "target_coverage", "empirical_coverage", "coverage_gap", "avg_set_size", "singleton_share", "n_cal", "n_test"]]
            _table(
                conf_view,
                {"target_coverage": "{:.0%}", "empirical_coverage": "{:.4%}", "coverage_gap": "{:+.3%}", "avg_set_size": "{:.3f}", "singleton_share": "{:.3%}"},
                height=420,
            )
        with c_right:
            fig = px.bar(
                conformal.sort_values(["model", "method", "target_coverage"]),
                x="model", y="empirical_coverage", color="method", facet_col="target_coverage", barmode="group",
                color_discrete_sequence=["#38BDF8", "#10B981"],
                labels={"empirical_coverage": "Empirical coverage", "model": "", "method": "", "target_coverage": "Target"},
                title="Empirical coverage against nominal target",
            )
            fig.update_yaxes(tickformat=".0%", range=[0.85, 1.0])
            render_fig(_style_fig(fig, 420), key="arena_conformal")
        st.markdown("##### Calibration variants · raw / temperature / Dirichlet")
        cv1, cv2 = st.columns([1.0, 1.0])
        with cv1:
            fig = px.bar(
                cal_variants, x="model", y="rps", color="variant", barmode="group",
                color_discrete_sequence=["#475569", "#10B981", "#38BDF8"],
                labels={"rps": "RPS", "model": "", "variant": ""},
                title="RPS by calibration variant",
            )
            fig.update_yaxes(range=[0.2, 0.235])
            render_fig(_style_fig(fig, 330), key="arena_cal_variants")
        with cv2:
            fig = px.bar(
                cal_variants, x="model", y="ece", color="variant", barmode="group",
                color_discrete_sequence=["#475569", "#10B981", "#38BDF8"],
                labels={"ece": "Expected calibration error", "model": "", "variant": ""},
                title="Expected calibration error by variant",
            )
            render_fig(_style_fig(fig, 330, legend=False), key="arena_cal_ece")
        _table(
            cal_variants[["model", "variant", "n", "rps", "logloss", "brier", "ece", "accuracy", "reliability", "resolution"]],
            {"rps": "{:.5f}", "logloss": "{:.5f}", "brier": "{:.5f}", "ece": "{:.5f}", "accuracy": "{:.2%}", "reliability": "{:.5f}", "resolution": "{:.5f}"},
        )
        h(
            C.callout(
                f"<b>Conformal result:</b> meta_stack APS 95% set covers {fmt_pct(aps95['empirical_coverage'].iloc[0], 2) if not aps95.empty else 'n/a'} "
                f"with average set size {_num(aps95['avg_set_size'].iloc[0]):.2f}; 90% APS covers "
                f"{fmt_pct(ms_conf.loc[(ms_conf['method'] == 'APS') & (np.isclose(ms_conf['target_coverage'], 0.9)), 'empirical_coverage'].iloc[0], 2) if not ms_conf.empty else 'n/a'}."
            )
        )

    with tabs[2]:
        st.markdown("##### Goal-model diagnostics")
        goal_cols = ["model", "n", "poisson_deviance", "mae_goals", "mae_home_goals", "mae_away_goals", "mean_lambda_home", "mean_lambda_away", "mean_actual_home", "mean_actual_away"]
        _table(
            goals[goal_cols],
            {"poisson_deviance": "{:.4f}", "mae_goals": "{:.4f}", "mae_home_goals": "{:.4f}", "mae_away_goals": "{:.4f}", "mean_lambda_home": "{:.3f}", "mean_lambda_away": "{:.3f}", "mean_actual_home": "{:.3f}", "mean_actual_away": "{:.3f}"},
            height=190,
        )
        goal_long = goals.melt(
            id_vars=["model"], value_vars=["mean_lambda_home", "mean_actual_home", "mean_lambda_away", "mean_actual_away"],
            var_name="series", value_name="goals",
        )
        fig = px.bar(
            goal_long, x="model", y="goals", color="series", barmode="group",
            color_discrete_sequence=["#10B981", "#065F46", "#38BDF8", "#0369A1"],
            labels={"model": "", "goals": "Goals per match", "series": ""},
            title="Expected vs actual goals · home and away",
        )
        render_fig(_style_fig(fig, 330), key="arena_goal_metrics")
        st.markdown("##### Diebold-Mariano tests · model pairings")
        dm1, dm2 = st.columns([0.6, 0.6])
        dm_variant = dm1.selectbox("Variant", sorted(dm["variant"].unique().tolist()), key="dm_variant")
        sig_only = dm2.checkbox("FDR-significant only", value=False, key="dm_sig_only")
        dm_view = dm.loc[dm["variant"] == dm_variant].copy()
        dm_total = len(dm_view)
        n_sig = int(dm_view["significant_dm_fdr_05"].astype(bool).sum())
        if sig_only:
            dm_view = dm_view.loc[dm_view["significant_dm_fdr_05"].astype(bool)]
        dm_view = dm_view.sort_values("p_value_dm")
        _table(
            dm_view[["model_a", "model_b", "mean_rps_a", "mean_rps_b", "mean_diff_a_minus_b", "dm_stat", "p_value_dm", "q_value_dm_fdr", "significant_dm_fdr_05", "n_matches"]],
            {"mean_rps_a": "{:.5f}", "mean_rps_b": "{:.5f}", "mean_diff_a_minus_b": "{:+.5f}", "dm_stat": "{:+.2f}", "p_value_dm": "{:.2e}", "q_value_dm_fdr": "{:.2e}"},
            height=300,
        )
        h(
            C.callout(
                f"<b>{n_sig} of {dm_total} pairings</b> are FDR-significant at 5% for the "
                f"<b>{dm_variant}</b> variant. Positive mean_diff means model_a had higher RPS (worse) than model_b. "
                "The test compares paired per-match RPS with a Newey-West style variance and Benjamini-Hochberg control."
            )
        )

    with tabs[3]:
        explained = int(_num(shap_report.get("n_explain_rows")))
        train_rows = int(_num(shap_report.get("n_train_rows")))
        e_kpis = [
            {"label": "Explained rows", "value": fmt_int(explained), "sub": f"season context: {shap_report.get('explain_season', 'n/a')}", "tone": "emerald"},
            {"label": "Training rows", "value": fmt_int(train_rows), "sub": "non-overlapping with explained season", "tone": "cyan"},
            {"label": "Features attributed", "value": fmt_int(len(shap_g)), "sub": "global, home, draw and away classes", "tone": "amber"},
            {"label": "Mean |SHAP| all features", "value": f"{_num(shap_report.get('mean_abs_shap_all_features', shap_g['mean_abs_shap'].mean())):.5f}", "sub": f"top feature {shap_g.iloc[0]['feature']} = {shap_g.iloc[0]['mean_abs_shap']:.5f}", "tone": "emerald"},
        ]
        h(C.kpi_grid(e_kpis, columns=2))
        top_shap = shap_g.head(15).sort_values("mean_abs_shap", ascending=True)
        fig = px.bar(
            top_shap, x="mean_abs_shap", y="feature", orientation="h",
            color="mean_abs_shap", color_continuous_scale=["#1E3A4A", "#38BDF8", "#10B981"],
            labels={"mean_abs_shap": "Mean |SHAP|", "feature": ""},
            title="Global SHAP importance · top 15 features",
            hover_data=["mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away"],
        )
        fig.update_layout(coloraxis_showscale=False)
        render_fig(_style_fig(fig, 430), key="arena_shap")
        _table(
            shap_g[["feature", "mean_abs_shap", "mean_abs_shap_home", "mean_abs_shap_draw", "mean_abs_shap_away", "mean_shap_home", "mean_shap_draw", "mean_shap_away"]].head(15),
            {"mean_abs_shap": "{:.5f}", "mean_abs_shap_home": "{:.5f}", "mean_abs_shap_draw": "{:.5f}", "mean_abs_shap_away": "{:.5f}", "mean_shap_home": "{:+.5f}", "mean_shap_draw": "{:+.5f}", "mean_shap_away": "{:+.5f}"},
        )
        imp_left, imp_right = st.columns(2)
        with imp_left:
            top_gain = feat_imp.head(15).sort_values("gain_share", ascending=True)
            fig = px.bar(
                top_gain, x="gain_share", y="feature", orientation="h",
                color="gain_share", color_continuous_scale=["#1E3A4A", "#F59E0B", "#F43F5E"],
                labels={"gain_share": "Gain share", "feature": ""},
                title="Tree gain importance · top 15",
            )
            fig.update_layout(coloraxis_showscale=False)
            fig.update_xaxes(tickformat=".1%")
            render_fig(_style_fig(fig, 390), key="arena_feat_gain")
        with imp_right:
            top_perm = perm_imp.head(15).sort_values("perm_logloss_increase", ascending=True)
            fig = px.bar(
                top_perm, x="perm_logloss_increase", y="feature", orientation="h",
                color="perm_logloss_increase", color_continuous_scale=["#1E3A4A", "#38BDF8", "#10B981"],
                labels={"perm_logloss_increase": "Permutation log-loss increase", "feature": ""},
                title="Permutation importance · top 15",
            )
            fig.update_layout(coloraxis_showscale=False)
            render_fig(_style_fig(fig, 390), key="arena_perm")
        h(
            C.callout(
                f"<b>Explainability status:</b> {shap_report.get('status', 'n/a')} · trained on {train_rows:,} rows, "
                f"explained {explained:,} out-of-training rows ({shap_report.get('explain_season', '')}); "
                f"top global driver is {shap_g.iloc[0]['feature']} (mean |SHAP| {shap_g.iloc[0]['mean_abs_shap']:.5f})."
            )
        )
    page_footer("Model Arena / Calibration / Explainability Observatory")


# ---------------------------------------------------------------------------
# Module 6 · 5-Study Causal Sports Science Lab
# ---------------------------------------------------------------------------
def _forest_fig(df: pd.DataFrame, label_col: str, coef_col: str, lo_col: str, hi_col: str, title: str, x_title: str, color_col: str | None = None) -> go.Figure:
    data = df.dropna(subset=[coef_col, lo_col, hi_col]).copy()
    data["_err_minus"] = data[coef_col] - data[lo_col]
    data["_err_plus"] = data[hi_col] - data[coef_col]
    fig = go.Figure()
    colors = ACCENTS
    if color_col and color_col in data.columns:
        groups = list(data[color_col].astype(str).unique())
        for i, grp in enumerate(groups):
            sub = data.loc[data[color_col].astype(str) == grp]
            fig.add_scatter(
                x=sub[coef_col], y=sub[label_col].astype(str), mode="markers",
                name=str(grp), marker=dict(color=colors[i % len(colors)], size=8),
                error_x=dict(type="data", symmetric=False, array=sub["_err_plus"], arrayminus=sub["_err_minus"], color=colors[i % len(colors)], thickness=1.5),
                hovertemplate="%{y}<br>%{x:.4f}<extra></extra>",
            )
    else:
        fig.add_scatter(
            x=data[coef_col], y=data[label_col].astype(str), mode="markers",
            marker=dict(color="#10B981", size=8),
            error_x=dict(type="data", symmetric=False, array=data["_err_plus"], arrayminus=data["_err_minus"], color="#94A3B8", thickness=1.5),
            hovertemplate="%{y}<br>%{x:.4f}<extra></extra>",
        )
    fig.add_vline(x=0, line_dash="dash", line_color="#F43F5E", opacity=0.8)
    fig.update_layout(title=title)
    fig.update_xaxes(title=x_title)
    return _style_fig(fig, 360)


def page_research() -> None:
    ha = load_json("research/home_advantage_summary.json")
    covid = load_json("research/covid_summary.json")
    rules = load_json("research/rules_summary.json")
    referee = load_json("research/referee_lab_summary.json")
    promo = load_json("research/promotion_summary.json")
    ha_season = load_df("research/home_advantage_season.parquet").sort_values("season_start_year")
    ha_league = load_df("research/home_advantage_league_trends.parquet")
    ha_trends = load_df("research/home_advantage_trends.parquet")
    covid_forest = load_df("research/covid_forest.parquet")
    var_did = load_df("research/var_adoption_did.parquet")
    var_es = load_df("research/var_event_study.parquet")
    five_did = load_df("research/five_subs_did.parquet")
    five_es = load_df("research/five_subs_event_study.parquet")
    refs = load_df("research/referee_lab_referees.parquet")
    refs["referee"] = refs["referee"].map(mask_forbidden_terms)
    promo_es = load_df("research/promotion_event_study.parquet").sort_values("event_time")
    promo_tier = load_df("research/promotion_event_study_by_tier.parquet")
    promo_target = load_df("research/promotion_by_target_league.parquet").sort_values("n_promotions", ascending=False)

    section(
        "Causal Sports Science Lab",
        "Five studies on how context, rules and institutions shape football",
        "Large-sample observational and quasi-experimental analyses over the full reconciled archive: "
        "31 years of home advantage, the COVID-19 shock, VAR and five-substitution reforms, referee card bias and promotion shocks.",
        [f"{len(ha_season)} seasons", f"{ha['n_leagues']} leagues", "5 studies", "294,720 study matches"],
    )

    tabs = st.tabs(["01 · Home advantage", "02 · COVID-19", "03 · VAR & five subs", "04 · Referee lab", "05 · Promotion shock"])

    with tabs[0]:
        h(
            C.discovery_card(
                1, "Home advantage over 31 years",
                f"{ha['season_home_goal_advantage_trend']['coef']:+.4f} goals per season · p = {ha['season_home_goal_advantage_trend']['p_value']:.1e}",
                f"32 seasons, {ha['n_matches']:,} matches, {ha['n_leagues']} leagues. First-10 mean home-goal advantage {ha['first10_mean_home_goal_advantage']:.3f} vs last-10 {ha['last10_mean_home_goal_advantage']:.3f}; peak {ha['peak_home_goal_advantage']['season']} ({ha['peak_home_goal_advantage']['value']:.3f}), trough {ha['trough_home_goal_advantage']['season']} ({ha['trough_home_goal_advantage']['value']:.3f}).",
                "emerald",
            )
        )
        ha_kpis = [
            {"label": "Study matches", "value": fmt_int(ha["n_matches"]), "sub": f"{ha['n_seasons']} seasons · {ha['n_leagues']} leagues", "tone": "slate"},
            {"label": "Season trend", "value": f"{ha['season_home_goal_advantage_trend']['coef']:+.4f} goals/season", "sub": f"p = {ha['season_home_goal_advantage_trend']['p_value']:.1e}", "tone": "emerald"},
            {"label": "Match fixed-effects trend", "value": f"{ha['match_fe_trend_home_gd']['coef']:+.4f}", "sub": f"p = {ha['match_fe_trend_home_gd']['p_value']:.1e}", "tone": "cyan"},
            {"label": "League meta-analysis", "value": f"{ha['league_slope_meta']['pooled']:+.4f} / decade", "sub": f"I² = {ha['league_slope_meta']['I2_percent']:.1f}% · CI [{ha['league_slope_meta']['ci_low']:+.4f}, {ha['league_slope_meta']['ci_high']:+.4f}]", "tone": "amber"},
            {"label": "Leagues declining", "value": f"{ha['n_leagues_negative_slope']}/{ha['n_leagues']}", "sub": f"{ha['n_leagues_trend_sig_fdr_05']} FDR-significant at 5%", "tone": "emerald"},
            {"label": "Post-COVID match FE", "value": f"{ha['match_fe_post_covid_home_gd']['coef']:+.4f}", "sub": f"p = {ha['match_fe_post_covid_home_gd']['p_value']:.3f}", "tone": "crimson"},
        ]
        h(C.kpi_grid(ha_kpis, columns=3))
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_scatter(
            x=ha_season["season_start_year"], y=ha_season["home_goal_advantage"], name="Home goal advantage",
            mode="lines+markers", line=dict(color="#10B981", width=2.5), marker=dict(size=5),
        )
        fig.add_scatter(
            x=ha_season["season_start_year"], y=ha_season["home_pts_share"], name="Home points share",
            mode="lines", line=dict(color="#F59E0B", width=1.8, dash="dot"), secondary_y=True,
        )
        fig.add_vline(x=2020, line_dash="dash", line_color="#F43F5E", opacity=0.6, annotation_text="COVID-19", annotation_font_color="#F43F5E")
        fig.update_yaxes(title_text="Home goal advantage (goals/match)", secondary_y=False)
        fig.update_yaxes(title_text="Home points share", secondary_y=True, showgrid=False)
        render_fig(_style_fig(fig, 390, title="Home advantage by season · 1995/96 → 2026/27"), key="research_ha_season")
        c1, c2 = st.columns([1.05, 1.0])
        with c1:
            league_view = ha_league.sort_values("slope_per_decade", ascending=True)
            fig2 = px.bar(
                league_view, x="slope_per_decade", y="league_code", orientation="h",
                color="sig_fdr_05", color_discrete_map={True: "#10B981", False: "#475569"},
                hover_data=["country", "tier", "mean_home_goal_advantage", "p_value", "q_value_fdr"],
                labels={"slope_per_decade": "Slope per decade", "league_code": "", "sig_fdr_05": "FDR sig."},
                title="League home-advantage slopes per decade",
            )
            render_fig(_style_fig(fig2, 520), key="research_ha_league")
        with c2:
            st.markdown("##### Seasonal regression coefficients")
            _table(
                ha_trends[["outcome", "level", "term", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs"]],
                {"coef": "{:+.5f}", "std_err": "{:.5f}", "t": "{:+.2f}", "p_value": "{:.2e}", "ci_low": "{:+.5f}", "ci_high": "{:+.5f}"},
                height=430,
            )
        h(C.callout(f"<b>Caveats:</b> {ha.get('caveats', '')}", amber=True))

    with tabs[1]:
        pg = covid["pooled_goals"]
        phw = covid["pooled_home_win"]
        pps = covid["pooled_home_pts_share"]
        h(
            C.discovery_card(
                2, "COVID-19 and home advantage",
                f"{pg['pooled']:+.3f} home goals per match (95% CI [{pg['ci_low']:+.3f}, {pg['ci_high']:+.3f}])",
                f"Random-effects meta-analysis across {covid['n_leagues']} leagues, {covid['n_matches_exposed']:,} exposed vs {covid['n_matches_baseline']:,} baseline matches. "
                f"Home-win share moved {phw['pooled']:+.4f} and home points share {pps['pooled']:+.4f}; {covid['n_leagues_negative_goal_effect']}/{covid['n_leagues']} leagues had a negative point estimate.",
                "cyan",
            )
        )
        sen = covid.get("sensitivity_excluding_ended_early", {}).get("pooled", {})
        c_kpis = [
            {"label": "Pooled goals effect", "value": f"{pg['pooled']:+.3f}", "sub": f"p = {pg['p_value']:.1e} · I² = {pg['I2_percent']:.1f}%", "tone": "cyan"},
            {"label": "Pooled home-win shift", "value": f"{phw['pooled']:+.4f}", "sub": f"95% CI [{phw['ci_low']:+.4f}, {phw['ci_high']:+.4f}]", "tone": "emerald"},
            {"label": "Pooled points-share shift", "value": f"{pps['pooled']:+.4f}", "sub": f"p = {pps['p_value']:.1e}", "tone": "amber"},
            {"label": "Matches analysed", "value": f"{covid['n_matches_exposed']:,} exposed", "sub": f"vs {covid['n_matches_baseline']:,} baseline matches", "tone": "slate"},
            {"label": "Leagues with negative goals effect", "value": f"{covid['n_leagues_negative_goal_effect']}/{covid['n_leagues']}", "sub": f"Heterogeneity I² = {pg['I2_percent']:.1f}%", "tone": "cyan"},
            {"label": "Sensitivity · excluding early-ended", "value": f"{_num(sen.get('pooled')):+.3f}" if sen else "n/a", "sub": f"k = {sen.get('k', 'n/a')} · I² = {_num(sen.get('I2_percent')):.1f}%" if sen else "", "tone": "slate"},
        ]
        h(C.kpi_grid(c_kpis, columns=3))
        forest_sorted = covid_forest.sort_values("effect_goals_per_match", ascending=True).copy()
        forest_sorted["_minus"] = forest_sorted["effect_goals_per_match"] - forest_sorted["ci_low"]
        forest_sorted["_plus"] = forest_sorted["ci_high"] - forest_sorted["effect_goals_per_match"]
        forest_sorted["kind"] = np.where(forest_sorted["ci_high"] < 0, "CI below zero", "CI spans zero")
        fig = go.Figure()
        for grp, color in (("CI below zero", "#10B981"), ("CI spans zero", "#94A3B8")):
            sub = forest_sorted.loc[forest_sorted["kind"] == grp]
            if sub.empty:
                continue
            fig.add_scatter(
                x=sub["effect_goals_per_match"], y=sub["league_code"], mode="markers", name=grp,
                marker=dict(color=color, size=7),
                error_x=dict(type="data", symmetric=False, array=sub["_plus"], arrayminus=sub["_minus"], color=color, thickness=1.4),
                customdata=np.stack([sub["league_name"], sub["ci_low"], sub["ci_high"]], axis=-1),
                hovertemplate="%{y} · %{customdata[0]}<br>effect %{x:.3f} [%{customdata[1]:.3f}, %{customdata[2]:.3f}]<extra></extra>",
            )
        fig.add_vline(x=pg["pooled"], line_dash="dash", line_color="#F59E0B", annotation_text=f"Pooled {pg['pooled']:+.3f}", annotation_font_color="#F59E0B")
        fig.add_vline(x=0, line_color="#F43F5E", opacity=0.5)
        fig.update_layout(title="COVID-19 effect on home-goal advantage by league · random-effects forest")
        fig.update_xaxes(title="Difference in home-goal advantage (goals per match)")
        render_fig(_style_fig(fig, 720), key="research_covid_forest")
        st.markdown("##### League-level estimates")
        _table(
            forest_sorted[["league_code", "league_name", "country", "ended_early", "n_baseline", "n_exposed", "baseline_home_goal_adv", "exposed_home_goal_adv", "effect_goals_per_match", "se_goals", "ci_low", "ci_high", "p_value"]].sort_values("effect_goals_per_match"),
            {"baseline_home_goal_adv": "{:.3f}", "exposed_home_goal_adv": "{:.3f}", "effect_goals_per_match": "{:+.3f}", "se_goals": "{:.3f}", "ci_low": "{:+.3f}", "ci_high": "{:+.3f}", "p_value": "{:.3e}"},
            height=340,
        )
        h(C.callout(f"<b>Caveats:</b> {covid.get('caveats', '')}", amber=True))

    with tabs[2]:
        fk = rules["five_subs_results"]
        vres = rules["var_results"]
        h(
            C.discovery_card(
                3, "VAR and five substitutions",
                f"Five-subs yellow cards {fk['yellow_total']['coef']:+.3f} (p = {fk['yellow_total']['p_value']:.1e})",
                f"VAR adoption DID over {rules['var_sample_matches']:,} matches: goals {vres['goals_total']['coef']:+.4f} (p = {vres['goals_total']['p_value']:.3f}), "
                f"home fouls differential {vres['home_fouls_diff']['coef']:+.3f} (p = {vres['home_fouls_diff']['p_value']:.1e}). "
                f"Five-subs DID over {rules['five_subs_sample_matches']:,} matches: goals {fk['goals_total']['coef']:+.4f} (p = {fk['goals_total']['p_value']:.3f}); {rules['five_subs_n_estimable_outcomes']} of 7 outcomes estimable.",
                "amber",
            )
        )
        r_kpis = [
            {"label": "VAR sample", "value": fmt_int(rules["var_sample_matches"]), "sub": f"seasons {rules['var_sample_seasons'][0]}–{rules['var_sample_seasons'][1]} · 5 treated leagues", "tone": "slate"},
            {"label": "VAR goals effect", "value": f"{vres['goals_total']['coef']:+.4f}", "sub": f"p = {vres['goals_total']['p_value']:.3f}", "tone": "cyan"},
            {"label": "VAR home-fouls differential", "value": f"{vres['home_fouls_diff']['coef']:+.3f}", "sub": f"p = {vres['home_fouls_diff']['p_value']:.1e}", "tone": "amber"},
            {"label": "Five-subs sample", "value": fmt_int(rules["five_subs_sample_matches"]), "sub": f"seasons {rules['five_subs_sample_seasons'][0]}–{rules['five_subs_sample_seasons'][1]} · 21 rich leagues", "tone": "slate"},
            {"label": "Five-subs yellow cards", "value": f"{fk['yellow_total']['coef']:+.3f}", "sub": f"p = {fk['yellow_total']['p_value']:.1e}", "tone": "emerald"},
            {"label": "Five-subs goals", "value": f"{fk['goals_total']['coef']:+.4f}", "sub": f"p = {fk['goals_total']['p_value']:.3f}", "tone": "cyan"},
        ]
        h(C.kpi_grid(r_kpis, columns=3))
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### VAR adoption · difference-in-differences")
            vfig = _forest_fig(var_did, "outcome", "coef", "ci_low", "ci_high", "VAR DiD coefficients with 95% CI", "Change in outcome (treated vs control)", None)
            render_fig(vfig, key="research_var_did")
            _table(
                var_did[["outcome", "coef", "std_err", "t", "p_value", "ci_low", "ci_high", "n_obs", "n_leagues_treated", "n_leagues_control"]],
                {"coef": "{:+.4f}", "std_err": "{:.4f}", "t": "{:+.2f}", "p_value": "{:.4f}", "ci_low": "{:+.4f}", "ci_high": "{:+.4f}"},
            )
        with c2:
            st.markdown("##### Five substitutions · difference-in-differences")
            five_est = five_did.loc[five_did["estimable"].astype(bool)].copy()
            ffig = _forest_fig(five_est, "outcome", "coef", "ci_low", "ci_high", "Five-subs DiD coefficients with 95% CI", "Change in outcome (rich vs other leagues)", None)
            render_fig(ffig, key="research_five_did")
            _table(
                five_did[["outcome", "coef", "std_err", "p_value", "ci_low", "ci_high", "n_obs", "estimable", "reason"]],
                {"coef": "{:+.4f}", "std_err": "{:.4f}", "p_value": "{:.4f}", "ci_low": "{:+.4f}", "ci_high": "{:+.4f}"},
            )
        st.markdown("##### Event-study dynamics")
        ev1, ev2 = st.columns(2)
        with ev1:
            var_outcomes = sorted(var_es["outcome"].unique().tolist())
            v_out = st.selectbox("VAR event-study outcome", var_outcomes, key="research_var_outcome")
            ves = var_es.loc[var_es["outcome"] == v_out].copy()
            ves["_minus"] = ves["coef"] - ves["ci_low"]
            ves["_plus"] = ves["ci_high"] - ves["coef"]
            vfig2 = go.Figure(
                go.Scatter(
                    x=ves["event_label"], y=ves["coef"], mode="lines+markers", name=v_out,
                    line=dict(color="#38BDF8", width=2), marker=dict(size=7),
                    error_y=dict(type="data", symmetric=False, array=ves["_plus"], arrayminus=ves["_minus"], color="#94A3B8", thickness=1.4),
                )
            )
            vfig2.add_hline(y=0, line_dash="dash", line_color="#F43F5E")
            vfig2.update_layout(title=f"VAR event study · {v_out}", showlegend=False)
            vfig2.update_xaxes(title="Event time relative to adoption")
            vfig2.update_yaxes(title="Coefficient vs omitted pre-year")
            render_fig(_style_fig(vfig2, 330), key="research_var_es")
        with ev2:
            five_outcomes = sorted(five_es["outcome"].unique().tolist())
            f_out = st.selectbox("Five-subs event-study outcome", five_outcomes, key="research_five_outcome")
            fes = five_es.loc[five_es["outcome"] == f_out].copy()
            fes["_minus"] = fes["coef"] - fes["ci_low"]
            fes["_plus"] = fes["ci_high"] - fes["coef"]
            ffig2 = go.Figure(
                go.Scatter(
                    x=fes["event_label"], y=fes["coef"], mode="lines+markers", name=f_out,
                    line=dict(color="#F59E0B", width=2), marker=dict(size=7),
                    error_y=dict(type="data", symmetric=False, array=fes["_plus"], arrayminus=fes["_minus"], color="#94A3B8", thickness=1.4),
                )
            )
            ffig2.add_hline(y=0, line_dash="dash", line_color="#F43F5E")
            ffig2.update_layout(title=f"Five-subs event study · {f_out}", showlegend=False)
            ffig2.update_xaxes(title="Event time relative to 2020/21")
            ffig2.update_yaxes(title="Coefficient vs omitted pre-year")
            render_fig(_style_fig(ffig2, 330), key="research_five_es")
        h(C.callout(f"<b>Caveats:</b> {rules.get('caveats', '')}", amber=True))

    with tabs[3]:
        vc = referee["variance_components"]
        egs = referee["england_vs_scotland"]
        wls = referee["home_win_on_eb_card_bias_wls"]
        h(
            C.discovery_card(
                4, "Referee lab",
                f"Empirical-Bayes card bias p95−p05 = {referee['p95_minus_p05_eb_card_diff']:.3f}",
                f"{referee['n_referees_analysed']} of {referee['n_referees_total']} referees analysed over {referee['n_matches']:,} British matches (≥{referee['min_matches']} matches). "
                f"ICC = {vc['icc']:.4f}, EB sd = {referee['sd_referee_eb_card_diff']:.4f}; home-win rate slope on EB card bias = {wls['slope']:+.4f} (p = {wls['p_value']:.1e}).",
                "crimson",
            )
        )
        r_kpis = [
            {"label": "Matches analysed", "value": fmt_int(referee["n_matches"]), "sub": "British leagues · E0–E3, EC, SC0–SC3", "tone": "slate"},
            {"label": "Referees analysed", "value": f"{referee['n_referees_analysed']}", "sub": f"of {referee['n_referees_total']} in archive (min {referee['min_matches']} matches)", "tone": "emerald"},
            {"label": "Grand mean card diff", "value": f"{referee['grand_mean_card_diff']:+.3f}", "sub": "home cards minus away cards per match", "tone": "cyan"},
            {"label": "ICC", "value": f"{vc['icc']:.4f}", "sub": f"between-referee variance {vc['sigma2_between_referee']:.4f} vs within {vc['sigma2_within_referee']:.3f}", "tone": "amber"},
            {"label": "England vs Scotland", "value": f"{egs['mean_eb_england']:+.3f} vs {egs['mean_eb_scotland']:+.3f}", "sub": f"Welch t = {egs['welch_t']:.2f} · p = {egs['p_value']:.3f}", "tone": "crimson"},
            {"label": "Home-win slope on EB bias", "value": f"{wls['slope']:+.4f}", "sub": f"WLS p = {wls['p_value']:.1e}", "tone": "emerald"},
        ]
        h(C.kpi_grid(r_kpis, columns=3))
        rc1, rc2 = st.columns([1.15, 1.0])
        with rc1:
            fig = px.scatter(
                refs, x="eb_card_diff", y="mean_home_win", size="n_matches", color="referee_country",
                hover_name="referee", hover_data=["primary_league", "n_matches", "mean_card_diff", "shrinkage_reliability"],
                color_discrete_sequence=["#10B981", "#38BDF8", "#F59E0B", "#A78BFA"],
                labels={"eb_card_diff": "Empirical-Bayes card differential", "mean_home_win": "Mean home win rate", "referee_country": ""},
                title="Referee card bias vs home win rate · bubble size = matches",
            )
            fig.add_vline(x=referee["grand_mean_card_diff"], line_dash="dash", line_color="#94A3B8", opacity=0.7)
            fig.update_xaxes(tickformat=".2f")
            fig.update_yaxes(tickformat=".0%")
            render_fig(_style_fig(fig, 430), key="research_ref_scatter")
        with rc2:
            fig2 = px.histogram(
                refs, x="eb_card_diff", color="referee_country", nbins=26, opacity=0.72,
                color_discrete_sequence=["#10B981", "#38BDF8", "#F59E0B", "#A78BFA"],
                labels={"eb_card_diff": "Empirical-Bayes card differential", "referee_country": ""},
                title="Shrunk referee card-bias distribution",
            )
            render_fig(_style_fig(fig2, 430), key="research_ref_hist")
        t1, t2 = st.columns(2)
        top_bias = pd.DataFrame(referee.get("top10_most_home_biased", []))
        least_bias = pd.DataFrame(referee.get("top10_least_home_biased", []))
        with t1:
            st.markdown("##### Most home-biased referees · empirical Bayes")
            if not top_bias.empty:
                _table(top_bias[["referee", "primary_league", "referee_country", "n_matches", "mean_card_diff", "eb_card_diff", "shrinkage_reliability", "mean_home_win"]], {"mean_card_diff": "{:+.3f}", "eb_card_diff": "{:+.3f}", "shrinkage_reliability": "{:.2f}", "mean_home_win": "{:.1%}"}, height=330)
        with t2:
            st.markdown("##### Least home-biased referees · empirical Bayes")
            if not least_bias.empty:
                _table(least_bias[["referee", "primary_league", "referee_country", "n_matches", "mean_card_diff", "eb_card_diff", "shrinkage_reliability", "mean_home_win"]], {"mean_card_diff": "{:+.3f}", "eb_card_diff": "{:+.3f}", "shrinkage_reliability": "{:.2f}", "mean_home_win": "{:.1%}"}, height=330)
        _table(
            refs.sort_values("eb_card_diff")[["referee", "primary_league", "referee_country", "n_matches", "mean_card_diff", "eb_card_diff", "se_card_diff", "shrinkage_reliability", "mean_home_win"]].head(30),
            {"mean_card_diff": "{:+.3f}", "eb_card_diff": "{:+.3f}", "se_card_diff": "{:.3f}", "shrinkage_reliability": "{:.2f}", "mean_home_win": "{:.1%}"},
            height=330,
        )
        h(C.callout(f"<b>Caveats:</b> {referee.get('caveats', '')}", amber=True))

    with tabs[4]:
        pr = promo["pre_to_first_paired"]
        surv = promo["survival"]
        h(
            C.discovery_card(
                5, "Promotion shock",
                f"{pr['mean_ppg_drop']:+.3f} points per game drop in first promoted season",
                f"{promo['n_promotion_events']} promotion events across {len(promo.get('pyramids', []))} national pyramids. "
                f"Paired t = {pr['t_ppg_drop']:.1f}; {surv['share_still_in_promoted_league_year1']:.1%} stay in the promoted tier at year 1, "
                f"{surv['share_relegated_within_3_seasons']:.1%} are relegated within three seasons and {surv['share_promoted_again_within_3_seasons_tier_gt1']:.1%} are promoted again.",
                "cyan",
            )
        )
        p_kpis = [
            {"label": "Promotion events", "value": fmt_int(promo["n_promotion_events"]), "sub": "England, Scotland, Germany, Italy, Spain, France", "tone": "slate"},
            {"label": "Paired PPG drop", "value": f"{pr['mean_ppg_drop']:+.3f}", "sub": f"t = {pr['t_ppg_drop']:.1f} · p < 1e-300", "tone": "cyan"},
            {"label": "Still in promoted tier · year 1", "value": f"{surv['share_still_in_promoted_league_year1']:.1%}", "sub": f"{surv['n_events_observed_at_plus1']} events observed at +1", "tone": "emerald"},
            {"label": "Relegated within 3 seasons", "value": f"{surv['share_relegated_within_3_seasons']:.1%}", "sub": f"of {surv['n_events_observed_late_window']} late-window events", "tone": "amber"},
            {"label": "Promoted again within 3 seasons", "value": f"{surv['share_promoted_again_within_3_seasons_tier_gt1']:.1%}", "sub": "return to a higher tier than the promoted division", "tone": "cyan"},
            {"label": "Leavers dropping down a tier", "value": f"{surv['share_of_leavers_dropping_down_a_tier']:.1%}", "sub": "among year-1 leavers", "tone": "crimson"},
        ]
        h(C.kpi_grid(p_kpis, columns=3))
        pc1, pc2 = st.columns(2)
        with pc1:
            fig = go.Figure(
                go.Scatter(
                    x=promo_es["event_time"], y=promo_es["mean_ppg_vs_league"], mode="lines+markers",
                    line=dict(color="#38BDF8", width=2.4), marker=dict(size=7),
                    error_y=dict(type="data", array=1.96 * promo_es["se_ppg_vs_league"], color="#94A3B8", thickness=1.4),
                    customdata=np.stack([promo_es["n_events"], promo_es["mean_ppg"]], axis=-1),
                    hovertemplate="Event %{x}<br>PPG vs league %{y:+.3f}<br>mean PPG %{customdata[1]:.3f} · n=%{customdata[0]}<extra></extra>",
                )
            )
            fig.add_hline(y=0, line_dash="dash", line_color="#F43F5E")
            fig.update_layout(title="Promotion event study · points per game relative to league average")
            fig.update_xaxes(title="Seasons relative to promotion", dtick=1)
            fig.update_yaxes(title="PPG vs league average")
            render_fig(_style_fig(fig, 350), key="research_promo_es")
        with pc2:
            tier_pivot = promo_tier.sort_values(["promoted_tier", "event_time"])
            fig2 = px.line(
                tier_pivot, x="event_time", y="mean_ppg_vs_league", color="promoted_tier", markers=True,
                color_discrete_sequence=ACCENTS,
                labels={"event_time": "Seasons relative to promotion", "mean_ppg_vs_league": "PPG vs league average", "promoted_tier": "Promoted tier"},
                title="Promotion trajectory by promoted tier",
            )
            fig2.add_hline(y=0, line_dash="dash", line_color="#F43F5E")
            fig2.update_xaxes(dtick=1)
            render_fig(_style_fig(fig2, 350), key="research_promo_tier")
        p1, p2 = st.columns([1.0, 1.15])
        with p1:
            st.markdown("##### Paired pre/post comparison")
            pair_df = pd.DataFrame([{"metric": k, "value": v} for k, v in pr.items()])
            _table(pair_df, {"value": "{:.4f}"})
            st.markdown("##### Survival summary")
            surv_df = pd.DataFrame([{"metric": k, "value": v} for k, v in surv.items()])
            _table(surv_df, {"value": "{:.4f}"})
        with p2:
            st.markdown("##### Promotions by target league")
            _table(
                promo_target[["promoted_league_code", "promoted_tier", "n_promotions", "mean_ppg", "mean_ppg_vs_league", "share_same_league"]],
                {"mean_ppg": "{:.3f}", "mean_ppg_vs_league": "{:+.3f}", "share_same_league": "{:.1%}"},
                height=330,
            )
            st.markdown("##### Event-study table")
            _table(
                promo_es[["event_time", "n_events", "n_team_seasons", "mean_ppg", "mean_ppg_vs_league", "mean_gd_vs_league", "share_same_league", "se_ppg_vs_league"]],
                {"mean_ppg": "{:.3f}", "mean_ppg_vs_league": "{:+.3f}", "mean_gd_vs_league": "{:+.3f}", "share_same_league": "{:.1%}", "se_ppg_vs_league": "{:.4f}"},
            )
        h(C.callout(f"<b>Caveats:</b> {promo.get('caveats', '')}", amber=True))
    page_footer("5-Study Causal Sports Science Lab")


# ---------------------------------------------------------------------------
# Module 7 · Data Forensics / Pure-Football Audit Vault
# ---------------------------------------------------------------------------
def page_audit_vault() -> None:
    dq = load_json("silver/data_quality_report.json")
    fm = load_json("audit/forensic_remediation_report.json")
    guard = load_json("features/leakage_guard_report.json")
    handoff = load_json("handoff_manifest.json")
    run_manifest = load_json("run_manifest.json")
    quarantined = load_df("audit/quarantined_matches.parquet")
    reconciliation = load_df("silver/reconciliation.parquet")
    ingest_audit = load_df("bronze/ingest_audit.parquet")
    teams = load_df("silver/teams.parquet")
    lineage = load_df("silver/team_season_lineage.parquet", columns=["team_id", "season_label", "league_code"])

    section(
        "Data Forensics · Pure-Football Audit Vault",
        "Every number is traceable to a reconciled source workbook",
        "From 47 Excel workbooks and 672 sheets to a 296,196-row Silver archive, with explicit quarantine, deterministic repairs, "
        "entity resolution, a leak-free feature firewall and an automated terminology audit.",
        ["47 workbooks", "672 sheets", "38 leagues", "0 terminology hits"],
    )
    kpis = [
        {"label": "Workbooks / sheets", "value": f"{fm['n_files']} / {fm['n_sheets']}", "sub": f"{fm['n_empty_sheets_skipped']} empty sheets skipped", "tone": "slate"},
        {"label": "Excel rows read", "value": fmt_int(dq["rows"]["excel_rows_read"]), "sub": f"{fmt_int(dq['rows']['blank_trailing_rows_dropped'])} blank trailing rows dropped", "tone": "cyan"},
        {"label": "Clean Silver rows", "value": fmt_int(dq["rows"]["silver_clean_rows"]), "sub": f"{fmt_int(dq['rows']['raw_match_rows'])} raw match rows − {fmt_int(dq['rows']['quarantined'])} quarantined", "tone": "emerald"},
        {"label": "Quarantined matches", "value": fmt_int(dq["rows"]["quarantined"]), "sub": "held out with explicit reasons", "tone": "crimson"},
        {"label": "Canonical clubs", "value": fmt_int(fm["entity_resolution"]["unique_team_ids"]), "sub": f"{fmt_int(fm['entity_resolution']['team_names_changed'])} team names canonicalised", "tone": "emerald"},
        {"label": "Canonical referees", "value": fmt_int(fm["entity_resolution"]["unique_referee_names"]), "sub": f"{fmt_int(fm['entity_resolution']['referee_names_changed'])} referee names canonicalised", "tone": "amber"},
        {"label": "Deterministic repairs", "value": fmt_int(fm["repairs"]["stat_repaired_rows"]), "sub": f"stat rows repaired · {fm['repairs']['htr_mismatches_recomputed']} HTR mismatch recomputed · {fm['repairs']['ftr_mismatches_found']} FTR mismatches", "tone": "amber"},
        {"label": "Team-season lineage", "value": fmt_int(len(lineage)), "sub": f"{fmt_int(len(teams))} canonical clubs · {len(dq['flags']['partial_season_leagues'])} partial-season leagues", "tone": "slate"},
    ]
    h(C.kpi_grid(kpis, columns=4))

    checks = [
        {"label": k.replace("_", " ").title(), "passed": bool(v), "evidence": f"forensic audit check · {fmt_int(dq['rows']['silver_clean_rows'])} clean rows"}
        for k, v in fm.get("checks", {}).items()
    ]
    if checks:
        h(C.check_grid(checks))

    st.markdown("#### Quarantine ledger")
    h(C.callout(f"<b>Quarantine policy:</b> matches missing both a final score and a full-time result are excluded from Silver and retained here for traceability. {len(quarantined)} quarantined matches.", amber=True))
    h(C.quarantine_grid(quarantined.to_dict("records")))
    q_view = quarantined[["match_id", "league_code", "season_label", "date", "home_team", "away_team", "quarantine_reason"]].copy()
    q_view["date"] = q_view["date"].astype(str).str.slice(0, 10)
    _table(q_view)

    rep_left, rep_right = st.columns([1.1, 1.0])
    with rep_left:
        st.markdown("#### Repairs ledger")
        repairs = fm.get("repairs", {})
        h(
            C.chip_row(
                [
                    f"stat_repaired_rows = {repairs.get('stat_repaired_rows', 0)}",
                    f"htr_mismatches_recomputed = {repairs.get('htr_mismatches_recomputed', 0)}",
                    f"ftr_mismatches_found = {repairs.get('ftr_mismatches_found', 0)}",
                ]
            )
        )
        repair_seasons = pd.DataFrame(repairs.get("stat_repaired_by_season", []))
        if not repair_seasons.empty:
            _table(repair_seasons, height=220)
        h(C.callout(f"<b>Stat repair rule:</b> {repairs.get('stat_repair_rule', '')}"))
        htr_rows = pd.DataFrame(repairs.get("htr_mismatch_fixtures", []))
        if not htr_rows.empty:
            _table(htr_rows)
    with rep_right:
        st.markdown("#### Entity resolution")
        ent = fm.get("entity_resolution", {})
        ent_df = pd.DataFrame([{"metric": k.replace("_", " ").title(), "value": v} for k, v in ent.items()])
        _table(ent_df)
        flags = dq.get("flags", {})
        flag_rows = [
            {"Flag": "Partial 2026/27 season rows", "Count": fmt_int(flags.get("partial_season_rows", 0)), "Leagues": ", ".join(flags.get("partial_season_leagues", []))},
            {"Flag": "Playoff match rows", "Count": fmt_int(flags.get("playoff_match_rows", 0)), "Leagues": ", ".join(flags.get("playoff_leagues", []))},
        ]
        _table(pd.DataFrame(flag_rows))
        h(
            C.callout(
                f"<b>Coverage:</b> {dq['coverage']['n_leagues']} leagues across {dq['coverage']['n_continents']} continents; "
                f"European seasons {dq['coverage']['euro_seasons'][0]}–{dq['coverage']['euro_seasons'][1]} ({dq['coverage']['euro_n_seasons']} seasons) "
                f"plus extra seasons {', '.join(dq['coverage']['extra_seasons'])}."
            )
        )

    st.markdown("#### Reconciliation by league")
    rec_cols = [
        "league_code", "league_name", "country", "continent", "source", "n_seasons", "first_season", "last_season",
        "excel_rows_read", "blank_rows_dropped", "raw_rows", "quarantined", "clean_rows", "n_teams",
        "partial_season_rows", "playoff_rows", "referee_rows", "full_stats_rows",
    ]
    fig = px.bar(
        reconciliation.sort_values("clean_rows", ascending=False),
        x="league_code", y="clean_rows", color="continent", color_discrete_map=CONTINENT_COLORS,
        hover_data=["league_name", "country", "raw_rows", "quarantined", "n_teams"],
        labels={"clean_rows": "Clean Silver matches", "league_code": "", "continent": ""},
        title="Clean Silver matches by league · coloured by continent",
    )
    render_fig(_style_fig(fig, 340), key="audit_reconciliation_chart")
    _table(
        reconciliation[rec_cols].sort_values("clean_rows", ascending=False),
        height=390,
    )
    rec_totals = {
        "excel_rows_read": int(reconciliation["excel_rows_read"].sum()),
        "blank_rows_dropped": int(reconciliation["blank_rows_dropped"].sum()),
        "raw_rows": int(reconciliation["raw_rows"].sum()),
        "quarantined": int(reconciliation["quarantined"].sum()),
        "clean_rows": int(reconciliation["clean_rows"].sum()),
    }
    h(
        C.callout(
            f"<b>Reconciliation identity:</b> {rec_totals['excel_rows_read']:,} Excel rows read − {rec_totals['blank_rows_dropped']:,} blank trailing rows "
            f"= {rec_totals['raw_rows']:,} raw match rows; − {rec_totals['quarantined']} quarantined = {rec_totals['clean_rows']:,} clean Silver rows. "
            f"Matches Silver archive total: <b>{'PASS' if rec_totals['clean_rows'] == int(dq['rows']['silver_clean_rows']) else 'FAIL'}</b>."
        )
    )
    status_counts = ingest_audit.groupby("status").size().to_dict()
    engine_counts = ingest_audit.groupby("engine").size().to_dict()
    h(
        C.callout(
            f"<b>Bronze ingest audit:</b> {len(ingest_audit):,} file×sheet records · statuses "
            + ", ".join(f"{k}={v}" for k, v in status_counts.items())
            + " · engines "
            + ", ".join(f"{k}={v}" for k, v in engine_counts.items())
            + f" · columns dropped in {int((ingest_audit['n_columns_dropped'] > 0).sum()):,} sheets."
        )
    )

    st.markdown("#### Leakage firewall · five pre-match guards")
    gl = guard
    guard_checks = [
        {
            "label": "Temporal strict guard",
            "passed": bool(gl["temporal_guard"]["passed"]),
            "evidence": f"home_last_after_or_equal_match = {gl['temporal_guard']['home_last_after_or_equal_match']}, away = {gl['temporal_guard']['away_last_after_or_equal_match']} on {gl['temporal_guard']['n_rows']:,} rows; rule: {gl['temporal_guard']['rule']}",
        },
        {
            "label": "Self-row invariance",
            "passed": bool(gl["self_row_invariance"]["passed"]),
            "evidence": f"{gl['self_row_invariance']['match_id']}: self-row max diff = {gl['self_row_invariance']['self_row_max_abs_diff']:.1e}; subsequent rows max diff = {gl['self_row_invariance']['subsequent_rows_max_abs_diff']:.4f}",
        },
        {
            "label": "Future perturbation",
            "passed": bool(gl["future_perturbation"]["passed"]),
            "evidence": f"cutoff {gl['future_perturbation']['cutoff_date']}: past max diff = {gl['future_perturbation']['past_rows_max_abs_diff']:.1e}; future perturbed max diff = {gl['future_perturbation']['future_rows_max_abs_diff']:.3f}",
        },
        {
            "label": "Forbidden feature scan",
            "passed": bool(gl["forbidden_feature_scan"]["passed"]),
            "evidence": f"{gl['forbidden_feature_scan']['n_checked']} features checked · hits = {gl['forbidden_feature_scan']['hits']}",
        },
        {
            "label": "Target shuffle canary",
            "passed": bool(gl["target_shuffle_canary"]["passed"]),
            "evidence": f"aligned RPS {gl['target_shuffle_canary']['aligned_rps']:.5f} vs shuffled {gl['target_shuffle_canary']['shuffled_rps']:.5f}; log-loss {gl['target_shuffle_canary']['aligned_logloss']:.5f} vs {gl['target_shuffle_canary']['shuffled_logloss']:.5f}; uniform RPS {gl['target_shuffle_canary']['uniform_rps']:.5f}",
        },
    ]
    h(C.check_grid(guard_checks))

    st.markdown("#### Pure-football schema & terminology audit")
    scanner = handoff.get("terminology_scan", {})
    schema_kpis = [
        {"label": "Silver whitelist", "value": f"{len(SILVER_COLUMNS)} columns", "sub": "strict contract enforced on Silver", "tone": "emerald"},
        {"label": "Allowed derived prefixes", "value": f"{len(ALLOWED_DERIVED_PREFIXES)} prefixes", "sub": "Gold / Features column naming policy", "tone": "cyan"},
        {"label": "Terminology audit", "value": f"{scanner.get('n_files_scanned', 0)} files scanned", "sub": f"zero-hit result = {scanner.get('n_hits', 0)} hits", "tone": "emerald"},
        {"label": "Handoff artifacts", "value": fmt_int(handoff.get("counts", {}).get("n_artifacts", 0)), "sub": f"{handoff.get('counts', {}).get('n_required_artifacts', 0)} required · {handoff.get('counts', {}).get('n_missing_required', 0)} missing", "tone": "amber"},
    ]
    h(C.kpi_grid(schema_kpis, columns=4))
    h(C.chip_row([str(c) for c in SILVER_COLUMNS]))
    h(C.chip_row([f"{p}*" if not str(p).endswith("*") else str(p) for p in ALLOWED_DERIVED_PREFIXES]))
    h(C.callout(f"<b>Terminology scan:</b> {scanner.get('n_files_scanned', 0)} repository files scanned across app, assets, tests, reports and artifacts; <b>{scanner.get('n_hits', 0)} hits</b>. All interfaces stay strictly pure-football."))

    st.markdown("#### Pipeline phases & handoff")
    phase_rows = []
    for name, rec in run_manifest.get("phases", {}).items():
        if isinstance(rec, dict):
            summary = rec.get("summary", {})
            summary_text = ", ".join(list(summary.keys())[:5]) if isinstance(summary, dict) else str(summary)[:120]
            phase_rows.append({
                "phase": name,
                "completed_at": rec.get("completed_at", ""),
                "signature": str(rec.get("signature", ""))[:16],
                "summary_keys": summary_text,
            })
    if phase_rows:
        _table(pd.DataFrame(phase_rows), height=260)
    ho_checks = [
        {"label": k.replace("_", " ").title(), "passed": bool(v), "evidence": f"handoff check · {k}"}
        for k, v in handoff.get("checks", {}).items()
    ]
    h(C.check_grid(ho_checks))
    endpoints = handoff.get("interfaces", {}).get("api", {}).get("endpoints", [])
    if endpoints:
        st.markdown("##### API surface")
        h(C.chip_row(endpoints))
    repro = handoff.get("reproduce", {})
    if repro:
        h(C.callout("<b>Reproduce:</b> " + " · ".join(f"<code>{k}</code>: {v}" for k, v in repro.items())))

    st.markdown("#### Research report & 300-DPI figures")
    report_path = CFG.report("PITCHATLAS_RESEARCH_REPORT.md")
    report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    report_meta = handoff.get("report", {})
    r_left, r_right = st.columns([1.0, 1.0])
    with r_left:
        h(
            C.callout(
                f"<b>PITCHATLAS_RESEARCH_REPORT.md</b> · {fmt_int(len(report_text.encode('utf-8')))} bytes · "
                f"{report_text.count(chr(10)) + 1:,} lines · {fmt_int(handoff.get('counts', {}).get('n_figures', 0))} figures at 300 DPI"
                + (f" · sha256 {str(report_meta.get('sha256', ''))[:16]}…" if isinstance(report_meta, dict) and report_meta.get("sha256") else "")
            )
        )
        if report_text:
            st.download_button(
                "Download PITCHATLAS_RESEARCH_REPORT.md",
                data=report_text,
                file_name="PITCHATLAS_RESEARCH_REPORT.md",
                mime="text/markdown",
                key="report_download",
            )
    with r_right:
        mpath = CFG.report("figures_manifest.json")
        if mpath.exists():
            fm_json = json.loads(mpath.read_text(encoding="utf-8"))
            fig_list = fm_json.get("figures", [])
            h(C.chip_row([f"{x.get('file', '')} · {x.get('dpi', '')} DPI" for x in fig_list[:5]]))
            st.markdown(f"**Figures manifest:** {len(fig_list)} figures · generated {fm_json.get('generated_at', '')}")
    fm_path = CFG.report("figures_manifest.json")
    if fm_path.exists():
        fm_json = json.loads(fm_path.read_text(encoding="utf-8"))
        figures = fm_json.get("figures", [])
        for i in range(0, len(figures), 2):
            gcols = st.columns(2)
            for j, fig_rec in enumerate(figures[i:i + 2]):
                p = CFG.report("figures", Path(str(fig_rec.get("file", ""))).name)
                with gcols[j]:
                    if p.exists():
                        st.image(str(p), caption=f"{i + j + 1:02d} · {fig_rec.get('title', fig_rec.get('file', ''))} · {fig_rec.get('dpi', 300)} DPI", width="stretch")
                    else:
                        h(C.callout(f"Missing figure: {fig_rec.get('file', '')}", amber=True))
    if report_text:
        with st.expander("Preview research report markdown"):
            st.markdown(report_text)
    page_footer("Data Forensics / Pure-Football Audit Vault")


# ---------------------------------------------------------------------------
# Navigation & entry point
# ---------------------------------------------------------------------------
NAV_PAGES = {
    "Global Command Center": page_command_center,
    "Club Deep-Dive & 31-Year Trajectory": page_club_lab,
    "Match Digital Twin / What-If": page_match_twin,
    "Live At-Stake & Season Simulator": page_live_twin,
    "Model Arena & Explainability": page_arena,
    "5-Study Causal Sports Science": page_research,
    "Data Forensics & Audit Vault": page_audit_vault,
}


def main() -> None:
    st.html(f"<style>{CSS_TEXT}</style>")
    with st.sidebar:
        h(C.brand_sidebar(CFG.project.version))
        page = st.radio("Module", list(NAV_PAGES.keys()), label_visibility="collapsed", key="pa_nav")
        h(
            C.sidebar_note(
                "Read-only artifact cockpit",
                "Every KPI, chart and table loads from <code>artifacts/</code> and <code>reports/</code>. "
                "No fitting, training or external requests happen at view time.",
            )
        )
        h(
            C.sidebar_note(
                "Pure-football guarantee",
                "Zero prohibited terminology in code, schemas, interfaces or reports; automated audit result is shown in the Audit Vault.",
            )
        )
        h(C.sidebar_note("Modules", "7 analytical surfaces · editorial dark system"))
    NAV_PAGES[page]()
    h(
        '<div class="pa-page-footer">'
        'PitchAtlas · pure-football probabilistic digital twin · all numbers read from precomputed artifacts'
        '</div>'
    )


if __name__ == "__main__":
    main()