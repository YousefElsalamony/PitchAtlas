"""Pure-football terminology firewall and medallion column contracts."""

from __future__ import annotations

import re

import pandas as pd
import pyarrow.parquet as pq
import pytest

from pitchatlas.features.causal_store import AUDIT_COLUMNS, FEATURE_COLUMNS, KEY_COLUMNS
from pitchatlas.ingest.contracts import (
    ALLOWED_DERIVED_PREFIXES,
    SILVER_COLUMNS,
    SILVER_SCHEMA,
    assert_pure_football_columns,
    find_forbidden_columns,
    forbidden_pattern,
    forbidden_terms,
    scan_repository_terminology,
    validate_silver,
)


def test_forbidden_terms_are_decoded_dynamically():
    terms = forbidden_terms()
    assert len(terms) >= 30
    assert len({t.lower() for t in terms}) == len(terms)
    singular = "".join(chr(c) for c in (98, 101, 116))
    assert singular in terms
    pattern = forbidden_pattern()
    for term in terms[:8]:
        assert pattern.search(f"prefix {term.upper()} suffix")
    # word boundaries: a term embedded in an unrelated word must not fire
    embedded = "alpha" + singular + "ical"
    assert pattern.search(embedded) is None
    assert isinstance(pattern, re.Pattern)


def test_repository_terminology_scan_is_clean(root):
    result = scan_repository_terminology(root, include_artifacts=True)
    assert result["n_files_scanned"] >= 90
    assert result["n_hits"] == 0, result["hits"][:10]


def test_app_and_assets_have_no_forbidden_terms(root):
    pat = forbidden_pattern()
    for path in [root / "app" / "api.py", root / "app" / "dashboard.py", root / "app" / "assets" / "components.py",
                 root / "app" / "assets" / "styles.css"]:
        text = path.read_text(encoding="utf-8")
        matches = [m.group(0) for m in pat.finditer(text)]
        assert matches == [], f"{path.name}: {matches[:5]}"


def test_every_parquet_schema_has_zero_forbidden_columns(root, cfg):
    parquet_files = sorted((root / cfg.paths.artifacts_dir).rglob("*.parquet"))
    assert len(parquet_files) >= 30
    failures = []
    for path in parquet_files:
        cols = pq.ParquetFile(path).schema_arrow.names
        hits = find_forbidden_columns(cols)
        if hits:
            failures.append((path.name, hits))
    assert failures == []


def test_strict_silver_whitelist_and_derived_prefix_contract(root, cfg):
    silver_cols = pq.ParquetFile(root / cfg.artifact("silver", "matches.parquet")).schema_arrow.names
    assert silver_cols == SILVER_COLUMNS
    assert len(SILVER_COLUMNS) == 33

    empty = pd.DataFrame(columns=silver_cols)
    assert_pure_football_columns(empty, table="silver")

    extra = empty.assign(extra_unlisted="x")
    with pytest.raises(ValueError, match="whitelist"):
        assert_pure_football_columns(extra, table="silver")

    for rel in ("gold/matches_enriched.parquet", "features/features.parquet", "features/targets.parquet"):
        cols = pq.ParquetFile(root / cfg.artifact(*rel.split("/"))).schema_arrow.names
        assert find_forbidden_columns(cols) == []
        assert_pure_football_columns(pd.DataFrame(columns=cols), table=rel.split("/")[0])

    derived_bad = pd.DataFrame(columns=["elo_ok", "zzz_unapproved_column"])
    with pytest.raises(ValueError, match="derived pure-football whitelist"):
        assert_pure_football_columns(derived_bad, table="gold")

    banned_name = forbidden_terms()[0]
    with pytest.raises(ValueError, match="non-football"):
        assert_pure_football_columns(pd.DataFrame(columns=[banned_name]), table="gold")

    assert len(ALLOWED_DERIVED_PREFIXES) >= 50


def test_feature_key_audit_and_feature_column_contract(root, cfg):
    cols = pq.ParquetFile(root / cfg.artifact("features", "features.parquet")).schema_arrow.names
    assert cols[: len(KEY_COLUMNS)] == KEY_COLUMNS
    assert cols[len(KEY_COLUMNS): len(KEY_COLUMNS) + len(AUDIT_COLUMNS)] == AUDIT_COLUMNS
    assert cols[len(KEY_COLUMNS) + len(AUDIT_COLUMNS):] == FEATURE_COLUMNS
    assert len(FEATURE_COLUMNS) == 59
    assert len(set(cols)) == len(cols) == 73


def test_validate_silver_pandera_schema_passes(silver):
    validated = validate_silver(silver)
    assert len(validated) == 296196
    assert len(SILVER_SCHEMA.columns) == 33
    assert SILVER_SCHEMA.strict is True

    broken = silver.head(25).copy()
    broken.loc[broken.index[0], "ftr"] = "X"
    from pandera.errors import SchemaErrors

    with pytest.raises(SchemaErrors):
        SILVER_SCHEMA.validate(broken, lazy=True)


def test_reports_and_readme_have_no_forbidden_terms(root, cfg):
    pat = forbidden_pattern()
    report = root / cfg.report("PITCHATLAS_RESEARCH_REPORT.md")
    texts = [report.read_text(encoding="utf-8")]
    manifest = root / cfg.report("figures_manifest.json")
    texts.append(manifest.read_text(encoding="utf-8"))
    readme = root / "README.md"
    if readme.exists():
        texts.append(readme.read_text(encoding="utf-8"))
    for text in texts:
        assert pat.search(text) is None
