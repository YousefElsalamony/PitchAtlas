"""Streamlit editorial cockpit: headless render, HTML components, CSS tokens and purity."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.assets import components as C
from pitchatlas.ingest.contracts import forbidden_pattern

EXPECTED_PAGES = [
    "Global Command Center",
    "Club Deep-Dive & 31-Year Trajectory",
    "Match Digital Twin / What-If",
    "Live At-Stake & Season Simulator",
    "Model Arena & Explainability",
    "5-Study Causal Sports Science",
    "Data Forensics & Audit Vault",
]
PALETTE = {
    "obsidian": "#0A0F16",
    "card": "#111824",
    "hover": "#172130",
    "emerald": "#10B981",
    "amber": "#F59E0B",
    "cyan": "#38BDF8",
    "crimson": "#F43F5E",
    "slate": "#94A3B8",
}


def _artifact_json(cfg, rel: str):
    return json.loads(cfg.artifact(*rel.split("/")).read_text(encoding="utf-8"))


def test_cockpit_renders_all_seven_modules_without_exceptions(cockpit_run):
    assert cockpit_run["labels"] == EXPECTED_PAGES
    assert len(cockpit_run["pages"]) == 7
    for page in EXPECTED_PAGES:
        result = cockpit_run["pages"][page]
        assert result["n_exceptions"] == 0, f"{page}: {result['exceptions']}"
        assert result["n_warnings"] == 0, f"{page}: {result['warnings']}"
        assert result["n_markdown"] >= 5, page
        assert result["n_html"] >= 1, page
        assert any(
            any(cls in block for cls in ("pa-hero", "pa-section", "pa-kpi-grid", "pa-club-card"))
            for block in result["markdown"]
        ), page


def test_cockpit_global_page_contains_headline_components(cockpit_run):
    block = "\n".join(cockpit_run["pages"]["Global Command Center"]["markdown"])
    for cls in ["pa-hero", "pa-hero-stats", "pa-ticker", "pa-kpi-grid", "pa-discovery-grid"]:
        assert cls in block, cls
    assert "PitchAtlas" in block
    assert "10,000" in block or "10000" in block


def test_cockpit_pages_include_expected_interactive_components(cockpit_run):
    pages = cockpit_run["pages"]
    club = "\n".join(pages["Club Deep-Dive & 31-Year Trajectory"]["markdown"])
    assert "pa-club-card" in club and "Club power profile" in club
    assert pages["Club Deep-Dive & 31-Year Trajectory"]["n_plotly"] >= 1
    twin = "\n".join(pages["Match Digital Twin / What-If"]["markdown"])
    assert "pa-gauge-card" in twin
    assert "pa-ring" in twin or "pa-xg-row" in twin
    assert "pa-heatmap" in twin and "pa-heat-cell" in twin
    live = "\n".join(pages["Live At-Stake & Season Simulator"]["markdown"])
    assert "pa-stake-grid" in live and "pa-stake-card" in live
    arena = "\n".join(pages["Model Arena & Explainability"]["markdown"])
    assert "pa-conformal-badge" in arena
    research = "\n".join(pages["5-Study Causal Sports Science"]["markdown"])
    assert research.count("pa-discovery") >= 5
    audit = "\n".join(pages["Data Forensics & Audit Vault"]["markdown"])
    assert "pa-check-grid" in audit or "pa-check" in audit
    assert "pa-quarantine" in audit
    # Plotly figures render on the analytical pages.
    assert pages["Live At-Stake & Season Simulator"]["n_plotly"] >= 1
    assert pages["Model Arena & Explainability"]["n_plotly"] >= 2
    assert pages["5-Study Causal Sports Science"]["n_plotly"] >= 3
    assert pages["Data Forensics & Audit Vault"]["n_dataframes"] >= 1


def test_pill_escapes_html_and_normalises_tones():
    html = C.pill("<script>alert(1)</script>", "bogus")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "pa-pill-slate" in html
    assert C.pill("ok", "emerald", plain=True) == '<span class="pa-pill plain pa-pill-emerald">ok</span>'


def test_kpi_grid_columns_clamped_and_cards_rendered():
    items = [
        {"label": "Matches", "value": "294,720", "sub": "Silver", "tone": "emerald"},
        {"label": "Clubs", "value": "1,290", "tone": "cyan"},
        {"label": "Pick", "value": "x", "tone": "bogus"},
    ]
    html = C.kpi_grid(items, columns=99)
    assert 'style="--pa-cols:6"' in html
    assert html.count('<article class="pa-kpi') == 3
    assert "pa-tone-emerald" in html and "pa-tone-cyan" in html
    assert "pa-tone-bogus" not in html
    assert html.count("pa-tone-emerald") == 2
    assert 'style="--pa-i:0"' in html and 'style="--pa-i:2"' in html
    assert C.kpi_grid([{"label": "a", "value": "b"}], columns=0).count("--pa-cols:1") == 1
    assert "<b>bold</b>" in C.sidebar_note("Title", "<b>bold</b>")
    assert "&lt;x&gt;" in C.sidebar_note("A&B", "&lt;x&gt;")


def test_telemetry_hero_and_section_header_components():
    html = C.telemetry_hero(
        "Kicker",
        "Pure <em>football</em>",
        "Subtitle",
        [{"label": "Matches", "value": "294,720", "sub": "x"}, {"label": "Clubs", "value": "1,290"}],
        badge_html=C.pill("37 seasons", "amber"),
        ticker=[{"code": "AUT", "label": "SK Rapid", "prob": "64.2%"}],
    )
    assert 'class="pa-hero"' in html and 'class="pa-hero-scan"' in html
    assert "Pure <em>football</em>" in html
    assert html.count('class="pa-hero-stat"') == 2
    assert 'class="pa-ticker"' in html
    assert "SK Rapid" in html and "64.2%" in html
    assert 'class="pa-pill pa-pill-amber"' in html
    no_ticker = C.telemetry_hero("k", "t", "s", [])
    assert 'class="pa-ticker"' not in no_ticker

    section = C.section_header("Kick", "Title & Co", "Sub <x>", C.pill("meta", "cyan"))
    assert "pa-section-kicker" in section and "Title &amp; Co" in section
    assert "pa-section-meta" in section and "Sub <x>" in section
    assert "Title &amp; Co" in section
    assert "pa-section-meta" not in C.section_header("k", "t")
    assert "v2.0.0" in C.brand_sidebar("2.0.0")


def test_probability_gauges_render_three_markets_and_clamp():
    html = C.probability_gauges(0.5234, 0.2411, 0.2355, "Home FC", "Away Utd", subtitle="Calibrated")
    assert html.count('class="pa-gauge-item"') == 3
    assert html.count('role="img"') == 3
    assert "1 · Home" in html and "X · Draw" in html and "2 · Away" in html
    assert "52.3%" in html and "24.1%" in html and "23.5%" in html
    assert "Calibrated" in html
    # Totals of the calibrated probabilities displayed sum close to 100%.
    shown = [float(x) for x in re.findall(r'<span class="pa-ring-value">([0-9.]+)%</span>', html)]
    assert sum(shown) == pytest.approx(100.0, abs=0.1)
    clamped = C.probability_gauges(1.4, -0.2, float("nan"), "H", "A")
    ring_p = [float(x) for x in re.findall(r"--pa-p:([0-9.]+);", clamped)]
    assert ring_p == [100.0, 0.0, 0.0]
    assert "nan" not in clamped.lower()


def test_xg_gauges_widths_ceiling_and_totals():
    html = C.xg_gauges("Home", 1.8, "Away", 0.9)
    assert html.count('class="pa-xg-row"') == 2
    assert "Home" in html and "Away" in html and "1.80" in html and "0.90" in html
    assert "total 2.70 xG" in html
    widths = [float(x) for x in re.findall(r"--pa-w:([0-9.]+)%", html)]
    # Auto ceiling = max(3.0, ceil(1.8*1.25*2)/2) = 3.0
    assert "scale 0–3.0" in html
    assert widths[0] == pytest.approx(60.0, abs=1e-6)
    assert widths[1] == pytest.approx(30.0, abs=1e-6)
    clamped = C.xg_gauges("H", -1.0, "A", 9.0, max_value=3.0)
    w2 = [float(x) for x in re.findall(r"--pa-w:([0-9.0]+)%", clamped)]
    assert w2 == [0.0, 100.0]
    assert "0.00" in clamped and "total 9.00 xG" in clamped
    tiny = C.xg_gauges("H", 0.0, "A", 0.0)
    assert "scale 0–3.0" in tiny


def test_conformal_badge_flags_and_artifact_rows(cfg):
    ok = C.conformal_badge("lac", 0.90, 0.902, 2.45, n_test=31069)
    assert "pa-conformal-badge" in ok and "warn" not in ok.split(">")[0]
    assert "90%" in ok and "empirical 90.20%" in ok and "set size 2.45" in ok and "n=31,069" in ok
    assert 'role="status"' in ok and "title=" in ok
    warn = C.conformal_badge("aps", 0.95, 0.91, 2.8)
    assert "pa-conformal-badge warn" in warn
    assert "95%" in warn and "n=" not in warn

    rows = pd.read_parquet(cfg.artifact("models", "conformal_sets.parquet")).to_dict("records")
    html = C.conformal_badges(rows)
    assert html.count('class="pa-conformal-badge') == 24
    assert html.count("warn") <= 24
    assert "Conformal LAC · 90%" in html and "Conformal APS · 95%" in html
    for target in [0.90, 0.95]:
        target_rows = [r for r in rows if abs(r["target_coverage"] - target) < 1e-9]
        assert len(target_rows) == 12
        for r in target_rows:
            expected_warn = abs(r["empirical_coverage"] - target) > 0.02
            badge = C.conformal_badge(r["method"], r["target_coverage"], r["empirical_coverage"],
                                      r["avg_set_size"], r["n_test"])
            assert ("pa-conformal-badge warn" in badge) is expected_warn


def test_scoreline_heatmap_exact_0_to_5_grid_and_escape():
    from pitchatlas.ratings.dixon_coles import scoreline_matrix_from_lambdas

    matrix = scoreline_matrix_from_lambdas(1.6, 1.1, -0.08, max_goals=10, normalize=True)[:6, :6]
    html = C.scoreline_heatmap(matrix, "Home <FC>", "Away & Co", max_goals=5)
    assert "Home &lt;FC&gt;" in html and "Away &amp; Co" in html
    assert 'role="grid"' in html
    assert html.count('class="pa-heat-cell') == 36
    assert html.count('class="pa-heat-col"') == 6
    assert html.count('class="pa-heat-row"') == 6
    assert "0 to 5 goals" in html
    assert html.count("Matrix entries 36") == 1
    parsed = re.findall(r'data-home="(\d)" data-away="(\d)" data-prob="([0-9.]+)"', html)
    assert len(parsed) == 36
    assert {(int(i), int(j)) for i, j, _ in parsed} == {(i, j) for i in range(6) for j in range(6)}
    top = max(((i, j) for i in range(6) for j in range(6)), key=lambda ij: matrix[ij[0]][ij[1]])
    cell = next(x for x in parsed if (int(x[0]), int(x[1])) == top)
    assert float(cell[2]) == pytest.approx(matrix[top[0]][top[1]], abs=1e-7)
    assert html.count('class="pa-heat-cell') == 36 and html.count(" top") >= 1
    assert "Most likely" in html
    grid_mass = float(matrix.sum())
    assert f"Grid mass {grid_mass * 100:.2f}%" in html

    # Custom peak cell is honoured.
    custom = C.scoreline_heatmap(matrix, "H", "A", top_cell=(0, 0))
    assert 'data-home="0" data-away="0" data-prob' in custom
    assert 'class="pa-heat-cell draw top"' in custom
    # Zero matrix is handled without division errors.
    zero = C.scoreline_heatmap(np.zeros((6, 6)), "H", "A")
    assert zero.count("pa-heat-cell") == 36
    assert "Grid mass 0.00%" in zero


def test_at_stake_cards_render_artifact_spotlights(cfg, live_at_stake):
    top = live_at_stake.sort_values("leverage", ascending=False).head(8).to_dict("records")
    html = C.at_stake_cards(top, limit=6)
    assert html.count('<article class="pa-stake-card"') == 6
    assert "Spotlight #1" in html and "Spotlight #6" in html
    assert "Spotlight #7" not in html
    assert top[0]["team"][:4] in html
    assert f"{top[0]['leverage'] * 100:.1f}%" in html
    assert html.count("pa-stake-bar-row") == 18
    assert 'class="pa-stake-fill' in html
    full = C.at_stake_cards(top[:2])
    assert full.count("pa-stake-card") == 2
    escape_test = C.at_stake_card({
        "team": "<b>Home</b>", "opponent": "Away", "objective": "top_k", "league_code": "E0",
        "leverage": 0.2, "p_obj_if_win": 0.7, "p_obj_if_draw": 0.4, "p_obj_if_loss": 0.1,
        "p_objective_unconditional": 0.5, "season_label": "2026/27",
    })
    assert "&lt;b&gt;Home&lt;/b&gt;" in escape_test and "Top-k objective" in escape_test
    assert "&lt;span" not in escape_test


def test_club_cards_render_artifact_ratings(cfg):
    ratings = pd.read_parquet(cfg.artifact("gold", "team_ratings_latest.parquet")).sort_values("world_rank")
    rows = ratings.head(6).to_dict("records")
    html = C.club_card_grid(rows)
    assert html.count('<article class="pa-club-card"') == 6
    assert 'class="pa-card-grid three"' in html
    assert rows[0]["team_name"] in html and "#1" in html
    assert html.count("pa-mini-bar-row") == 18
    assert html.count("pa-club-diagnostics") == 6
    # The Schaffhausen row has a null country and must fall back gracefully.
    schaffhausen = ratings[ratings["country"].isna()].to_dict("records")
    assert len(schaffhausen) == 1
    fallback = C.club_power_card(schaffhausen[0])
    assert "Schaffhausen" in fallback and ">Global<" in fallback
    broken = C.club_power_card({"team_name": "<X>", "elo": None, "glicko": "bad"})
    assert "&lt;X&gt;" in broken and "0.0" in broken and "Last league —" in broken


def test_discovery_pipeline_check_quarantine_chip_callout_footer(cfg):
    discs = C.discovery_grid([
        {"title": "Home advantage", "headline": "−0.0062 per season", "detail": "d1", "tone": "emerald"},
        {"title": "COVID", "headline": "−0.133 goals", "detail": "d2", "tone": "nope"},
    ])
    assert discs.count('<article class="pa-discovery') == 2
    assert "01" in discs and "02" in discs and "pa-tone-emerald" in discs
    assert "pa-tone-nope" not in discs and "pa-tone-emerald" in discs
    assert "d1" in discs

    pipe = C.pipeline_strip([{"label": "rows", "value": "296,196"}, {"label": "clubs", "value": "1,290"}])
    assert pipe.count("pa-pipeline-step") == 2 and "296,196" in pipe

    checks = C.check_grid([
        {"label": "Silver rows", "passed": True, "evidence": "<b>ok</b>"},
        {"label": "Leakage", "passed": False, "evidence": "bad"},
    ])
    assert checks.count("pa-check-label") == 2
    assert "PASS" in checks and "FAIL" in checks and "pa-check pass" in checks and "pa-check fail" in checks
    assert "<b>ok</b>" in checks

    quar = pd.read_parquet(cfg.artifact("audit", "quarantined_matches.parquet")).head(4).to_dict("records")
    qhtml = C.quarantine_grid(quar)
    assert qhtml.count("pa-quarantine") >= len(quar)
    assert quar[0]["match_id"] in qhtml

    assert C.chip_row(["a", "<b>"]).count('<span class="pa-chip">') == 2
    assert "&lt;b&gt;" in C.chip_row(["<b>"])
    assert C.callout("x") == '<div class="pa-callout">x</div>'
    assert 'class="pa-callout amber"' in C.callout("x", amber=True)
    assert "L &amp;" in C.footer("L &", "R")


def test_css_contains_editorial_obsidian_design_system():
    css_path = Path(__file__).resolve().parents[1] / "app" / "assets" / "styles.css"
    css = css_path.read_text(encoding="utf-8")
    lowered = css.lower()
    for name, hex_color in PALETTE.items():
        assert hex_color.lower() in lowered, name
    for font in ["Space Grotesk", "Inter", "JetBrains Mono"]:
        assert font in css, font
    assert "fonts.googleapis.com" in css
    assert "display=swap" in css
    assert css.count("@keyframes") >= 4
    assert "prefers-reduced-motion" in css
    assert "::-webkit-scrollbar" in css
    assert "scrollbar-color" in css or "scrollbar-width" in css
    assert "backdrop-filter" in css
    assert "@media" in css and "max-width" in css
    assert "--pa-sidebar" in css or "pa-sidebar" in css
    assert "transition:" in css
    assert ".pa-hero" in css and ".pa-hero-scan" in css
    assert ".pa-ring" in css and ".pa-xg-fill" in css
    assert ".pa-heat-cell" in css and ".pa-heatmap" in css
    assert ".pa-stake-card" in css and ".pa-club-card" in css
    assert ".pa-conformal-badge" in css and ".pa-conformal-badge.warn" in lowered
    assert "invert(" not in lowered
    assert "filter: invert" not in lowered
    # No raw Tailwind-style utility reliance; hand-built classes only.
    for banned in ["tailwindcss", "cdn.jsdelivr", "http://"]:
        assert banned not in lowered


def test_dashboard_source_uses_caching_and_is_pure(api_client):
    root = Path(__file__).resolve().parents[1]
    dash = (root / "app" / "dashboard.py").read_text(encoding="utf-8")
    assert "st.set_page_config" in dash
    assert '@st.cache_data' in dash
    assert '@st.cache_resource' in dash
    assert "columns=" in dash and "filters=" in dash
    assert "CFG = _cached_config()" in dash
    assert "invert(" not in dash
    assert "TODO" not in dash and "FIXME" not in dash
    assert re.search(r"^\s*(?:import|from)\s+requests\b", dash, re.M) is None
    assert "urllib" not in dash
    assert "http://" not in dash and "https://" not in dash
    for label in EXPECTED_PAGES:
        assert label in dash, label
    assert "mask_forbidden_terms" in dash
    assert dash.count("@st.cache_data") >= 2

    # Every module and asset file is inside the terminology firewall.
    pat = forbidden_pattern()
    for rel in ["app/api.py", "app/dashboard.py", "app/assets/components.py", "app/assets/styles.css"]:
        text = (root / rel).read_text(encoding="utf-8")
        assert pat.search(text) is None, rel
        assert pat.search(api_client.get("/openapi.json").text) is None
