"""Shared fixtures for the PitchAtlas verification suite.

All assertions are artifact-backed: fixtures load the precomputed JSON and
Parquet files under ``artifacts/`` and ``reports/`` without fitting or mutating
anything.  The repository root is added to ``sys.path`` so the FastAPI app,
Streamlit app and ``pitchatlas`` package import identically to runtime.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for _p in (str(ROOT), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("PITCHATLAS_ROOT", str(ROOT))

from pitchatlas.config import get_config  # noqa: E402


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def cfg():
    return get_config()


def artifact_path(cfg, rel: str) -> Path:
    return cfg.artifact(*rel.split("/"))


def load_json_artifact(cfg, rel: str) -> Any:
    with open(artifact_path(cfg, rel), "r", encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="session")
def json_loader(cfg):
    return lambda rel: load_json_artifact(cfg, rel)


@pytest.fixture(scope="session")
def silver(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "silver/matches.parquet"))


@pytest.fixture(scope="session")
def teams(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "silver/teams.parquet"))


@pytest.fixture(scope="session")
def lineage(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "silver/team_season_lineage.parquet"))


@pytest.fixture(scope="session")
def reconciliation(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "silver/reconciliation.parquet"))


@pytest.fixture(scope="session")
def quarantine(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "audit/quarantined_matches.parquet"))


@pytest.fixture(scope="session")
def features_slim(cfg) -> pd.DataFrame:
    cols = ["match_id", "date", "league_code", "home_last_match_date", "away_last_match_date"]
    return pd.read_parquet(artifact_path(cfg, "features/features.parquet"), columns=cols)


@pytest.fixture(scope="session")
def targets(cfg) -> pd.DataFrame:
    cols = [
        "match_id", "date", "league_code", "season_start_year", "home_team", "away_team",
        "fthg", "ftag", "ftr", "is_partial_season", "is_playoff_match",
    ]
    return pd.read_parquet(artifact_path(cfg, "features/targets.parquet"), columns=cols)


@pytest.fixture(scope="session")
def arena_predictions(cfg) -> pd.DataFrame:
    cols = [
        "match_id", "season_start_year", "league_code", "model", "y",
        "p_home_cal", "p_draw_cal", "p_away_cal",
        "p_home_raw", "p_draw_raw", "p_away_raw",
        "p_home_dir", "p_draw_dir", "p_away_dir",
    ]
    return pd.read_parquet(artifact_path(cfg, "models/arena_predictions.parquet"), columns=cols)


@pytest.fixture(scope="session")
def leaderboard(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "models/arena_leaderboard.parquet"))


@pytest.fixture(scope="session")
def live_simulations(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "simulation/live_season_simulations.parquet"))


@pytest.fixture(scope="session")
def live_at_stake(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "simulation/live_at_stake.parquet"))


@pytest.fixture(scope="session")
def live_fixtures(cfg) -> pd.DataFrame:
    return pd.read_parquet(artifact_path(cfg, "simulation/live_remaining_fixtures.parquet"))


@pytest.fixture(scope="session")
def api_client():
    from fastapi.testclient import TestClient

    from app.api import app

    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="session")
def cockpit_run():
    """Run the seven cockpit pages once and capture rendered element summaries."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=90)
    at.run()
    labels = [r.options for r in at.radio if r.key == "pa_nav"][0]
    results: dict[str, dict[str, Any]] = {}

    def capture() -> dict[str, Any]:
        md_values = [m.value for m in at.markdown]
        return {
            "n_exceptions": len(at.exception),
            "exceptions": [getattr(e, "message", str(e)) for e in at.exception],
            "n_warnings": len(at.warning),
            "warnings": [getattr(w, "message", str(w)) for w in at.warning],
            "markdown": md_values,
            "n_markdown": len(md_values),
            "n_dataframes": len(at.dataframe),
            "n_plotly": len(at.get("plotly_chart")),
            "n_images": len(at.get("imgs")),
            "n_html": len(at.get("html")),
        }

    results[str(labels[0])] = capture()
    for label in labels[1:]:
        at.radio(key="pa_nav").set_value(label).run()
        results[str(label)] = capture()
    return {"labels": [str(x) for x in labels], "pages": results}
