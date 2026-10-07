"""Typed configuration for the PitchAtlas pipeline (pydantic + YAML)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def repo_root() -> Path:
    """Return the PitchAtlas repository root (overridable via PITCHATLAS_ROOT)."""
    env = os.environ.get("PITCHATLAS_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


class PathsConfig(BaseModel):
    euro_dir: Path
    extra_dir: Path
    artifacts_dir: Path
    reports_dir: Path
    figures_dir: Path


class LeagueMeta(BaseModel):
    code: str
    name: str
    country: str
    continent: str
    tier: int
    pyramid: str
    source: str
    format: str


class ProjectConfig(BaseModel):
    name: str = "PitchAtlas"
    version: str = "1.0.0"
    seed: int = 20261225
    n_jobs: int = 4


class PipelineConfig(BaseModel):
    version: int = 1
    paths: PathsConfig
    project: ProjectConfig
    leagues: dict[str, dict[str, Any]]
    pyramids: dict[str, list[str]]
    live_partial_seasons: dict[str, Any]
    validation: dict[str, Any]
    arena: dict[str, Any]
    calibration: dict[str, Any]
    ratings: dict[str, Any]
    simulation: dict[str, Any]
    research: dict[str, Any]
    api: dict[str, Any]
    root: Path = Field(default_factory=repo_root)

    # -- derived helpers ---------------------------------------------------
    def league_meta(self) -> dict[str, LeagueMeta]:
        return {code: LeagueMeta(code=code, **meta) for code, meta in self.leagues.items()}

    def league_codes(self) -> list[str]:
        return list(self.leagues.keys())

    def p(self, *parts: str) -> Path:
        """Resolve a path relative to the repository root."""
        return self.root.joinpath(*parts)

    def artifact(self, *parts: str) -> Path:
        p = self.root / self.paths.artifacts_dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def report(self, *parts: str) -> Path:
        p = self.root / self.paths.reports_dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def abs_euro_dir(self) -> Path:
        p = self.paths.euro_dir
        return p if p.is_absolute() else self.root / p

    def abs_extra_dir(self) -> Path:
        p = self.paths.extra_dir
        return p if p.is_absolute() else self.root / p


class CanonicalMapConfig(BaseModel):
    version: int = 1
    merge: dict[str, dict[str, str]] = Field(default_factory=dict)
    do_not_merge: list[dict[str, str]] = Field(default_factory=list)
    encoding_fixes: dict[str, str] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def get_config() -> PipelineConfig:
    root = repo_root()
    cfg_path = root / "configs" / "pipeline.yaml"
    with open(cfg_path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    cfg = PipelineConfig(**raw, root=root)
    return cfg


@lru_cache(maxsize=1)
def get_canonical_map() -> CanonicalMapConfig:
    root = repo_root()
    with open(root / "configs" / "team_canonical_map.yaml", "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return CanonicalMapConfig(**raw)
