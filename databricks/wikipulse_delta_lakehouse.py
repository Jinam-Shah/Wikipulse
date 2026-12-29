# Databricks notebook source
# MAGIC %md
# MAGIC # WikiPulse on Databricks: Delta Lake medallion + large-scale features
# MAGIC
# MAGIC Phase 7 of [WikiPulse](https://github.com/Jinam-Shah/Wikipulse). Runs on **Databricks
# MAGIC Free Edition** (serverless, Python) and, unchanged, on local Spark + Delta Lake (used by
# MAGIC the project's own test).
# MAGIC
# MAGIC | Step | What it shows |
# MAGIC |---|---|
# MAGIC | 1. Unpack | the hourly raw Parquet bundle exported by `python -m wikipulse.lake bundle` |
# MAGIC | 2. Bronze | PySpark read of Hive-partitioned Parquet; idempotent reload per day (`replaceWhere`) |
# MAGIC | 3. Silver | **MERGE** upsert on `event_id` (re-running never duplicates), liquid clustering, change data feed |
# MAGIC | 4. Gold | hourly page activity (**MERGE**) and daily wiki summary |
# MAGIC | 5. Time travel | `DESCRIBE HISTORY`, `VERSION AS OF`, the change feed between versions |
# MAGIC | 6. OPTIMIZE | compaction and clustering of silver |
# MAGIC | 7. Features | the vandalism model's labels and point-in-time features built with Spark window functions |
# MAGIC
# MAGIC **Data:** English Wikipedia edit metadata from Wikimedia EventStreams. Wikipedia content
# MAGIC is licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Usernames
# MAGIC appear only as they do publicly on Wikipedia, and nothing here judges individuals.
# MAGIC
# MAGIC **Setup (once):** run cell 0, upload the `wikipulse_raw_*.zip` from
# MAGIC `python -m wikipulse.lake bundle` into the volume's `uploads/` folder
# MAGIC (Catalog -> workspace -> wikipulse -> raw -> *Upload to this volume*), then **Run all**.

# COMMAND ----------

# 0. Parameters. On Databricks they're notebook widgets; locally they come from env vars.
import json
import os
import shutil
import time
import zipfile
from pathlib import Path

from pyspark.sql import Window
from pyspark.sql import functions as F

try:
    dbutils.widgets.text("catalog", "workspace")  # noqa: F821  (Databricks global)
    dbutils.widgets.text("schema", "wikipulse")  # noqa: F821
    dbutils.widgets.text("label_window_hours", "6")  # noqa: F821
    CATALOG = dbutils.widgets.get("catalog")  # noqa: F821
    SCHEMA = dbutils.widgets.get("schema")  # noqa: F821
    LABEL_WINDOW_H = float(dbutils.widgets.get("label_window_hours"))  # noqa: F821
    ON_DATABRICKS = True
except NameError:  # local Spark (tests)
    CATALOG = None
    SCHEMA = os.environ.get("WIKIPULSE_DBX_SCHEMA", "wikipulse")
    LABEL_WINDOW_H = float(os.environ.get("WIKIPULSE_DBX_LABEL_WINDOW_HOURS", "6"))
    ON_DATABRICKS = False

spark = spark  # noqa: F821,PLW0127  (Databricks / test harness provide `spark`)


def table(name: str) -> str:
    return f"{CATALOG}.{SCHEMA}.{name}" if CATALOG else f"{SCHEMA}.{name}"


if ON_DATABRICKS:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{SCHEMA}")
    spark.sql(f"CREATE VOLUME IF NOT EXISTS {CATALOG}.{SCHEMA}.raw")
    VOLUME = f"/Volumes/{CATALOG}/{SCHEMA}/raw"
else:
    spark.sql(f"CREATE DATABASE IF NOT EXISTS {SCHEMA}")
    VOLUME = os.environ["WIKIPULSE_DBX_VOLUME"]

BRONZE, SILVER = table("bronze_edits"), table("silver_edits")
GOLD_PAGE_HOURLY, GOLD_WIKI_DAILY = table("gold_page_hourly"), table("gold_wiki_daily")
FEATURES = table("gold_training_features")
Path(VOLUME, "uploads").mkdir(parents=True, exist_ok=True)
print(f"volume={VOLUME}  tables={BRONZE}, {SILVER}, ...  label window={LABEL_WINDOW_H} h")

# COMMAND ----------

# 1. Unpack uploaded bundles into the volume (Hive layout: edits/date=.../hour=.../).
uploads = sorted(Path(VOLUME, "uploads").glob("wikipulse_raw_*.zip"))
for z in uploads:
    with zipfile.ZipFile(z) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        members = [m for m in zf.namelist() if m.endswith(".parquet")]
        for m in members:
            dest = Path(VOLUME, m)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    done = Path(VOLUME, "uploads", "done")
    done.mkdir(exist_ok=True)
    shutil.move(str(z), str(done / z.name))
    print(f"unpacked {z.name}: {manifest['hours']} hours, {manifest['rows']} rows")
if not uploads:
    print("no new bundles in uploads/ (already unpacked ones are in uploads/done/)")

# COMMAND ----------

# 2. BRONZE: raw Parquet -> Delta, partitioned by day. Re-running reloads the same days
# (replaceWhere), so it's idempotent: files present in the volume define the content.
t0 = time.time()
raw = (
    # Partition discovery (date=..., hour=...). mergeSchema: hours exported before Phase 7
    # lack parent_rev_sha1, so the column must come from the newer files' schema.
    spark.read.option("mergeSchema", "true")
    .parquet(f"{VOLUME}/edits")
    .withColumn("event_date", F.to_date("date"))
    .withColumn("_source_file", F.col("_metadata.file_path"))
    .withColumn("_bronze_loaded_at", F.current_timestamp())
    .drop("date", "hour")
)
days = [r.event_date for r in raw.select("event_date").distinct().collect()]
day_list = ", ".join(f"'{d}'" for d in sorted(days))
(
    raw.write.format("delta")
    .mode("overwrite")
    .option("replaceWhere", f"event_date IN ({day_list})")
    .option("mergeSchema", "true")
    .partitionBy("event_date")
    .saveAsTable(BRONZE)
)
bronze_rows = spark.table(BRONZE).count()
print(f"bronze: {bronze_rows:,} rows over {len(days)} days in {time.time() - t0:.1f}s")

# COMMAND ----------

# 3. SILVER: deduplicated, typed, derived columns. MERGE on event_id = idempotent upsert:
# new edits are inserted, a re-sent edit with newer data updates its row, and an
# identical re-run changes nothing.
spark.sql(
    f"""
    CREATE TABLE IF NOT EXISTS {SILVER} (
        event_id STRING, wiki STRING, page_id BIGINT, page_title STRING, namespace INT,
        change_kind STRING, revision_id BIGINT, parent_revision_id BIGINT,
        rev_sha1 STRING, parent_rev_sha1 STRING, user_name STRING, user_type STRING,
        is_bot BOOLEAN, is_anon BOOLEAN, user_edit_count INT, account_age_days INT,
        comment STRING, comment_length INT, is_minor BOOLEAN, bytes_old INT, bytes_new INT,
        bytes_delta BIGINT, is_revert BOOLEAN, revert_kind STRING, ts TIMESTAMP,
        event_hour TIMESTAMP, processed_at TIMESTAMP
    ) USING DELTA
    CLUSTER BY (wiki, page_id)
    TBLPROPERTIES (delta.enableChangeDataFeed = true)
    """
)
latest = Window.partitionBy("event_id").orderBy(F.col("processed_at").desc())
src = (
    spark.table(BRONZE)
    .withColumn("_rn", F.row_number().over(latest))
    .where("_rn = 1")
    .select(
        "event_id",
        "wiki",
        "page_id",
        "page_title",
        "namespace",
        "change_kind",
        "revision_id",
        "parent_revision_id",
        "rev_sha1",
        "parent_rev_sha1",
        "user_name",
        F.when(F.col("is_bot"), "bot")
        .when(F.col("is_anon"), "anon")
        .otherwise("registered")
        .alias("user_type"),
        "is_bot",
        "is_anon",
        "user_edit_count",
        F.when(F.col("user_registered_at").isNull(), None)
        .otherwise(F.greatest(F.datediff("ts", "user_registered_at"), F.lit(0)))
        .cast("int")
        .alias("account_age_days"),
        "comment",
        F.coalesce(F.length("comment"), F.lit(0)).cast("int").alias("comment_length"),
        "is_minor",
        "bytes_old",
        "bytes_new",
        (F.coalesce("bytes_new", F.lit(0)) - F.coalesce("bytes_old", F.lit(0)))
        .cast("bigint")
        .alias("bytes_delta"),
        F.col("revert_kind").isNotNull().alias("is_revert"),
        "revert_kind",
        "ts",
        F.date_trunc("hour", "ts").alias("event_hour"),
        "processed_at",
    )  # fmt: skip
)
src.createOrReplaceTempView("silver_source")
t0 = time.time()
spark.sql(
    f"""
    MERGE INTO {SILVER} t USING silver_source s ON t.event_id = s.event_id
    WHEN MATCHED AND s.processed_at > t.processed_at THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
    """
)
m = spark.sql(f"DESCRIBE HISTORY {SILVER} LIMIT 1").select("operationMetrics").first()[0]
inserted, updated = int(m.get("numTargetRowsInserted", 0)), int(m.get("numTargetRowsUpdated", 0))
unchanged = int(m.get("numSourceRows", 0)) - inserted - updated
print(
    f"silver MERGE in {time.time() - t0:.1f}s: "
    f"inserted={inserted} updated={updated} unchanged={unchanged}"
)

# COMMAND ----------

# 4. GOLD: per-page hourly activity (MERGE) and a daily wiki summary.
spark.sql(
    f"""
    CREATE TABLE IF NOT EXISTS {GOLD_PAGE_HOURLY} (
        wiki STRING, page_id BIGINT, hour_start TIMESTAMP, page_title STRING, edits BIGINT,
        distinct_editors BIGINT, bot_edits BIGINT, anon_edits BIGINT, reverts BIGINT,
        bytes_delta BIGINT
    ) USING DELTA CLUSTER BY (hour_start)
    """
)
spark.table(SILVER).groupBy("wiki", "page_id", F.col("event_hour").alias("hour_start")).agg(
    F.max_by("page_title", "ts").alias("page_title"),
    F.count("*").alias("edits"),
    F.countDistinct(F.coalesce("user_name", F.concat(F.lit("hidden:"), "event_id"))).alias(
        "distinct_editors"
    ),
    F.sum(F.col("is_bot").cast("int")).cast("bigint").alias("bot_edits"),
    F.sum(F.col("is_anon").cast("int")).cast("bigint").alias("anon_edits"),
    F.sum(F.col("is_revert").cast("int")).cast("bigint").alias("reverts"),
    F.sum("bytes_delta").cast("bigint").alias("bytes_delta"),
).createOrReplaceTempView("page_hourly_source")
spark.sql(
    f"""
    MERGE INTO {GOLD_PAGE_HOURLY} t USING page_hourly_source s
    ON t.wiki = s.wiki AND t.page_id = s.page_id AND t.hour_start = s.hour_start
    WHEN MATCHED AND (t.edits <> s.edits OR t.reverts <> s.reverts) THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
    """
)
spark.sql(
    f"""
    CREATE OR REPLACE TABLE {GOLD_WIKI_DAILY} USING DELTA AS
    SELECT wiki, CAST(ts AS DATE) AS activity_date, count(*) AS edits,
           count(DISTINCT page_id) AS active_pages,
           round(avg(CAST(is_bot AS INT)), 4) AS bot_share,
           round(avg(CAST(is_anon AS INT)), 4) AS anon_share,
           round(avg(CAST(is_revert AS INT)), 4) AS revert_share,
           sum(CASE WHEN change_kind = 'create' THEN 1 ELSE 0 END) AS new_pages
    FROM {SILVER} GROUP BY wiki, CAST(ts AS DATE)
    """
)
spark.table(GOLD_WIKI_DAILY).orderBy("activity_date").show(truncate=False)

# COMMAND ----------

# 5. TIME TRAVEL: every write is a table version. Read an older version, and ask the
# change data feed exactly what the latest MERGE changed.
history = spark.sql(f"DESCRIBE HISTORY {SILVER}").select("version", "timestamp", "operation")
history.orderBy("version").show(truncate=False)
versions = [r.version for r in history.collect()]
latest_v, first_v = max(versions), min(versions)
for v in sorted({first_v, latest_v}):
    n = spark.read.option("versionAsOf", v).table(SILVER).count()
    print(f"silver VERSION AS OF {v}: {n:,} rows")
if latest_v > first_v:
    changes = (
        spark.read.format("delta")
        .option("readChangeFeed", "true")
        .option("startingVersion", latest_v)
        .table(SILVER)
        .groupBy("_change_type")
        .count()
    )
    print(f"changes in version {latest_v} (empty = that write changed nothing):")
    changes.show()

# COMMAND ----------

# 6. OPTIMIZE: compact small files and apply liquid clustering (wiki, page_id).
before = spark.sql(f"DESCRIBE DETAIL {SILVER}").select("numFiles").first()[0]
spark.sql(f"OPTIMIZE {SILVER}")
after = spark.sql(f"DESCRIBE DETAIL {SILVER}").select("numFiles").first()[0]
print(f"silver files: {before} -> {after} after OPTIMIZE")

# COMMAND ----------

# 7. FEATURES AT SCALE: the vandalism model's label and point-in-time features in Spark.
# Same definitions as wikipulse/ml/labels.py and features.py (subset), so the training
# set can be rebuilt over far more history than a laptop holds.
W = int(LABEL_WINDOW_H * 3600)
e = spark.table(SILVER).withColumn("t", F.col("ts").cast("long"))

# Label: a later edit R on the page (within the window) that restores the content hash
# the page had before edit E0 reverts every edit from E0 up to R. As in labels.py: E0 is
# the MOST RECENT edit made on that state (max revision_id), at most 15 edits are counted
# per revert (MediaWiki's depth), and content-free "null" edits never count as reverts.
page_rank = Window.partitionBy("wiki", "page_id").orderBy("revision_id")
e = e.withColumn("page_rn", F.row_number().over(page_rank))
reverts = (
    e.alias("e0")
    .join(
        e.alias("r"),
        (F.col("r.wiki") == F.col("e0.wiki"))
        & (F.col("r.page_id") == F.col("e0.page_id"))
        & (F.col("r.rev_sha1") == F.col("e0.parent_rev_sha1"))
        & (F.col("r.rev_sha1") != F.col("r.parent_rev_sha1"))
        & (F.col("r.revision_id") > F.col("e0.revision_id")),
    )
    .groupBy(
        "e0.wiki", "e0.page_id", F.col("r.revision_id").alias("r_rev"),
        F.col("r.t").alias("r_t"), F.col("r.page_rn").alias("r_rn"),
    )
    .agg(F.max("e0.revision_id").alias("start_rev"))
)  # fmt: skip
reverted = (
    e.alias("x")
    .join(
        reverts.alias("v"),
        (F.col("x.wiki") == F.col("v.wiki"))
        & (F.col("x.page_id") == F.col("v.page_id"))
        & (F.col("x.revision_id") >= F.col("v.start_rev"))
        & (F.col("x.revision_id") < F.col("v.r_rev"))
        & (F.col("x.page_rn") >= F.col("v.r_rn") - 15)
        & (F.col("v.r_t") - F.col("x.t") <= W),
    )
    .groupBy("x.event_id")
    .agg(F.min("v.r_t").alias("reverted_at_t"))
)

by_user = lambda secs: (  # noqa: E731
    Window.partitionBy("wiki", "user_name").orderBy("t").rangeBetween(-secs, -1)
)
by_page = lambda secs: (  # noqa: E731
    Window.partitionBy("wiki", "page_id").orderBy("t").rangeBetween(-secs, -1)
)
page_order = Window.partitionBy("wiki", "page_id").orderBy("t", "revision_id")
data_end = e.agg(F.max("t")).first()[0]

features = (
    e.join(reverted, "event_id", "left")
    .withColumn("label_reverted", F.col("reverted_at_t").isNotNull().cast("int"))
    .withColumn("user_edits_1h", F.count("*").over(by_user(3600)))
    .withColumn("user_edits_24h", F.count("*").over(by_user(86400)))
    .withColumn("page_edits_1h", F.count("*").over(by_page(3600)))
    .withColumn("page_edits_24h", F.count("*").over(by_page(86400)))
    .withColumn("page_reverts_24h", F.sum(F.col("is_revert").cast("int")).over(by_page(86400)))
    .withColumn(
        "log_secs_since_page_edit",
        F.log1p(F.coalesce(F.col("t") - F.lag("t").over(page_order), F.lit(30 * 86400))),
    )
    .withColumn(
        "prev_page_editor_same",
        (F.lag("user_name").over(page_order) == F.col("user_name")).cast("int"),
    )
    .withColumn("log_user_edit_count", F.log1p(F.coalesce("user_edit_count", F.lit(0))))
    .withColumn("log_account_age_days", F.log1p(F.coalesce("account_age_days", F.lit(0))))
    .withColumn("log_abs_bytes_delta", F.log1p(F.abs("bytes_delta")))
    .withColumn("comment_empty", (F.col("comment_length") == 0).cast("int"))
    .withColumn("hour_of_day", F.hour("ts"))
    # Only edits whose label window has fully passed are usable for training.
    .where(F.col("t") <= F.lit(data_end - W))
    .select(
        "event_id",
        "wiki",
        "page_id",
        "revision_id",
        "ts",
        "label_reverted",
        F.col("is_anon").cast("int").alias("is_anon"),
        F.col("is_bot").cast("int").alias("is_bot"),
        F.col("is_minor").cast("int").alias("is_minor"),
        F.col("is_revert").cast("int").alias("is_revert_edit"),
        "log_user_edit_count",
        "log_account_age_days",
        "bytes_delta",
        "log_abs_bytes_delta",
        "comment_length",
        "comment_empty",
        "hour_of_day",
        F.coalesce("user_edits_1h", F.lit(0)).alias("user_edits_1h"),
        F.coalesce("user_edits_24h", F.lit(0)).alias("user_edits_24h"),
        "page_edits_1h",
        "page_edits_24h",
        F.coalesce("page_reverts_24h", F.lit(0)).alias("page_reverts_24h"),
        "log_secs_since_page_edit",
        F.coalesce("prev_page_editor_same", F.lit(0)).alias("prev_page_editor_same"),
    )  # fmt: skip
)
t0 = time.time()
features.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(
    FEATURES
)
stats = (
    spark.table(FEATURES)
    .agg(F.count("*").alias("rows"), F.avg("label_reverted").alias("revert_rate"))
    .first()
)
print(
    f"training features: {stats.rows:,} rows, reverted share {stats.revert_rate:.4f}, "
    f"built in {time.time() - t0:.1f}s"
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Summary
# MAGIC Row counts and versions of every table this notebook maintains. Re-running the
# MAGIC whole notebook on the same files leaves the counts unchanged (MERGE and replaceWhere are
# MAGIC idempotent) and adds new table versions you can time-travel to.

# COMMAND ----------

summary = [
    (name, spark.table(name).count(), spark.sql(f"DESCRIBE HISTORY {name}").count())
    for name in (BRONZE, SILVER, GOLD_PAGE_HOURLY, GOLD_WIKI_DAILY, FEATURES)
]
spark.createDataFrame(summary, "table string, rows long, versions long").show(truncate=False)
