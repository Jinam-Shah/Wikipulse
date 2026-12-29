"""An Iceberg table created before a column existed gains it in place (Phase 7 adds
parent_rev_sha1 to bronze); old rows read it as null and nothing is rewritten."""

from __future__ import annotations

import zipfile
from datetime import UTC, datetime

import pyarrow as pa

from wikipulse.lake.iceberg import TABLES, ensure_tables
from wikipulse.lake.paths import LakePaths, load_catalog
from wikipulse.lake.schemas import BRONZE_EDITS


def test_existing_table_gains_new_column(tmp_path):
    paths = LakePaths.at(tmp_path / "lake")
    catalog = load_catalog(paths)
    old_schema = pa.schema([f for f in BRONZE_EDITS if f.name != "parent_rev_sha1"])
    catalog.create_namespace_if_not_exists("bronze")
    old = catalog.create_table("bronze.edits", schema=old_schema)
    old.append(pa.Table.from_pylist([], schema=old_schema))
    snapshots_before = len(old.metadata.snapshots)

    tables = ensure_tables(catalog)
    bronze = tables["bronze.edits"]
    assert "parent_rev_sha1" in bronze.schema().column_names
    assert len(bronze.metadata.snapshots) == snapshots_before  # schema change only
    assert set(tables) == set(TABLES)


def test_bundle_keeps_the_hive_layout(tmp_path):
    from wikipulse.lake.bundle import make_bundle
    from wikipulse.lake.export import write_hour
    from wikipulse.lake.schemas import RAW_EDITS

    paths = LakePaths.at(tmp_path / "lake")
    hour = datetime(2026, 11, 9, 5, tzinfo=UTC)
    write_hour(paths, hour, pa.Table.from_pylist([], schema=RAW_EDITS))
    b = make_bundle(paths, [hour, datetime(2026, 11, 9, 6, tzinfo=UTC)], tmp_path / "out")
    assert b.hours == 1 and b.rows == 0
    names = zipfile.ZipFile(b.path).namelist()
    assert "edits/date=2026-11-09/hour=05/edits.parquet" in names
    assert "manifest.json" in names
