# Running the Delta Lake notebook on Databricks Free Edition

Phase 7. The notebook [`databricks/wikipulse_delta_lakehouse.py`](../databricks/wikipulse_delta_lakehouse.py)
rebuilds WikiPulse's history as Delta Lake tables with PySpark: bronze, silver (MERGE),
gold, time travel, OPTIMIZE, and the vandalism model's training features at scale.

**Cost:** Databricks Free Edition is free with no credit card, serverless-only, for
non-commercial use, with a daily compute quota (if you exceed it, compute pauses until
the next day and nothing is deleted). Checked on the official
[Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)
page (updated 2026-10-18) and
[serverless limitations](https://docs.databricks.com/aws/en/compute/serverless/limitations)
(updated 2026-11-05).

## 1. Make a data bundle on your machine

The bundle is the lake's raw hourly Parquet files (built by the hourly Airflow DAG, or by
`python -m wikipulse.lake run`), zipped:

```bash
docker compose run --rm dev python -m wikipulse.lake bundle --hours 96
```

It prints the zip's name, hours, rows and size; the file lands in `exports\` in your project
folder. More hours means more history: Postgres keeps 7 days, so `--hours 168` is the
most a bundle can hold unless the lake was built earlier.

## 2. Sign up and import the notebook

1. Create an account at https://www.databricks.com/learn/free-edition (email, Google or
   Microsoft sign-in; no card).
2. **Workspace** -> your user folder -> **Import** -> **File** -> choose
   `databricks/wikipulse_delta_lakehouse.py` from the repo. It opens as a notebook with
   11 cells.
3. Attach it to **Serverless** compute (top right).

## 3. Create the volume, upload, run

1. Run **cell 0** only. It creates the schema `workspace.wikipulse`, the volume `raw`, and
   the `uploads/` folder.
2. **Catalog** -> `workspace` -> `wikipulse` -> **Volumes** -> `raw` -> open `uploads` ->
   **Upload to this volume** -> pick the zip from step 1.
3. **Run all**. Expect a few minutes for 4 days of English Wikipedia (about 500,000 edits).

Each cell prints what it did (rows, MERGE inserted/updated, versions, files before and after
OPTIMIZE, training rows and revert share). Run it again to see idempotency: the second run's
MERGE inserts 0 rows and the row counts don't change.

## 4. Record the numbers

Copy the printed lines into `METRICS.md` (Phase 7 section), with the date, and say they ran on
Databricks Free Edition serverless.

## What's different from the laptop version, and why

| Topic | Choice |
|---|---|
| Loading | Batch read of the volume's Parquet + `replaceWhere` per day (idempotent). Auto Loader (`cloudFiles`) would be the incremental Databricks-native alternative; batch keeps the notebook runnable on open-source Spark for CI. |
| Upserts | `MERGE INTO ... ON event_id` in silver; `MERGE` on `(wiki, page_id, hour_start)` in gold. |
| Layout | Bronze partitioned by day; silver and gold use **liquid clustering** (`CLUSTER BY`), then `OPTIMIZE`. |
| History | Change data feed on silver, so the notebook can show exactly what a MERGE changed. |
| Serverless limits respected | No RDDs, no `SparkContext`, no cache-table SQL, no DBFS (Unity Catalog volume instead), `_metadata.file_path` instead of `input_file_name()`. |
| Labels | Same rule as `wikipulse/ml/labels.py`; on 123,117 synthetic edits the Spark and Python labels agreed **100 %** (CI checks this). |
