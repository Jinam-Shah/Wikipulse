"""The Databricks notebook on local Spark + Delta: runs, is idempotent, labels match Python.

Needs `pip install -e ".[spark]"` and Java 17+. Run with:  pytest -m spark
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.spark
pytest.importorskip("pyspark")
pytest.importorskip("delta")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "databricks"))


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    """8 hours of synthetic edits, written as raw hourly Parquet and zipped like
    `python -m wikipulse.lake bundle` does (no database needed)."""
    import pandas as pd
    import pyarrow as pa

    from wikipulse.devtools.sample import generate
    from wikipulse.lake.bundle import make_bundle
    from wikipulse.lake.export import write_hour
    from wikipulse.lake.paths import LakePaths
    from wikipulse.lake.schemas import RAW_EDITS

    tmp = tmp_path_factory.mktemp("dbx")
    end = datetime(2026, 11, 9, 12, tzinfo=UTC)
    events = generate(8, end, edits_per_hour=400, seed=21)
    df = pd.DataFrame([e.model_dump() for e in events])
    for col in ("ts", "event_dt", "ingested_at", "user_registered_at"):
        df[col] = pd.to_datetime(df[col], utc=True)
    df["processed_at"] = df["ingested_at"]
    df["revert_kind"] = None
    df["risk_score"] = None
    df["model_version"] = None
    paths = LakePaths.at(tmp / "lake")
    hours = [end - timedelta(hours=h) for h in range(8, 0, -1)]
    for h in hours:
        part = df[(df["ts"] >= h) & (df["ts"] < h + timedelta(hours=1))]
        write_hour(paths, h, pa.Table.from_pandas(part[RAW_EDITS.names], schema=RAW_EDITS))
    b = make_bundle(paths, hours, tmp / "exports")
    assert b.rows == len(df) and b.hours == 8
    return {"zip": b.path, "events": df, "tmp": tmp}


@pytest.fixture(scope="module")
def spark(bundle):
    from run_local import make_spark

    s = make_spark(bundle["tmp"] / "work")
    yield s
    s.stop()


def test_notebook_builds_every_table_idempotently_with_python_identical_labels(spark, bundle):
    import shutil

    from run_local import run_notebook

    from wikipulse.ml.labels import find_reverts

    volume = bundle["tmp"] / "work" / "volume"
    (volume / "uploads").mkdir(parents=True, exist_ok=True)
    shutil.copy(bundle["zip"], volume / "uploads")
    n = len(bundle["events"])

    run_notebook(spark, volume)
    counts = {t: spark.table(f"wikipulse.{t}").count() for t in (
        "bronze_edits", "silver_edits", "gold_page_hourly", "gold_wiki_daily",
        "gold_training_features")}  # fmt: skip
    assert counts["bronze_edits"] == counts["silver_edits"] == n
    assert counts["gold_page_hourly"] > 0 and counts["gold_training_features"] > 0
    assert (volume / "uploads" / "done" / bundle["zip"].name).exists()

    # Second run on the same files: nothing new, nothing duplicated.
    run_notebook(spark, volume)
    again = {t: spark.table(f"wikipulse.{t}").count() for t in counts}
    assert again == counts
    last_merge = (
        spark.sql("DESCRIBE HISTORY wikipulse.silver_edits")
        .where("operation = 'MERGE'")
        .orderBy("version", ascending=False)
        .first()
    )
    assert last_merge.operationMetrics["numTargetRowsInserted"] == "0"
    # Time travel: the first MERGE version holds every row.
    first_merge = (
        spark.sql("DESCRIBE HISTORY wikipulse.silver_edits")
        .where("operation = 'MERGE'")
        .orderBy("version")
        .first()
        .version
    )
    assert (
        spark.read.option("versionAsOf", first_merge).table("wikipulse.silver_edits").count() == n
    )

    # Labels built in Spark equal the Python labeller's, edit for edit.
    spark_labels = (
        spark.table("wikipulse.gold_training_features")
        .select("event_id", "label_reverted")
        .toPandas()
        .set_index("event_id")["label_reverted"]
    )
    python_labels = find_reverts(bundle["events"], timedelta(hours=6)).reverted_at.notna()
    common = spark_labels.index
    assert spark_labels.sum() > 0
    assert (spark_labels.loc[common].astype(bool) == python_labels.loc[common]).all()
