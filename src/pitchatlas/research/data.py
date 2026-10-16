"""Shared data loading for Phase 5 research studies."""

from __future__ import annotations

import numpy as np
import pandas as pd

from pitchatlas.config import PipelineConfig


def load_research_matches(cfg: PipelineConfig, columns: list[str] | None = None) -> pd.DataFrame:
    path = cfg.artifact("silver", "matches.parquet")
    df = pd.read_parquet(path, columns=columns)
    df["date"] = pd.to_datetime(df["date"])
    return df


RESEARCH_MATCH_COLUMNS = [
    "match_id", "date", "league_code", "season_label", "season_start_year", "country", "continent", "tier",
    "home_team", "away_team", "fthg", "ftag", "ftr", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af",
    "hy", "ay", "hr", "ar", "referee", "is_playoff_match", "is_partial_season",
]


def add_match_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["home_gd"] = out["fthg"] - out["ftag"]
    out["goals_total"] = out["fthg"] + out["ftag"]
    out["home_win"] = (out["ftr"] == "H").astype(float)
    out["draw"] = (out["ftr"] == "D").astype(float)
    out["away_win"] = (out["ftr"] == "A").astype(float)
    out["home_pts"] = np.where(out["ftr"] == "H", 3.0, np.where(out["ftr"] == "D", 1.0, 0.0))
    out["away_pts"] = np.where(out["ftr"] == "A", 3.0, np.where(out["ftr"] == "D", 1.0, 0.0))
    return out


def regular_matches(cfg: PipelineConfig) -> pd.DataFrame:
    """All completed non-playoff regular-season matches (partial live season excluded)."""
    df = load_research_matches(cfg, RESEARCH_MATCH_COLUMNS)
    df = df[~df["is_partial_season"] & ~df["is_playoff_match"]].reset_index(drop=True)
    return add_match_outcomes(df)
