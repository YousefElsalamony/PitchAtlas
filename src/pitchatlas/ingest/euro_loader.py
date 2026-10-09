"""Source A loader: 22 European leagues across 31 legacy .xls / OpenXML .xlsx workbooks.

Key guarantees
--------------
* Engine detection uses binary magic bytes (OLE2 ``D0 CF 11 E0`` vs ZIP ``PK``), never
  the file extension.
* Only root-level ``all-euro-data-YYYY-YYYY.*`` workbooks are read (``extra/`` excluded).
* Only canonical football columns survive the Bronze -> Silver whitelist; every other
  column (market pricing, attendance, unnamed trailing columns, ...) is dropped and
  counted in the audit record.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np
import pandas as pd

EURO_FILE_RE = re.compile(r"^all-euro-data-(\d{4})-(\d{4})\.(xls|xlsx)$", re.IGNORECASE)

# raw football column -> canonical Silver column
EURO_KEEP_MAP: dict[str, str] = {
    "Date": "date",
    "Time": "kickoff_time",
    "HomeTeam": "home_team",
    "HT": "home_team",
    "AwayTeam": "away_team",
    "AT": "away_team",
    "FTHG": "fthg",
    "FTAG": "ftag",
    "FTR": "ftr",
    "HTHG": "hthg",
    "HTAG": "htag",
    "HTR": "htr",
    "Referee": "referee",
    "HS": "hs",
    "AS": "as_",
    "HST": "hst",
    "AST": "ast",
    "HC": "hc",
    "AC": "ac",
    "HF": "hf",
    "AF": "af",
    "HY": "hy",
    "AY": "ay",
    "HR": "hr",
    "AR": "ar",
}

NUMERIC_COLS = ["fthg", "ftag", "hthg", "htag", "hs", "as_", "hst", "ast", "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar"]


def detect_excel_engine(path: str | Path) -> str:
    """Detect the workbook container from magic bytes, not the extension."""
    with open(path, "rb") as fh:
        magic = fh.read(8)
    if magic[:4] == b"\xd0\xcf\x11\xe0":
        return "xlrd"
    if magic[:2] == b"PK":
        return "openpyxl"
    raise ValueError(f"Unsupported workbook magic bytes {magic!r} for {path}")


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
    # Normalise H:MM or HH:MM to HH:MM:SS
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}:{m.group(3) or '00'}"
    return s


def _coerce_dates(series: pd.Series) -> pd.Series:
    if np.issubdtype(series.dtype, np.datetime64):
        return series
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_datetime(series, unit="D", origin="1899-12-30")
    return pd.to_datetime(series, errors="coerce")


def load_euro_workbooks(euro_dir: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read all 31 European workbooks, returning (football-only match rows, sheet audit)."""
    euro_dir = Path(euro_dir)
    files = sorted(p for p in euro_dir.iterdir() if p.is_file() and EURO_FILE_RE.match(p.name))
    if not files:
        raise FileNotFoundError(f"No all-euro-data-*.xls[x] workbooks found in {euro_dir}")

    frames: list[pd.DataFrame] = []
    audit: list[dict] = []
    for path in files:
        m = EURO_FILE_RE.match(path.name)
        assert m is not None
        y0, y1 = int(m.group(1)), int(m.group(2))
        season_label = f"{y0}/{str(y1)[2:]}"
        engine = detect_excel_engine(path)
        with open(path, "rb") as fh:
            file_sha = hashlib.sha256(fh.read()).hexdigest()
        xl = pd.ExcelFile(path, engine=engine)
        for sheet in xl.sheet_names:
            df = pd.read_excel(xl, sheet_name=sheet)
            n_raw = int(len(df))
            # Greek 2000-2004 workbooks use HT / AT team aliases
            if "HomeTeam" not in df.columns and "HT" in df.columns:
                df = df.rename(columns={"HT": "HomeTeam"})
            if "AwayTeam" not in df.columns and "AT" in df.columns:
                df = df.rename(columns={"AT": "AwayTeam"})
            if "HomeTeam" not in df.columns or "AwayTeam" not in df.columns:
                audit.append(dict(source="euro", file=path.name, file_sha256=file_sha, engine=engine, season_label=season_label,
                                  season_start_year=y0, league_code=sheet, n_raw=n_raw, n_blank=0, n_clean=0,
                                  n_columns_raw=int(df.shape[1]), n_columns_dropped=0,
                                  dropped_columns_sha256="", status="skipped_no_team_columns"))
                continue
            blank_mask = df["HomeTeam"].isna() & df["AwayTeam"].isna()
            n_blank = int(blank_mask.sum())
            kept_raw = df.loc[~blank_mask].copy()
            n_clean = int(len(kept_raw))
            dropped_cols = sorted(c for c in df.columns if c not in EURO_KEEP_MAP and not (c in ("HT", "AT") and ("HomeTeam" in df.columns)))
            # HT/AT alias columns are consumed earlier; treat as recognised aliases when present
            dropped_cols = [c for c in dropped_cols if c not in ("HT", "AT")]
            dropped_sha = hashlib.sha256("|".join(map(str, dropped_cols)).encode()).hexdigest()
            if n_clean == 0:
                audit.append(dict(source="euro", file=path.name, file_sha256=file_sha, engine=engine, season_label=season_label,
                                  season_start_year=y0, league_code=sheet, n_raw=n_raw, n_blank=n_blank, n_clean=0,
                                  n_columns_raw=int(df.shape[1]), n_columns_dropped=len(dropped_cols),
                                  dropped_columns_sha256=dropped_sha, status="empty_sheet"))
                continue
            src_cols = [
                c for c in EURO_KEEP_MAP
                if c in kept_raw.columns
                and not (c == "HT" and "HomeTeam" in kept_raw.columns)
                and not (c == "AT" and "AwayTeam" in kept_raw.columns)
            ]
            out = kept_raw[src_cols].rename(columns={c: EURO_KEEP_MAP[c] for c in src_cols}).copy()
            for canon in sorted(set(EURO_KEEP_MAP.values())):
                if canon not in out.columns:
                    out[canon] = np.nan
            out["league_code"] = sheet
            out["season_label"] = season_label
            out["season_start_year"] = y0
            frames.append(out)
            audit.append(dict(source="euro", file=path.name, file_sha256=file_sha, engine=engine, season_label=season_label,
                              season_start_year=y0, league_code=sheet, n_raw=n_raw, n_blank=n_blank, n_clean=n_clean,
                              n_columns_raw=int(df.shape[1]), n_columns_dropped=len(dropped_cols),
                              dropped_columns_sha256=dropped_sha, status="ok"))

    raw = pd.concat(frames, ignore_index=True)
    raw["date"] = _coerce_dates(raw["date"])
    raw["kickoff_time"] = raw["kickoff_time"].map(_format_time)
    for col in NUMERIC_COLS:
        raw[col] = pd.to_numeric(raw[col], errors="coerce").astype("float64")
    raw["referee"] = raw["referee"].where(raw["referee"].notna(), None)
    return raw, pd.DataFrame(audit)
