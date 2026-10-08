"""Surgical entity resolution: canonical club identities, referee cleaning and tier lineage.

* Country-scoped alias merging (verified same club only) from ``team_canonical_map.yaml``.
* ASCII folding for corrupted/non-ASCII names (e.g. Preussen Munster, King's Lynn).
* Deterministic ``team_id`` = ``<country-slug>::<club-slug>`` that persists across tiers.
* Lineage table flags promotion / relegation transitions across the 6 European pyramids.
"""

from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd

from pitchatlas.config import CanonicalMapConfig

_TRANSLIT = {
    "ß": "ss", "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe",
    "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "ð": "d", "þ": "th",
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
    "\u00a0": " ", "\ufffd": "",
}
_WS_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def ascii_fold(text: str) -> str:
    """Transliterate accents / special characters to plain ASCII."""
    if text is None:
        return ""
    s = str(text)
    for k, v in _TRANSLIT.items():
        s = s.replace(k, v)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.encode("ascii", "ignore").decode("ascii")


def clean_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and np.isnan(value):
        return None
    s = str(value).replace("\u00a0", " ").strip()
    if s == "" or s.lower() in {"nan", "none", "nat"}:
        return None
    return _WS_RE.sub(" ", s)


def slugify(text: str) -> str:
    s = ascii_fold(text).lower()
    s = s.replace("&", " and ")
    s = _SLUG_RE.sub("-", s).strip("-")
    return s or "unknown"


def normalize_referee(raw) -> str | None:
    """ASCII-fold, strip, reorder 'Last, First' and remove punctuation for stable grouping."""
    s = clean_text(raw)
    if s is None:
        return None
    s = ascii_fold(s)
    s = s.replace("\ufffd", "").strip()
    if "," in s:
        last, first = [p.strip() for p in s.split(",", 1)]
        s = f"{first} {last}".strip()
    s = s.replace(".", " ").replace("-", " ")
    s = _WS_RE.sub(" ", s).strip()
    if not s:
        return None
    return s


def referee_key(normalized: str | None) -> str | None:
    if normalized is None:
        return None
    return ascii_fold(normalized).lower()


class EntityResolver:
    """Country-scoped club resolver driven by the canonical YAML map."""

    def __init__(self, canon: CanonicalMapConfig):
        self.canon = canon
        self._enc = {clean_text(k) or k: v for k, v in canon.encoding_fixes.items()}
        self.merge = {country: dict(m) for country, m in canon.merge.items()}
        self.country_lookup: dict[str, str] = {}
        for country in self.merge:
            self.country_lookup[country.lower()] = country

    # -- team names --------------------------------------------------------
    def _base(self, raw) -> str | None:
        s = clean_text(raw)
        if s is None:
            return None
        if s in self._enc:
            s = self._enc[s]
        s = ascii_fold(s)
        s = _WS_RE.sub(" ", s).strip()
        return s

    def clean_team(self, raw, country: str) -> str | None:
        base = self._base(raw)
        if base is None:
            return None
        aliases = self.merge.get(country, {})
        if base in aliases:
            return aliases[base]
        # case-insensitive fallback on alias keys
        low = {k.lower(): v for k, v in aliases.items()}
        return low.get(base.lower(), base)

    @staticmethod
    def make_team_id(country: str, canonical_name: str) -> str:
        return f"{slugify(country)}::{slugify(canonical_name)}"

    def team_id(self, country: str, raw_name) -> str | None:
        canon = self.clean_team(raw_name, country)
        if canon is None:
            return None
        return self.make_team_id(country, canon)


def attach_team_ids(df: pd.DataFrame) -> pd.DataFrame:
    """Re-attach deterministic ``team_id`` columns to a canonical Silver frame.

    Silver keeps only the pure-football whitelist; ``team_id`` = ``slug(country)::slug(canonical_name)``
    is a pure function of the already-resolved ``country`` + canonical team names, so every
    downstream phase can rebuild the exact entity keys without re-reading Bronze.
    """
    out = df.copy()
    country_slug = {c: slugify(c) for c in out["country"].unique()}
    home_map = {t: slugify(t) for t in out["home_team"].dropna().unique()}
    away_map = {t: slugify(t) for t in out["away_team"].dropna().unique()}
    out["home_team_id"] = out["country"].map(country_slug) + "::" + out["home_team"].map(home_map)
    out["away_team_id"] = out["country"].map(country_slug) + "::" + out["away_team"].map(away_map)
    return out


def apply_entity_resolution(df: pd.DataFrame, resolver: EntityResolver) -> tuple[pd.DataFrame, dict]:
    """Clean team names, assign team_ids and normalise referee names in-place-safe fashion."""
    out = df.reset_index(drop=True).copy()
    stats = {"team_names_changed": 0, "referee_names_changed": 0, "referees_missing": 0}

    team_ids_h = np.empty(len(out), dtype=object)
    team_ids_a = np.empty(len(out), dtype=object)
    home_clean = np.empty(len(out), dtype=object)
    away_clean = np.empty(len(out), dtype=object)
    for country, idx in out.groupby("country").groups.items():
        sub = out.loc[idx]
        mapping_h = {raw: resolver.clean_team(raw, country) for raw in sub["home_team"].unique()}
        mapping_a = {raw: resolver.clean_team(raw, country) for raw in sub["away_team"].unique()}
        hc = sub["home_team"].map(mapping_h)
        ac = sub["away_team"].map(mapping_a)
        home_clean[out.index.get_indexer(idx)] = hc.to_numpy()
        away_clean[out.index.get_indexer(idx)] = ac.to_numpy()
        # ids
        id_h = {raw: resolver.make_team_id(country, canon) for raw, canon in mapping_h.items()}
        id_a = {raw: resolver.make_team_id(country, canon) for raw, canon in mapping_a.items()}
        team_ids_h[out.index.get_indexer(idx)] = sub["home_team"].map(id_h).to_numpy()
        team_ids_a[out.index.get_indexer(idx)] = sub["away_team"].map(id_a).to_numpy()
        stats["team_names_changed"] += int((sub["home_team"].astype(str).to_numpy() != hc.astype(str).to_numpy()).sum())
        stats["team_names_changed"] += int((sub["away_team"].astype(str).to_numpy() != ac.astype(str).to_numpy()).sum())

    out["home_team"] = home_clean
    out["away_team"] = away_clean
    out["home_team_id"] = team_ids_h
    out["away_team_id"] = team_ids_a

    ref_map = {raw: normalize_referee(raw) for raw in out["referee"].dropna().unique()}
    ref_clean = out["referee"].map(lambda v: ref_map.get(v) if pd.notna(v) else None)
    raw_stripped = out["referee"].map(lambda v: clean_text(v) if pd.notna(v) else None)
    stats["referee_names_changed"] = int((raw_stripped.fillna("") != ref_clean.fillna("")).sum())
    stats["referees_missing"] = int(ref_clean.isna().sum())
    out["referee"] = ref_clean
    return out, stats


def build_team_registry(df: pd.DataFrame) -> pd.DataFrame:
    """One row per canonical team_id with country, leagues played and match counts."""
    home = df[["home_team_id", "home_team", "country", "continent", "league_code", "tier", "season_start_year", "date"]].rename(
        columns={"home_team_id": "team_id", "home_team": "team_name"})
    away = df[["away_team_id", "away_team", "country", "continent", "league_code", "tier", "season_start_year", "date"]].rename(
        columns={"away_team_id": "team_id", "away_team": "team_name"})
    long = pd.concat([home, away], ignore_index=True)
    g = long.groupby("team_id")
    reg = pd.DataFrame({
        "team_name": g["team_name"].first(),
        "country": g["country"].first(),
        "continent": g["continent"].first(),
        "leagues": g["league_code"].apply(lambda s: "|".join(sorted(s.unique()))),
        "tier_min": g["tier"].min().astype(int),
        "tier_max": g["tier"].max().astype(int),
        "first_season": g["season_start_year"].min().astype(int),
        "last_season": g["season_start_year"].max().astype(int),
        "first_date": g["date"].min(),
        "last_date": g["date"].max(),
        "n_matches": g.size().astype(int),
    }).reset_index()
    return reg.sort_values(["country", "team_name"]).reset_index(drop=True)


def build_team_season_lineage(df: pd.DataFrame, pyramids: dict[str, list[str]]) -> pd.DataFrame:
    """Team x league x season table with promotion / relegation transition flags.

    A transition compares a team's tier in consecutive seasons (start_year - 1) inside the
    same multi-tier pyramid.  For single-tier leagues the transition simply records
    whether the club was present in the same league the previous season.
    """
    home = df[["home_team_id", "home_team", "country", "continent", "league_code", "tier", "season_label", "season_start_year"]].rename(
        columns={"home_team_id": "team_id", "home_team": "team_name"})
    away = df[["away_team_id", "away_team", "country", "continent", "league_code", "tier", "season_label", "season_start_year"]].rename(
        columns={"away_team_id": "team_id", "away_team": "team_name"})
    long = pd.concat([home, away], ignore_index=True)
    counts = long.groupby(["team_id", "league_code", "season_label", "season_start_year", "team_name", "country", "continent", "tier"]).size().reset_index(name="n_matches")
    pyramid_of = {code: pyr for pyr, codes in pyramids.items() for code in codes}
    counts["pyramid"] = counts["league_code"].map(pyramid_of).fillna(counts["country"].str.lower())
    multi_tier_pyramids = {p for p, codes in pyramids.items() if len(codes) > 1}
    counts["is_multi_tier"] = counts["pyramid"].isin(multi_tier_pyramids)

    rows = []
    for (_country, _team_id), g in counts.groupby(["country", "team_id"], sort=False):
        g = g.sort_values(["season_start_year", "league_code"])
        # if a team somehow has two leagues in one season, keep the primary (most matches)
        g = g.sort_values(["season_start_year", "n_matches"], ascending=[True, False]).drop_duplicates(["season_start_year"], keep="first")
        prev_by_year = dict(zip(g["season_start_year"], g["tier"]))
        leagues_by_year = dict(zip(g["season_start_year"], g["league_code"]))
        for r in g.itertuples(index=False):
            prev_tier = prev_by_year.get(r.season_start_year - 1)
            prev_league = leagues_by_year.get(r.season_start_year - 1)
            if prev_tier is None:
                transition = "new"
                prev_tier_out = np.nan
            elif r.tier < prev_tier:
                transition = "promoted"
                prev_tier_out = int(prev_tier)
            elif r.tier > prev_tier:
                transition = "relegated"
                prev_tier_out = int(prev_tier)
            else:
                transition = "stayed"
                prev_tier_out = int(prev_tier)
            rows.append(dict(
                team_id=r.team_id, team_name=r.team_name, country=r.country, continent=r.continent,
                pyramid=r.pyramid, is_multi_tier=bool(r.is_multi_tier), league_code=r.league_code,
                tier=int(r.tier), season_label=r.season_label, season_start_year=int(r.season_start_year),
                n_matches=int(r.n_matches), prev_tier=prev_tier_out, prev_league=prev_league,
                transition=transition,
                is_new_to_league=bool(prev_league != r.league_code),
                is_newly_promoted=bool(transition == "promoted"),
                is_newly_relegated=bool(transition == "relegated"),
            ))
    lin = pd.DataFrame(rows)
    return lin.sort_values(["country", "team_id", "season_start_year"]).reset_index(drop=True)
