"""Run the Databricks notebook on local Spark + Delta Lake (for tests and CI).

    pip install -e ".[spark]"
    python databricks/run_local.py --bundle exports/wikipulse_raw_*.zip --work /tmp/dbx

The notebook detects it's not on Databricks (no `dbutils`) and uses a local "volume"
folder and the default Spark catalog. Everything else - MERGE, time travel, change data
feed, OPTIMIZE with liquid clustering, window-function features - is the same code that
runs on Databricks.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

NOTEBOOK = Path(__file__).with_name("wikipulse_delta_lakehouse.py")


def make_spark(work: Path):
    from delta import configure_spark_with_delta_pip
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName("wikipulse-dbx-local")
        .master("local[*]")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
        .config("spark.sql.warehouse.dir", str(work / "warehouse"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.extraJavaOptions", f"-Dderby.system.home={work / 'derby'}")
    )
    spark = configure_spark_with_delta_pip(builder).enableHiveSupport().getOrCreate()
    # The local Hive metastore can't store Delta's schemas and logs a harmless ERROR on
    # every table replace (Databricks uses Unity Catalog, so it never happens there).
    jvm = spark.sparkContext._jvm
    level = jvm.org.apache.logging.log4j.Level
    configurator = jvm.org.apache.logging.log4j.core.config.Configurator
    configurator.setLevel("org.apache.hadoop.hive.metastore.HiveAlterHandler", level.OFF)
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def run_notebook(spark, volume: Path, schema: str = "wikipulse") -> dict:
    os.environ["WIKIPULSE_DBX_VOLUME"] = str(volume)
    os.environ["WIKIPULSE_DBX_SCHEMA"] = schema
    scope = {"spark": spark, "__name__": "__wikipulse_notebook__"}
    exec(compile(NOTEBOOK.read_text(encoding="utf-8"), str(NOTEBOOK), "exec"), scope)
    return scope


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--bundle", nargs="*", default=[], help="bundle zip(s) to 'upload' first")
    p.add_argument("--work", default="dbx-local", help="working folder (volume + warehouse)")
    args = p.parse_args(argv)
    work = Path(args.work).resolve()
    volume = work / "volume"
    (volume / "uploads").mkdir(parents=True, exist_ok=True)
    for b in args.bundle:
        shutil.copy(b, volume / "uploads")
    spark = make_spark(work)
    try:
        run_notebook(spark, volume)
    finally:
        spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
