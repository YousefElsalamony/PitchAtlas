"""Source B loader: 16 global extra leagues (single-sheet .xlsx workbooks, 2012 - 2026/27).

Applies column alias normalisation (Home/Away/HG/AG/Res -> home_team/...), discards every
market-pricing column, normalises season labels, and tags:

* ``is_partial_season`` - live mid-season 2026/27 competitions (8 leagues as of Dec 2026)
* ``is_playoff_match``  - post-regular-season / two-legged playoff fixtures
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np
import pandas as pd

EXTRA_KEEP_MAP: dict[str, str] = {
    "Country": "country",
    "League": "league_name",
    "Season": "season_raw",
    "Date": "date",
    "Time": "kickoff_time",
    "Home": "home_team",
    "Away": "away_team",
    "HG": "fthg",
    "AG": "ftag",
    "Res": "ftr",
}

EXTRA_CODE_RE = re.compile(r"^[A-Z]{2,3}$")


def normalize_season_label(raw) -> tuple[str, int]:
    """'2012/2013' -> ('2012/13', 2012); '2012' -> ('2012', 2012)."""
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        raise ValueError("missing season")
    s = str(raw).strip()
    if "/" in s:
        a, b = s.split("/", 1)
        a_i = int(float(a))
        b_i = int(float(b))
        return f"{a_i}/{str(b_i)[-2:]}", a_i
    y = int(float(s))
    return str(y), y


def _format_time(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and np.isnan(value):
        return None
    if value is pd.NaT:
        return None
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%H:%M:%S")
        except Exception:
            return str(value)
    s = str(value).strip()
    if s in ("", "nan", "NaT", "None"):
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}:{m.group(3) or '00'}"
    return s


def load_extra_workbooks(extra_dir: str | Path, pipeline_cfg) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read the 16 extra-league workbooks and return (football-only rows, file audit)."""
    extra_dir = Path(extra_dir)
    files = sorted(p for p in extra_dir.iterdir() if p.is_file() and p.suffix.lower() == ".xlsx" and EXTRA_CODE_RE.match(p.stem))
    if not files:
        raise FileNotFoundError(f"No extra-league .xlsx workbooks found in {extra_dir}")

    meta = pipeline_cfg.league_meta()
    partial_label = str(pipeline_cfg.live_partial_seasons["season_label"])
    partial_leagues = set(pipeline_cfg.live_partial_seasons["leagues"])

    frames: list[pd.DataFrame] = []
    audit: list[dict] = []
    for path in files:
        code = path.stem
        if code not in meta:
            raise ValueError(f"Extra workbook {path.name} has no league metadata entry")
        lm = meta[code]
        with open(path, "rb") as fh:
            file_sha = hashlib.sha256(fh.read()).hexdigest()
        raw = pd.read_excel(path, engine="openpyxl")
        n_raw = int(len(raw))
        kept_cols = [c for c in EXTRA_KEEP_MAP if c in raw.columns]
        dropped_cols = [c for c in raw.columns if c not in EXTRA_KEEP_MAP]
        out = raw[kept_cols].rename(columns=EXTRA_KEEP_MAP).copy()
        for canon in sorted(set(EXTRA_KEEP_MAP.values())):
            if canon not in out.columns:
                out[canon] = np.nan
        seasons = out["season_raw"].map(normalize_season_label)
        out["season_label"] = [s[0] for s in seasons]
        out["season_start_year"] = [int(s[1]) for s in seasons]
        out["date"] = pd.to_datetime(out["date"], errors="coerce")
        out["kickoff_time"] = out["kickoff_time"].map(_format_time)
        out["fthg"] = pd.to_numeric(out["fthg"], errors="coerce").astype("float64")
        out["ftag"] = pd.to_numeric(out["ftag"], errors="coerce").astype("float64")
        out["ftr"] = out["ftr"].where(out["ftr"].isin(["H", "D", "A"]))
        out["league_code"] = code
        out["country"] = lm.country
        out["continent"] = lm.continent
        out["tier"] = int(lm.tier)
        out["league_name"] = out["league_name"].astype(str).str.strip()
        out["is_partial_season"] = (out["season_label"] == partial_label) & (code in partial_leagues)
        out["source_file"] = path.name
        frames.append(out.drop(columns=["season_raw"]))
        audit.append(dict(source="extra", file=path.name, file_sha256=file_sha, engine="openpyxl", league_code=code,
                          n_raw=n_raw, n_clean=n_raw, n_blank=0, n_columns_raw=int(raw.shape[1]),
                          n_columns_dropped=len(dropped_cols),
                          dropped_columns_sha256=hashlib.sha256("|".join(map(str, sorted(dropped_cols))).encode()).hexdigest(),
                          status="ok"))

    df = pd.concat(frames, ignore_index=True)
    df["is_playoff_match"] = _tag_playoff_matches(df)
    return df, pd.DataFrame(audit)


def _tag_playoff_matches(df: pd.DataFrame) -> pd.Series:
    """Structural playoff detector.

    Rule A (non-partial seasons): a fixture is a playoff fixture when either participant
    makes <= 2 appearances in that league-season (two-legged promotion/relegation or
    European playoff ties involving call-up clubs).
    Rule B (USA / MLS): the regular season is 34 matches per club; every appearance
    beyond the 34th is a post-regular-season playoff game.
    """
    work = df[["league_code", "season_label", "date", "home_team", "away_team", "is_partial_season"]].copy()
    work["_row"] = np.arange(len(work))
    work = work.sort_values(["league_code", "season_label", "date", "_row"], kind="mergesort")

    home = work[["league_code", "season_label", "date", "_row", "home_team"]].rename(columns={"home_team": "team"})
    away = work[["league_code", "season_label", "date", "_row", "away_team"]].rename(columns={"away_team": "team"})
    long = pd.concat([home, away], ignore_index=True).sort_values(["league_code", "season_label", "date", "_row"], kind="mergesort")
    long["app_index"] = long.groupby(["league_code", "season_label", "team"]).cumcount() + 1
    counts = long.groupby(["league_code", "season_label", "team"])["app_index"].transform("max")
    long["season_apps"] = counts
    long["is_usa_late"] = (long["league_code"] == "USA") & (long["app_index"] > 34)
    long["is_rare"] = long["season_apps"] <= 2

    flags = long.groupby("_row").agg(
        any_rare=("is_rare", "any"),
        both_usa_late=("is_usa_late", "all"),
    )
    partial = work.set_index("_row")["is_partial_season"]
    is_playoff = (
        ((flags["any_rare"]) & (~partial.reindex(flags.index))) | (flags["both_usa_late"])
    )
    result = pd.Series(False, index=df.index, dtype=bool)
    result.iloc[is_playoff.reindex(np.arange(len(df))).fillna(False).to_numpy()] = True
    return result
