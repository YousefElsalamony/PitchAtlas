"""Pure HTML/CSS cockpit components for PitchAtlas.

Every helper returns a self-contained HTML fragment styled by
``app/assets/styles.css``.  Components never compute forecasts or read
artifacts themselves: callers pass values loaded from the precomputed
Parquet/JSON artifacts under ``artifacts/``.
"""

from __future__ import annotations

import math
from html import escape
from typing import Any, Iterable, Sequence

TONES: dict[str, str] = {
    "emerald": "#10B981",
    "amber": "#F59E0B",
    "cyan": "#38BDF8",
    "crimson": "#F43F5E",
    "slate": "#94A3B8",
}

TONE_CLASSES = {k: f"pa-tone-{k}" for k in TONES}

OBJECTIVE_LABELS: dict[str, str] = {
    "title": "Title",
    "top_k": "Top-k",
    "top_k_alt": "Top-k alt",
    "relegation": "Relegation",
}


def _esc(value: Any) -> str:
    return escape(str(value), quote=True)


def _clean_text(value: Any, default: str = "") -> str:
    """Coerce optional/NaN artifact values to a safe display string."""
    if value is None:
        return default
    if isinstance(value, float) and math.isnan(value):
        return default
    text = str(value)
    return default if text in {"", "nan", "None", "<NA>"} else text


def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _pct(value: Any, digits: int = 1) -> str:
    v = _num(value)
    return f"{v * 100:.{digits}f}%"


def _frac(value: Any, digits: int = 1) -> str:
    v = _num(value)
    return f"{v:.{digits}f}"


def pill(text: Any, tone: str = "slate", plain: bool = False) -> str:
    tone = tone if tone in TONES else "slate"
    cls = "pa-pill" + (" plain" if plain else "")
    return f'<span class="{cls} pa-pill-{tone}">{_esc(text)}</span>'


def section_header(kicker: str, title: str, subtitle: str | None = None, meta_html: str = "") -> str:
    sub = f'<p class="pa-section-sub">{subtitle}</p>' if subtitle else ""
    meta = f'<div class="pa-section-meta">{meta_html}</div>' if meta_html else ""
    return (
        '<div class="pa-section-head"><div>'
        f'<div class="pa-section-kicker">{_esc(kicker)}</div>'
        f'<h2 class="pa-section-title">{_esc(title)}</h2>{sub}'
        f"</div>{meta}</div>"
    )


def brand_sidebar(version: str = "1.0.0") -> str:
    return (
        '<div class="pa-brand">'
        '<div class="pa-brand-mark"><span class="pa-brand-dot"></span>PitchAtlas</div>'
        f'<div class="pa-brand-sub">Editorial Quant Cockpit · v{_esc(version)}</div>'
        "</div>"
    )


def sidebar_note(title: str, body: str) -> str:
    return f'<div class="pa-sidebar-card"><b>{_esc(title)}</b><br>{body}</div>'


def kpi_card(item: dict[str, Any], index: int = 0) -> str:
    tone = item.get("tone", "emerald")
    if tone not in TONES:
        tone = "emerald"
    label = _esc(item.get("label", ""))
    value = _esc(item.get("value", "—"))
    sub = item.get("sub")
    sub_html = f'<span class="pa-kpi-sub">{_esc(sub)}</span>' if sub else ""
    return (
        f'<article class="pa-kpi {TONE_CLASSES[tone]}" style="--pa-i:{index}">'
        f'<span class="pa-kpi-label">{label}</span>'
        f'<span class="pa-kpi-value">{value}</span>{sub_html}'
        "</article>"
    )


def kpi_grid(items: Sequence[dict[str, Any]], columns: int = 4) -> str:
    cols = max(1, min(int(columns), 6))
    cards = "".join(kpi_card(item, i) for i, item in enumerate(items))
    return f'<div class="pa-kpi-grid" style="--pa-cols:{cols}">{cards}</div>'


def telemetry_hero(
    kicker: str,
    title_html: str,
    subtitle: str,
    stats: Sequence[dict[str, Any]],
    badge_html: str = "",
    ticker: Sequence[dict[str, Any]] | None = None,
) -> str:
    """Animated telemetry hero with real artifact headline metrics."""
    stat_html = []
    for i, stat in enumerate(stats):
        stat_html.append(
            f'<div class="pa-hero-stat" style="--pa-i:{i}">'
            f'<span class="pa-hero-stat-label">{_esc(stat.get("label", ""))}</span>'
            f'<span class="pa-hero-stat-value">{_esc(stat.get("value", "—"))}</span>'
            f'<span class="pa-hero-stat-sub">{_esc(stat.get("sub", ""))}</span>'
            "</div>"
        )
    ticker_html = ""
    if ticker:
        items = []
        for t in ticker:
            items.append(
                '<span class="pa-ticker-item">'
                f'<span class="pa-ticker-code">{_esc(t.get("code", ""))}</span>'
                f'{_esc(t.get("label", ""))}'
                f'<span class="pa-ticker-prob">{_esc(t.get("prob", ""))}</span>'
                "</span>"
            )
        ticker_html = f'<div class="pa-ticker">{"".join(items)}</div>'
    return (
        '<section class="pa-hero">'
        '<div class="pa-hero-scan"></div>'
        f'<div class="pa-hero-top"><span class="pa-hero-kicker">{_esc(kicker)}</span>{badge_html}</div>'
        f'<h1 class="pa-hero-title">{title_html}</h1>'
        f'<p class="pa-hero-sub">{subtitle}</p>'
        f'<div class="pa-hero-stats">{"".join(stat_html)}</div>'
        f"{ticker_html}</section>"
    )


def probability_gauges(
    p_home: float,
    p_draw: float,
    p_away: float,
    home_team: str = "Home",
    away_team: str = "Away",
    title: str = "1X2 probability",
    subtitle: str = "",
) -> str:
    probs = [(p_home, "1 · Home", home_team, "emerald"), (p_draw, "X · Draw", "Draw", "amber"), (p_away, "2 · Away", away_team, "cyan")]
    items = []
    for prob, label, team, tone in probs:
        value = _num(prob)
        clamped = max(0.0, min(1.0, value))
        color = TONES[tone]
        aria = f"{label} {team}: {value * 100:.1f}%"
        items.append(
            f'<div class="pa-gauge-item" role="img" aria-label="{_esc(aria)}">'
            f'<div class="pa-ring" style="--pa-p:{clamped * 100:.3f};--pa-ring-color:{color}">'
            f'<span class="pa-ring-value">{value * 100:.1f}%</span></div>'
            f'<span class="pa-ring-label">{_esc(label)}</span>'
            f'<span class="pa-ring-team">{_esc(team)}</span>'
            "</div>"
        )
    sub_html = f'<span class="pa-heatmap-sub">{_esc(subtitle)}</span>' if subtitle else ""
    return (
        '<div class="pa-gauge-card">'
        f'<div class="pa-gauge-head"><span class="pa-gauge-title">{_esc(title)}</span>{sub_html}</div>'
        f'<div class="pa-gauges">{"".join(items)}</div>'
        "</div>"
    )


def xg_gauges(
    home_team: str,
    home_xg: float,
    away_team: str,
    away_xg: float,
    max_value: float | None = None,
    title: str = "Expected goals · Dixon-Coles λ",
) -> str:
    hx = max(0.0, _num(home_xg))
    ax = max(0.0, _num(away_xg))
    ceiling = _num(max_value) if max_value is not None else max(3.0, math.ceil(max(hx, ax) * 1.25 * 2) / 2)
    ceiling = max(ceiling, 0.1)
    rows = []
    for team, value, tone in ((home_team, hx, "emerald"), (away_team, ax, "cyan")):
        width = max(0.0, min(100.0, value / ceiling * 100.0))
        rows.append(
            '<div class="pa-xg-row">'
            f'<span class="pa-xg-label">{_esc(team)}</span>'
            f'<div class="pa-xg-track"><div class="pa-xg-fill" style="--pa-w:{width:.2f}%;--pa-accent:{TONES[tone]}"></div></div>'
            f'<span class="pa-xg-val">{value:.2f}</span>'
            "</div>"
        )
    return (
        '<div class="pa-gauge-card">'
        f'<div class="pa-gauge-head"><span class="pa-gauge-title">{_esc(title)}</span>'
        f'<span class="pa-heatmap-sub">scale 0–{ceiling:.1f}</span></div>'
        f'{"".join(rows)}'
        '<div class="pa-xg-foot"><span>Expected goals per fixture</span>'
        f'<span class="pa-mono">total {hx + ax:.2f} xG</span></div>'
        "</div>"
    )


def conformal_badge(
    method: str,
    target_coverage: float,
    empirical_coverage: float,
    avg_set_size: float,
    n_test: int | None = None,
) -> str:
    target = _num(target_coverage)
    empirical = _num(empirical_coverage)
    dev = (empirical - target) * 100.0
    warn = abs(dev) > 2.0
    cls = "pa-conformal-badge" + (" warn" if warn else "")
    label = f"{int(round(target * 100))}%"
    detail = f"empirical {empirical * 100:.2f}% · set size {_num(avg_set_size):.2f}"
    if n_test is not None:
        detail += f" · n={int(n_test):,}"
    return (
        f'<div class="{cls}" role="status" title="Split-conformal coverage check">'
        '<span class="pa-conformal-shield">COV</span>'
        '<span class="pa-conformal-main">'
        f'<span class="pa-conformal-title">Conformal {_esc(method.upper())} · {label}</span>'
        f'<span class="pa-conformal-detail">{_esc(detail)}</span>'
        "</span></div>"
    )


def conformal_badges(rows: Iterable[dict[str, Any]]) -> str:
    cards = []
    for row in rows:
        n_test = row.get("n_test")
        cards.append(
            conformal_badge(
                str(row.get("method", "")),
                row.get("target_coverage", 0.0),
                row.get("empirical_coverage", 0.0),
                row.get("avg_set_size", 0.0),
                int(n_test) if n_test is not None else None,
            )
        )
    return f'<div class="pa-badge-strip">{"".join(cards)}</div>'


def scoreline_heatmap(
    matrix: Sequence[Sequence[float]],
    home_team: str,
    away_team: str,
    top_cell: tuple[int, int] | None = None,
    max_goals: int = 5,
) -> str:
    """Render the exact 0–5 × 0–5 scoreline probability matrix."""
    side = max_goals + 1
    vals = [[_num(matrix[i][j]) for j in range(side)] for i in range(side)]
    flat = [v for row in vals for v in row]
    peak = max(flat) if flat else 0.0
    grid_mass = sum(flat)
    if top_cell is None:
        best = (0, 0)
        best_v = -1.0
        for i in range(side):
            for j in range(side):
                if vals[i][j] > best_v:
                    best_v = vals[i][j]
                    best = (i, j)
        top_cell = best
    cells = []
    for i in range(side):
        cells.append(f'<div class="pa-heat-row">{i}</div>')
        for j in range(side):
            p = vals[i][j]
            alpha = 0.06 + 0.82 * ((p / peak) ** 0.65 if peak > 0 else 0.0)
            kind = "draw" if i == j else ("away" if j > i else "home")
            is_top = (i, j) == top_cell
            cls = f"pa-heat-cell {kind}" + (" top" if is_top else "")
            shown = f"{p * 100:.1f}" if p * 100 >= 0.05 else "<0.1"
            tip = f"P({i}-{j}) = {p:.6f}"
            cells.append(
                f'<div class="{cls}" style="--pa-a:{alpha:.3f}" title="{tip}" '
                f'data-home="{i}" data-away="{j}" data-prob="{p:.8f}">{shown}</div>'
            )
    col_headers = "".join(f'<div class="pa-heat-col">{j}</div>' for j in range(side))
    top_prob = vals[top_cell[0]][top_cell[1]]
    summary = (
        '<div class="pa-heat-summary">'
        f'{pill(f"Most likely {top_cell[0]}–{top_cell[1]} · {top_prob * 100:.1f}%", "amber")}'
        f'{pill(f"Grid mass {grid_mass * 100:.2f}%", "emerald")}'
        f'{pill(f"Matrix entries {side * side}", "slate")}'
        "</div>"
    )
    return (
        '<div class="pa-heatmap-panel">'
        '<div class="pa-heatmap-head">'
        f'<span class="pa-heatmap-title">{_esc(home_team)} vs {_esc(away_team)}</span>'
        '<span class="pa-heatmap-sub">exact scoreline probability · % per cell</span>'
        "</div>"
        '<div class="pa-heatmap" role="grid" aria-label="Scoreline probability heatmap 0 to 5 goals">'
        f'<div class="pa-heat-axis-corner">H↓ A→</div>{col_headers}'
        f'{"".join(cells)}'
        "</div>"
        '<div class="pa-heat-axes"><span>Home goals (rows)</span><span>Away goals (columns)</span></div>'
        '<div class="pa-heat-legend"><span>low</span><span class="pa-heat-gradient"></span><span>high</span></div>'
        f"{summary}</div>"
    )


def at_stake_card(row: dict[str, Any], rank: int | None = None) -> str:
    team = _esc(row.get("team", ""))
    opponent = _esc(row.get("opponent", ""))
    objective = str(row.get("objective", ""))
    obj_label = OBJECTIVE_LABELS.get(objective, objective.replace("_", " ").title())
    league = _esc(row.get("league_code", ""))
    lev = _num(row.get("leverage", 0.0))
    p_win = _num(row.get("p_obj_if_win", 0.0))
    p_draw = _num(row.get("p_obj_if_draw", 0.0))
    p_loss = _num(row.get("p_obj_if_loss", 0.0))
    p_base = _num(row.get("p_objective_unconditional", 0.0))
    rank_html = f'<span class="pa-stake-rank">Spotlight #{rank}</span>' if rank else '<span class="pa-stake-rank">At-Stake</span>'
    bars = []
    for label, prob, cls in (("Win", p_win, ""), ("Draw", p_draw, "draw"), ("Loss", p_loss, "loss")):
        width = max(0.0, min(100.0, prob * 100.0))
        bars.append(
            '<div class="pa-stake-bar-row">'
            f"<span>{label}</span>"
            f'<div class="pa-stake-track"><div class="pa-stake-fill {cls}" style="--pa-w:{width:.1f}%"></div></div>'
            f"<span>{prob * 100:.1f}%</span>"
            "</div>"
        )
    return (
        f'<article class="pa-stake-card" data-objective="{_esc(objective)}" data-leverage="{lev:.6f}">'
        f'<div class="pa-stake-top">{rank_html}{pill(league, "cyan")}</div>'
        f'<h3 class="pa-stake-fixture">{team} <span style="color:var(--pa-muted)">vs</span> {opponent}</h3>'
        f'<div class="pa-stake-sub">{_esc(obj_label)} objective · conditional on match result</div>'
        '<div class="pa-stake-leverage">'
        f'<span class="pa-stake-leverage-value">{lev * 100:.1f}%</span>'
        '<span class="pa-stake-leverage-label">leverage<br>|P|win − P|loss|</span>'
        "</div>"
        f'<div class="pa-stake-bars">{"".join(bars)}</div>'
        '<div class="pa-stake-foot">'
        f'<span>Baseline P({_esc(obj_label.lower())}) {p_base * 100:.1f}%</span>'
        f'<span class="pa-mono">{_esc(row.get("season_label", ""))}</span>'
        "</div></article>"
    )


def at_stake_cards(rows: Sequence[dict[str, Any]], limit: int = 6) -> str:
    cards = [at_stake_card(dict(r), rank=i + 1) for i, r in enumerate(list(rows)[:limit])]
    return f'<div class="pa-stake-grid">{"".join(cards)}</div>'


def _mini_bar(label: str, value: float, norm: float, display: str, tone: str = "emerald") -> str:
    width = max(0.0, min(100.0, norm * 100.0))
    color = TONES.get(tone, TONES["emerald"])
    return (
        '<div class="pa-mini-bar-row">'
        f'<span class="pa-mini-bar-label">{_esc(label)}</span>'
        f'<div class="pa-mini-bar-track"><div class="pa-mini-bar-fill" style="--pa-w:{width:.1f}%;background:linear-gradient(90deg,{color},#38BDF8)"></div></div>'
        f'<span class="pa-mini-bar-val">{_esc(display)}</span>'
        "</div>"
    )


def club_power_card(row: dict[str, Any]) -> str:
    rank = _esc(_clean_text(row.get("world_rank", row.get("rank")), "—"))
    name = _esc(_clean_text(row.get("team_name", row.get("team"))))
    country = _esc(_clean_text(row.get("country")))
    league = _esc(_clean_text(row.get("last_league")))
    elo = _num(row.get("elo", 0.0))
    glicko = _num(row.get("glicko", 0.0))
    pi = _num(row.get("pi_overall_post", 0.0))
    sigma = _num(row.get("elo_sigma", 0.0))
    net = _num(row.get("golo_net", 0.0))
    n_matches = int(_num(row.get("n_matches", 0)))
    elo_norm = (elo - 1400.0) / 600.0 if elo else 0.0
    glicko_norm = (glicko - 1400.0) / 650.0 if glicko else 0.0
    bars = (
        _mini_bar("Elo", elo, elo_norm, f"{elo:.1f}", "emerald")
        + _mini_bar("Glicko", glicko, glicko_norm, f"{glicko:.1f}", "cyan")
        + _mini_bar("Pi", pi, max(0.0, min(1.0, pi)), f"{pi:.3f}", "amber")
    )
    return (
        '<article class="pa-club-card">'
        f'<div class="pa-club-top"><span class="pa-rank">#{_esc(rank)}</span>'
        f'{pill(country or "Global", "slate")}</div>'
        f'<h3 class="pa-club-name">{name}</h3>'
        f'<div class="pa-club-meta">Last league {league or "—"} · {n_matches:,} matches rated</div>'
        '<div class="pa-club-elo">'
        f'<span class="pa-club-elo-value">{elo:.1f}</span>'
        '<span class="pa-club-elo-label">global Elo</span>'
        "</div>"
        f"{bars}"
        '<div class="pa-club-diagnostics">'
        f'<div><span class="pa-diag-label">Elo σ</span><span class="pa-diag-value">{sigma:.1f}</span></div>'
        f'<div><span class="pa-diag-label">Golo net</span><span class="pa-diag-value">{net:+.3f}</span></div>'
        f'<div><span class="pa-diag-label">Matches</span><span class="pa-diag-value">{n_matches:,}</span></div>'
        "</div></article>"
    )


def club_card_grid(rows: Sequence[dict[str, Any]], cls: str = "three") -> str:
    cards = "".join(club_power_card(dict(r)) for r in rows)
    return f'<div class="pa-card-grid {cls}">{cards}</div>'


def discovery_card(index: int, title: str, headline: str, detail: str, tone: str = "emerald") -> str:
    tone = tone if tone in TONES else "emerald"
    return (
        f'<article class="pa-discovery {TONE_CLASSES[tone]}">'
        f'<span class="pa-discovery-index">{index:02d}</span>'
        f'<h3 class="pa-discovery-title">{_esc(title)}</h3>'
        f'<div class="pa-discovery-headline">{_esc(headline)}</div>'
        f'<p class="pa-discovery-detail">{_esc(detail)}</p>'
        "</article>"
    )


def discovery_grid(items: Sequence[dict[str, Any]]) -> str:
    cards = []
    for i, item in enumerate(items, start=1):
        cards.append(
            discovery_card(
                i,
                str(item.get("title", "")),
                str(item.get("headline", "")),
                str(item.get("detail", "")),
                str(item.get("tone", "emerald")),
            )
        )
    return f'<div class="pa-discovery-grid">{"".join(cards)}</div>'


def pipeline_strip(steps: Sequence[dict[str, Any]]) -> str:
    html = []
    for step in steps:
        html.append(
            '<div class="pa-pipeline-step">'
            f'<span class="pa-pipeline-label">{_esc(step.get("label", ""))}</span>'
            f'<span class="pa-pipeline-value">{_esc(step.get("value", ""))}</span>'
            "</div>"
        )
    return f'<div class="pa-pipeline">{"".join(html)}</div>'


def check_grid(checks: Sequence[dict[str, Any]]) -> str:
    cards = []
    for item in checks:
        passed = bool(item.get("passed", False))
        cls = "pass" if passed else "fail"
        status = pill("PASS" if passed else "FAIL", "emerald" if passed else "crimson")
        cards.append(
            f'<div class="pa-check {cls}">'
            f'<div class="pa-check-label"><span>{_esc(item.get("label", ""))}</span>{status}</div>'
            f'<div class="pa-check-evidence">{item.get("evidence", "")}</div>'
            "</div>"
        )
    return f'<div class="pa-check-grid">{"".join(cards)}</div>'


def quarantine_grid(rows: Sequence[dict[str, Any]]) -> str:
    cards = []
    for r in rows:
        date = str(r.get("date", ""))[:10]
        cards.append(
            '<div class="pa-quarantine">'
            f'<div class="pa-quarantine-title">{_esc(r.get("home_team", ""))} vs {_esc(r.get("away_team", ""))}</div>'
            '<div class="pa-quarantine-meta">'
            f'{_esc(r.get("match_id", ""))}<br>'
            f'{_esc(r.get("league_code", ""))} · {_esc(r.get("season_label", ""))} · {_esc(date)}<br>'
            f'{_esc(r.get("quarantine_reason", ""))}'
            "</div></div>"
        )
    return f'<div class="pa-quarantine-grid">{"".join(cards)}</div>'


def chip_row(items: Iterable[Any]) -> str:
    chips = "".join(f'<span class="pa-chip">{_esc(item)}</span>' for item in items)
    return f'<div class="pa-chip-row">{chips}</div>'


def callout(body_html: str, amber: bool = False) -> str:
    cls = "pa-callout amber" if amber else "pa-callout"
    return f'<div class="{cls}">{body_html}</div>'


def footer(left: str, right: str) -> str:
    return f'<div class="pa-footer"><span>{_esc(left)}</span><span>{_esc(right)}</span></div>'
