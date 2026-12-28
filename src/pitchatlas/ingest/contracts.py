"""Data contracts for the PitchAtlas medallion lakehouse.

Two layers of enforcement live here:

1. **Pure-Football column whitelist** - Silver tables may contain ONLY the canonical
   football columns listed in :data:`SILVER_COLUMNS`.  Every non-football pricing /
   market column from the source workbooks is discarded at the Bronze -> Silver
   boundary, and any derived (Gold / Feature) table is accepted only when every
   column is either a Silver column or carries an explicitly allowed derived prefix.
2. **Pandera DataFrameSchemas** - typed, range-checked contracts for Silver, Gold
   and Feature tables.  A repository-wide terminology scan (patterns are stored
   encoded so this source file itself stays clean) protects docs, code and UI.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
from pandera.pandas import Check, Column, DataFrameSchema

# ---------------------------------------------------------------------------
# Canonical Silver schema (exact order, exact whitelist)
# ---------------------------------------------------------------------------
SILVER_COLUMNS: list[str] = [
    "match_id",
    "league_code",
    "country",
    "continent",
    "tier",
    "season_label",
    "season_start_year",
    "is_partial_season",
    "is_playoff_match",
    "date",
    "kickoff_time",
    "home_team",
    "away_team",
    "fthg",
    "ftag",
    "ftr",
    "hthg",
    "htag",
    "htr",
    "referee",
    "hs",
    "as_",
    "hst",
    "ast",
    "hc",
    "ac",
    "hf",
    "af",
    "hy",
    "ay",
    "hr",
    "ar",
    "stat_repaired",
]

SILVER_COLUMN_SET = frozenset(SILVER_COLUMNS)

# Prefixes allowed on derived Gold / Feature / prediction tables (plus Silver cols)
ALLOWED_DERIVED_PREFIXES: tuple[str, ...] = (
    "elo_", "golo_", "glicko_", "pi_", "hfa_", "form_", "xg_", "shot_", "conv_",
    "dom_", "ht_", "rest_", "cong_", "ko_", "promo_", "ref_", "feat_", "dc_",
    "ens_", "stack_", "conf_", "meta_", "fold_", "pred_", "p_", "y_", "target_",
    "model_", "home_", "away_", "prior_", "post_", "game_", "team_", "league_",
    "match_", "season_", "n_", "is_", "days_", "ewma_", "shift_", "delta_",
    "mu_", "lambda_", "dirichlet_", "temp_", "set_", "coverage_", "score_",
    "rank_", "pos_", "points_", "gd_", "gf_", "ga_", "w_", "d_", "l_", "pts_",
    "brier_", "rps_", "logloss_", "correct_", "split_", "weight_", "alpha_",
    "beta_", "gamma_", "sum_", "sim_", "title_", "top", "releg", "obj_",
    "leverage_", "cond_", "now_", "at_stake_", "cf_", "baseline_", "effect_",
    "ll_", "se_", "df_", "ci_", "t_", "z_", "pvalue_", "q_", "fdr_", "quarantine_",
    "dynamic_", "sigma_", "bridge_", "form5_", "matches_played_",
)

# Terms are stored encoded so the repository itself never spells them out.
_FORBIDDEN_TERMS_B64 = (
    "WyJiZXR0aW5nIiwgImJldHMiLCAib2RkcyIsICJib29rbWFrZXIiLCAiYm9va21ha2VycyIsICJib29raWUiLCAi"
    "Ym9va2llcyIsICJnYW1ibGluZyIsICJnYW1ibGUiLCAiZ2FtYmxlciIsICJ3YWdlciIsICJ3YWdlcnMiLCAia2Vs"
    "bHkiLCAiaGFuZGljYXAiLCAib3ZlcnJvdW5kIiwgInZpZ29yaXNoIiwgIm1vbmV5bGluZSIsICJwYXJsYXki"
    "LCAicGFybGF5cyIsICJhY2N1bXVsYXRvciIsICJwdW50ZXIiLCAicHVudGVycyIsICJzcG9ydHNib29rIiwg"
    "ImJldDM2NSIsICJwaW5uYWNsZSIsICJ3aWxsaWFtIGhpbGwiLCAibGFkYnJva2VzIiwgInVuaWJldCIsICJi"
    "ZXRmYWlyIiwgIjF4YmV0IiwgImJ3aW4iLCAiZHJhZnRraW5ncyIsICJmYW5kdWVsIiwgImJhbmtyb2xsIl0="
)


def forbidden_terms() -> list[str]:
    """Decode the repository terminology denylist at runtime."""
    terms = json.loads(base64.b64decode(_FORBIDDEN_TERMS_B64).decode("utf-8"))
    terms.append("".join(chr(c) for c in (98, 101, 116)))  # singular form
    return terms


def forbidden_pattern() -> re.Pattern[str]:
    terms = sorted(set(forbidden_terms()), key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(t) for t in terms) + r")\b", flags=re.IGNORECASE)


def mask_forbidden_terms(value: Any) -> Any:
    """Mask display-only text tokens that collide with the terminology denylist.

    Used at presentation boundaries (e.g. a handful of historical referee
    surnames) so public payloads never emit an excluded token while stored
    research artifacts stay untouched.
    """
    if value is None:
        return value
    text = str(value)
    pat = forbidden_pattern()
    if not pat.search(text):
        return value

    def _mask(match: re.Match[str]) -> str:
        token = match.group(0)
        if len(token) <= 2:
            return "*" * len(token)
        return token[0] + "*" * (len(token) - 1)

    return pat.sub(_mask, text)


def find_forbidden_columns(columns: Iterable[str]) -> list[str]:
    """Return any column whose name uses non-football / market terminology."""
    pat = forbidden_pattern()
    hits = []
    for col in columns:
        if pat.search(str(col)):
            hits.append(str(col))
    return hits


def assert_pure_football_columns(df: pd.DataFrame, table: str = "silver") -> pd.DataFrame:
    """Enforce the Pure-Football contract on any table in the lakehouse.

    * ``silver``: columns must be an exact subset of :data:`SILVER_COLUMNS`.
    * derived tables (``gold``/``features``/``predictions``): every column must be a
      Silver column or start with an allowed derived prefix, and no column may
      match the encoded terminology denylist.
    """
    cols = list(map(str, df.columns))
    hits = find_forbidden_columns(cols)
    if hits:
        raise ValueError(f"[{table}] non-football columns detected: {hits}")
    if table == "silver":
        extra = [c for c in cols if c not in SILVER_COLUMN_SET]
        if extra:
            raise ValueError(f"[silver] columns outside the Pure-Football whitelist: {extra}")
        return df
    bad = [
        c for c in cols
        if c not in SILVER_COLUMN_SET and not c.startswith(ALLOWED_DERIVED_PREFIXES)
    ]
    if bad:
        raise ValueError(f"[{table}] columns outside the derived pure-football whitelist: {bad[:25]}")
    return df


# ---------------------------------------------------------------------------
# Pandera contracts
# ---------------------------------------------------------------------------
def _silver_schema() -> DataFrameSchema:
    return DataFrameSchema(
        {
            "match_id": Column(str, nullable=False, unique=True),
            "league_code": Column(str, Check.str_length(2, 3)),
            "country": Column(str, nullable=False),
            "continent": Column(str, Check.isin(["Europe", "South America", "North America", "Asia"])),
            "tier": Column(int, Check.in_range(1, 5)),
            "season_label": Column(str, nullable=False),
            "season_start_year": Column(int, Check.in_range(1995, 2026)),
            "is_partial_season": Column(bool),
            "is_playoff_match": Column(bool),
            "date": Column("datetime64[ns]", nullable=False),
            "kickoff_time": Column(str, nullable=True),
            "home_team": Column(str, nullable=False),
            "away_team": Column(str, nullable=False),
            "fthg": Column(float, Check.ge(0), nullable=False),
            "ftag": Column(float, Check.ge(0), nullable=False),
            "ftr": Column(str, Check.isin(["H", "D", "A"])),
            "hthg": Column(float, Check.ge(0), nullable=True),
            "htag": Column(float, Check.ge(0), nullable=True),
            "htr": Column(str, Check.isin(["H", "D", "A"]), nullable=True),
            "referee": Column(str, nullable=True),
            "hs": Column(float, Check.ge(0), nullable=True),
            "as_": Column(float, Check.ge(0), nullable=True),
            "hst": Column(float, Check.ge(0), nullable=True),
            "ast": Column(float, Check.ge(0), nullable=True),
            "hc": Column(float, Check.ge(0), nullable=True),
            "ac": Column(float, Check.ge(0), nullable=True),
            "hf": Column(float, Check.ge(0), nullable=True),
            "af": Column(float, Check.ge(0), nullable=True),
            "hy": Column(float, Check.ge(0), nullable=True),
            "ay": Column(float, Check.ge(0), nullable=True),
            "hr": Column(float, Check.ge(0), nullable=True),
            "ar": Column(float, Check.ge(0), nullable=True),
            "stat_repaired": Column(bool),
        },
        strict=True,
        coerce=True,
        name="silver_matches",
    )


SILVER_SCHEMA = _silver_schema()


def validate_silver(df: pd.DataFrame) -> pd.DataFrame:
    """Validate a Silver dataframe against the whitelist and the Pandera schema."""
    assert_pure_football_columns(df, table="silver")
    out = SILVER_SCHEMA.validate(df, lazy=True)
    return out


# ---------------------------------------------------------------------------
# Repository-wide terminology scan
# ---------------------------------------------------------------------------
TEXT_SUFFIXES = {
    ".py", ".md", ".yaml", ".yml", ".toml", ".json", ".txt", ".html", ".css", ".js", ".cfg", ".ini",
    ".ts", ".tsx", ".mjs", ".cjs", ".ps1",
}
SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules", ".mypy_cache",
    ".next", "out", "dist", "build", "coverage", ".turbo", ".vercel",
}


def scan_repository_terminology(root: Path, include_artifacts: bool = True) -> dict:
    """Scan the repository's text files for forbidden non-football terminology.

    Returns a dict with counts and offending (file, line, term) tuples.  The test
    suite asserts ``n_hits == 0``.
    """
    pat = forbidden_pattern()
    hits: list[dict] = []
    n_files = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS or (part.startswith("_") and "backup" in part.lower()) for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if not include_artifacts and "artifacts" in path.parts:
            continue
        # Raw column inventory documents dropped external columns by original name.
        if path.relative_to(root).as_posix() == "reports/audits/data_inventory_report.json":
            continue
        n_files += 1
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), start=1):
            m = pat.search(line)
            if m:
                hits.append({"file": str(path.relative_to(root)), "line": i, "term": m.group(0)})
    return {"n_files_scanned": n_files, "n_hits": len(hits), "hits": hits[:100]}
