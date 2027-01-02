# Metrics

Real, measured numbers only. Each entry has the date, the environment, and the exact
command used. If a number hasn't been measured yet, the cell says "not measured".

## Environments

| Name | Description |
|---|---|
| `cloud-dev` | Linux cloud dev container used while scaffolding (16 GB RAM, Docker 29.9, Compose v5.6). |
| `laptop` | Jinam's Windows machine with Docker Desktop (fill in CPU / RAM when first measured). |

---

## Phase 0 - Local stack resource usage

| Date | Env | Container | Memory | Command |
|---|---|---|---|---|
| 2026-11-06 | cloud-dev | redpanda | 177.7 MiB | `docker stats --no-stream` after `docker compose --profile airflow up -d --wait` |
| 2026-11-06 | cloud-dev | redpanda-console | 39.4 MiB | same |
| 2026-11-06 | cloud-dev | postgres | 51.0 MiB | same |
| 2026-11-06 | cloud-dev | airflow-scheduler | 393.7 MiB | same |
| 2026-11-06 | cloud-dev | airflow-apiserver | 237.1 MiB | same |
| 2026-11-06 | cloud-dev | airflow-dag-processor | not captured (docker stats returned 0B) | same |

Single snapshot at idle, right after start-up; not a load measurement.

## Phase 1 - Producer (EventStreams -> Redpanda)

All runs: env `cloud-dev` (4 vCPU, 15 GB RAM), producer run on the host with Python 3.13
against Redpanda in Docker, filters `WIKIPULSE_WIKIS=enwiki`, `WIKIPULSE_NAMESPACES=0`,
stream `mediawiki.page_change.v1`. The latency analysis script reads every message back
from `wikipulse.edits.v1` and compares timestamps inside each message.

| Metric | Value | Date (UTC) | Command |
|---|---|---|---|
| Stream volume, all wikis | 3,585 events in 180.4 s (19.9 events/s) | 2026-11-09 02:49-02:52 | `python -m wikipulse.producer --max-seconds 180` |
| enwiki article edits kept | 355 in 180.4 s (1.97/s) | same run | same |
| Dead-letter rate | 0 of 3,585 (0.00 %) | same run | same |
| Latency, Wikimedia emits event -> in Kafka (live) | p50 0.16 s, p95 0.46 s, max 0.71 s (n = 355) | same run | same, then read back the topic: `ingested_at - event_dt` per message |
| Latency, revision saved on Wikipedia -> in Kafka (live) | p50 2.48 s, p95 7.03 s (n = 355) | same run | `ingested_at - ts` per message |
| Catch-up throughput (backfill, 30 min of history) | 41,816 events read and validated in 60.1 s (696 events/s); 3,602 enwiki edits produced (59.97/s); 0 dead letters | 2026-11-09 02:52-02:53 | `python -m wikipulse.producer --since <now-30min> --max-seconds 60` |
| Crash recovery | `kill -9` after 45 s, 20 s down, restart: resumed from checkpoint; 186 messages, 1 duplicate, largest gap between consecutive events 2.9 s (no loss) | 2026-11-09 02:47-02:49 | `python -m wikipulse.producer`, `kill -9 <pid>`, then `python -m wikipulse.producer --max-seconds 40` |
| Anonymous share (temp accounts + IPs) | 5.4 % (19 of 355) | live run above | from the `is_anon` field |
| Bot share | 45.6 % (162 of 355) | live run above | from the `is_bot` field |

Notes:
- The catch-up figure is limited by how fast Wikimedia streams history to one connection,
  not by our CPU; it is a single 60-second sample.
- During the crash-recovery catch-up, p95 `event_dt -> Kafka` latency was 18.6 s, because
  backlog events are read late by design.

## Phase 2 - Stream processor (Redpanda -> Postgres)

Env `cloud-dev` (4 vCPU, 15 GB RAM). Postgres 17 and Redpanda in Docker on the same machine.

### Live pipeline, all in containers

`docker compose --profile pipeline up -d` (producer + processor + Prometheus), running
2026-11-09 03:23:34-03:30:04 UTC (6.5 min). Values read from Prometheus with the queries shown.
Latency quantiles are Prometheus histogram estimates (interpolated between buckets).

| Metric | Value | Query / command |
|---|---|---|
| Edits processed | 602 inserted, 0 duplicates, 0 too old | `wikipulse_processor_messages_total` |
| End-to-end latency, revision saved on Wikipedia -> row committed in Postgres | p50 2.93 s, p95 7.44 s, p99 12.98 s; mean 3.47 s (2088.9 s / 602) | `histogram_quantile(q, sum by (le) (wikipulse_processor_end_to_end_seconds_bucket))` |
| Batch write + offset commit | p50 0.005 s, p95 0.010 s | `histogram_quantile(q, sum by (le) (wikipulse_processor_batch_seconds_bucket))` |
| Max consumer lag (live) | 3 messages | `max_over_time(sum(wikipulse_processor_consumer_lag_messages)[7m:5s])` |
| Dead-letter rate (producer + processor) | 0 | `wikipulse_producer_events_total`, `wikipulse_processor_messages_total` |
| Reverts flagged | 9 of 602 (all by edit summary) | `select count(*) ... where revert_kind is not null` |

Note: most of the end-to-end latency is the delay before Wikimedia publishes the event
(Phase 1 measured p50 0.16 s from Wikimedia's event time into Kafka, but 2.48 s from
the revision's save time).

### Throughput and lag under load (backlog drain)

1. Backlog: `python -m wikipulse.producer --since 2026-11-09T01:00:19Z --max-seconds 150`
   into topic `bench.edits.v1` -> **16,545 enwiki edits** (read and validated 188,349
   stream events in 150 s = 1,255 events/s; 0 dead letters; 6 Wikimedia canary events
   skipped).
2. Drain: a fresh processor (new consumer group, fresh database with migrations, batch
   size 500) consumed the whole backlog. Timed from the first to the last batch
   (timing script, 3 runs, each on a fresh database):

| Run | Rows | Seconds | Edits/s |
|---|---|---|---|
| 1 | 16,545 | 4.49 | 3,682 |
| 2 | 16,545 | 4.38 | 3,777 |
| 3 | 16,545 | 4.12 | 4,014 |

- **Consumer lag under load:** started at 16,545 messages and reached 0 in about 4.4 s.
  Live enwiki traffic is about 2 edits/s, so this is roughly 1,800x headroom on this machine.
- The same backlog via the CLI (`python -m wikipulse.processor --group bench-1
  --max-idle-seconds 10`) reported 1,124.5 consumed/s, but that figure includes the
  10 s idle wait before exit, so the table above is the accurate rate.
- **Result of that backlog run:** 16,545 edits -> 14,943 page windows, 153 wiki-minute
  windows; 466 reverts flagged (52 by content hash, 414 by edit summary = 2.8 %).

### Correctness (replay tests)

`pytest -m integration` (2026-11-09, cloud-dev): 10 passed, including full replay with
a new consumer group (0 new rows, identical metrics), the same events shuffled into
batches of 2 (3 random seeds, identical metrics), and duplicates inside a batch.

## Phase 3 - Lakehouse (Parquet -> Iceberg -> dbt)

Env `cloud-dev`. Input: **real enwiki article edits** for 2026-11-09 03:00-06:00 UTC, loaded by
`python -m wikipulse.producer --since 2026-11-09T03:00:00Z --max-seconds 240` and
`python -m wikipulse.processor --max-idle-seconds 8` (16,458 edits into Postgres).

| Metric | Value | Command |
|---|---|---|
| Rows per hour (03, 04, 05 UTC) | 5,226 / 5,233 / 4,343 = 14,802 | `python -m wikipulse.lake run --start 2026-11-09T03:00Z --end 2026-11-09T06:00Z` |
| Export + bronze/silver/gold, 3 hours, fresh lake | 2.42 s wall | same, under `time` |
| Same 3 hours rebuilt (idempotent) | 2.30 s wall; row counts unchanged (bronze/silver 14,802, gold.page_hourly 11,996, gold.wiki_hourly 3) | same command again; `python -m wikipulse.lake status` |
| `dbt build` | 9 models (6 tables, 3 views) + 40 data tests, all pass; 2.49 s (dbt) / 5.58 s wall | `python -m wikipulse.lake dbt build` |
| Source freshness | 3 of 3 sources pass | `python -m wikipulse.lake dbt source freshness` |
| On-disk size | raw Parquet 1.7 MB; Iceberg warehouse 7.2 MB (two loads, old snapshots not yet expired); DuckDB marts 5.1 MB | `du -sh data/lake/*` |

What the marts showed for those 3 real hours (`marts.mart_wiki_daily`, `marts.mart_editor_types_daily`):

| Fact | Value |
|---|---|
| Edits / new pages / distinct pages / distinct editors | 14,802 / 224 / 11,629 / 2,412 |
| Bot share / anonymous share | 38.2 % / 8.1 % |
| Share of edits that *are* reverts | 2.76 % (registered 4.61 %, anonymous 1.67 %, bots 0.39 %; see D-021) |
| Top 5 pages by edits | each had 1-3 distinct editors in their busiest hour, so high edit counts alone don't signal news (this is why trends require several distinct editors) |

Correctness: `pytest -m integration tests/integration/test_lake.py`: 6 passed (export matches
Postgres; idempotent rebuild; late event updates its hour; time travel; **gold totals equal
the processor's `page_metrics_5min` totals hour by hour**; `dbt build` passes).

## Phase 4 - Orchestration (Airflow 3.4, LocalExecutor)

Env `cloud-dev`, `docker compose --profile airflow up -d`, image `wikipulse-airflow:dev`
(Dockerfile.airflow), Postgres holding 8 hours of synthetic `samplewiki` edits
(`python -m wikipulse.devtools.sample --hours 8`).

| Metric | Value | Date (UTC) | Command |
|---|---|---|---|
| DAGs loaded / import errors | 3 / 0 | 2026-11-09 17:59 | `airflow dags list`, `airflow dags list-import-errors` |
| **Scheduled run started by the scheduler** | `scheduled__2026-11-09T18:00:00+00:00`, state **success**, 30.9 s (18:00:39.8 -> 18:01:10.7); next run 19:00 | 2026-11-09 18:00 | `airflow dags unpause wikipulse_hourly_lake`, then `airflow dags list-runs wikipulse_hourly_lake` |
| Manual end-to-end run of `wikipulse_hourly_lake` | success, 18.4 s (4 tasks; dbt 49/49 pass; 5/5 quality checks pass) | 2026-11-09 17:59 | `airflow dags test wikipulse_hourly_lake` |
| `wikipulse_weekly_retrain` | success: snapshot 900 rows (Iceberg snapshot 3329344356418085965); `train_model` skipped (Phase 6) | 2026-11-09 18:00 | `airflow dags test wikipulse_weekly_retrain` |
| Shared lake, dev container <-> Airflow, both as uid 50000 | Airflow build -> dev read + rebuild 4 hours -> Airflow build again: all succeed | 2026-11-09 18:05 | see D-024, D-028 |
| Memory at idle | scheduler 523 MiB, api-server 296 MiB, dag-processor 194 MiB (Airflow total about 1.0 GiB) | 2026-11-09 18:06 | `docker stats --no-stream` |
| Airflow image size | 4.22 GB (Airflow base + WikiPulse venv) | 2026-11-09 | `docker images wikipulse-airflow:dev` |

Not yet measured: a week of unattended scheduled runs (success rate, duration trend) on the laptop.

## Phase 5 - Breaking News Radar

Env `cloud-dev`. Input: 26 h of **real enwiki article edits** replayed from EventStreams
(2026-11-08 18:00 UTC to 2026-11-09 20:15 UTC), `python -m wikipulse.producer --since 2026-11-08T18:00:00Z`
+ `python -m wikipulse.processor` -> **132,751 edits**, 0 dead letters, 0 duplicates.

| Metric | Value | Command |
|---|---|---|
| Replay throughput (producer, history) | 1,502,781 stream events read in 600 s (2,505/s) while catching up | producer log |
| Radar: 26 h of windows (about 315) | 7.7 s wall | `time python -m wikipulse.radar --rebuild --once --no-pageviews` |
| Trends found, final rules (D-029 + D-032) | **8 in 26 h**; 6 news, 2 vandalism false positives (manual review) | `select ... from trends` |
| Trends found, before the revert gate | 20 in 26 h; 12 started in revert-heavy windows | same, before D-032 |
| Lead time, event time known | Russell Brand sentencing **+4 to +8 min**; NASCAR result **12 min before** first results article | docs/LEAD_TIME.md |
| Lead time vs first news report (death) | Dževad Prekazi **+95 min** (Wikipedia itself updated after 97 min) | docs/LEAD_TIME.md |
| Share confirmed by page views | **not measured**: Pageviews API returned 429 from the cloud IP | run `python -m wikipulse.radar --once` from a home connection |
| Pageview publication delay | hourly dump for 16:00-17:00 UTC published 18:51 UTC (about 2 h after the hour) | `dumps.wikimedia.org/other/pageviews/2026/2026-11/` listing |
| EventStreams history available | >= 10 days (`since=` 2026-10-30 returned events from then) | `curl ...?since=` |

## Phase 6 - Vandalism Risk Score

Env `cloud-dev`. Data: **553,671 real enwiki article edits**, 2026-11-06 00:00 to
2026-11-10 02:35 UTC, replayed from EventStreams (`python -m wikipulse.producer --since 2026-11-06T00:00:00Z`
+ processor), and **538,665 Lift Wing scores** for the same period from
`mediawiki.page_revert_risk_prediction_change.v1` (`python -m wikipulse.ml.liftwing_stream --since 2026-11-06T00:00:00Z`;
model `revertrisk-language-agnostic` v3).

Command: `python -m wikipulse.ml.train --start 2026-11-06T00:00Z --end 2026-11-10T00:00Z --label-window-hours 6`
(5 min 53 s wall), MLflow run `lgbm-202611100241`.

**Time-based split:** train 2026-11-06 00:00 -> 11-08 14:46, validation -> 11-08 23:21,
**test 2026-11-08 23:21 -> 11-09 20:35** (103,756 edits, 3,803 reverted = 3.67 %).

### Results on the newest data (test set)

| Model | Precision | Recall | F1 | PR-AUC | ROC-AUC |
|---|---|---|---|---|---|
| Logistic regression (baseline) | 0.315 | 0.655 | 0.425 | 0.366 | 0.923 |
| **LightGBM** | **0.362** | 0.644 | **0.464** | **0.496** | **0.932** |

### Same edits as Lift Wing (96.3 % of test edits had a Lift Wing score: 99,902 edits, 3,783 reverted)

| Model | Precision | Recall | F1 | PR-AUC | ROC-AUC |
|---|---|---|---|---|---|
| Lift Wing `revertrisk-language-agnostic` v3 | 0.253 | 0.644 | 0.363 | 0.286 | 0.902 |
| WikiPulse logistic regression | 0.315 | 0.658 | 0.426 | 0.367 | 0.921 |
| **WikiPulse LightGBM** | **0.363** | 0.646 | **0.465** | **0.498** | **0.932** |

Thresholds were chosen on the validation edits (max F1) for every model, Lift Wing included:
LightGBM 0.136, logistic regression 0.879, Lift Wing 0.797.

**Read with care:** the ground truth is WikiPulse's own label (exact content-hash revert
within 6 h, D-034), which WikiPulse's models were trained on and Lift Wing wasn't. Lift Wing is
also one model for all Wikipedias, while this one is trained only on recent English
Wikipedia articles. So this says WikiPulse predicts *this* label better on *this* data, not
that it's a better vandalism model in general.

### Checks behind the numbers

| Check | Result | Command |
|---|---|---|
| Revert delay (3-day lookahead, 20,744 reverted edits) | median 15.8 min; 64.0 % within 1 h; **81.0 % within 6 h**; p90 13.1 h | `time_to_revert` in the training report |
| Leakage ablation: LightGBM without `user_reverted_24h`, `page_reverts_24h`, `is_revert_edit` | test PR-AUC 0.498 -> **0.414** (still above Lift Wing's 0.286) | ablation script (same split) |
| Top features by gain | user edit count 48.0 %, account age 19.0 %, user's edits reverted in last 24 h 6.2 %, user edits in last 24 h 4.4 %, page reverts in last 24 h 3.1 % | MLflow artifact `feature_importance_gain.json` |
| Early small run (8 h of data, 2 h label window) | LightGBM PR-AUC 0.21, Lift Wing 0.12, on 8,028 edits | first preliminary run, not used |

The 6 h window means 19 % of eventual reverts (those after 6 h) are labelled "not reverted";
a longer window trades that against fewer usable recent edits (D-034).

### Live scoring and orchestration

| Metric | Value | Command |
|---|---|---|
| Scoring backlog (last 6 h, 35,207 edits) | 35,546 scored in 234 s (about 150 edits/s; live enwiki is about 2/s) | `python -m wikipulse.ml.score --once` |
| High-risk share | 1,789 of 35,546 (5.0 %) above the 0.136 threshold; mean score 0.029 | `select ... from edits` |
| Scorer container reading a model trained in the dev container | 5,686 edits scored | `docker compose --profile pipeline run --rm scorer python -m wikipulse.ml.score --once` |
| Weekly DAG on a fresh lake | success: snapshot skipped (no lake yet), training ran in Airflow (model `lgbm-202611100323`), 6 min 13 s | `airflow dags test wikipulse_weekly_retrain` |

## Phase 7 - Databricks notebook (Delta Lake)

### Local Spark 4.2.0 + Delta Lake 4.4.1 (cloud-dev, 4 cores, `databricks/run_local.py`)

Input: 48 h of **synthetic** `samplewiki` edits (`python -m wikipulse.devtools.sample --hours 48 --edits-per-hour 3000`),
exported and bundled with `python -m wikipulse.lake export --hours 48` and
`python -m wikipulse.lake bundle --hours 48` -> 141,120 rows in 48 hourly files, 8.8 MB zip.

| Step | First run | Re-run on the same files |
|---|---|---|
| Bronze (Parquet -> Delta, `replaceWhere`) | 141,120 rows, 14.3 s | 141,120 rows, 19.0 s |
| Silver `MERGE` on `event_id` | inserted 141,120, 10.7 s | **inserted 0, updated 0**, 11.5 s |
| Time travel | version 0: 0 rows, version 1: 141,120 | earlier versions still readable |
| `OPTIMIZE` silver | 6 -> 1 files | 4 -> 1 files |
| Training features (Spark windows) | 123,117 rows, 32.8 s (label code before the D-038 fix) | 123,117 rows, reverted share 0.0357, 35.4 s (final label code) |
| Whole notebook, wall clock | 2 min 1 s (includes JVM start and first Delta jar download) | 1 min 45 s |

Label parity, Spark vs `wikipulse.ml.labels` on the same 123,117 edits: first version
**99.89 %** (133 disagreements: a bug, see D-038), after the fix **100.00 % (0 disagreements)**.
`pytest -m spark`: 1 passed in 103 s.

### Databricks Free Edition (serverless)

| Metric | Value |
|---|---|
| Notebook on real enwiki data | not measured yet: run it per docs/DATABRICKS.md and record the printed lines here |

## Phase 8 - Edit War Detector and What Changed

Env: cloud dev container (new one; 2026-12-29). Input: **real enwiki article edits**
replayed from EventStreams, 2026-12-27 09:00 to 2026-12-28 01:47 UTC: **73,828 edits,
2,222 flagged as reverts** (`python -m wikipulse.producer --since 2026-12-27T09:00:00Z` +
processor).

| Metric | Value | Command |
|---|---|---|
| Pages with reverts scanned (last 48 h of stream) | 1,819 | `python -m wikipulse.wars` |
| Edit-war episodes found | **36** (all active at the stream head), median score 66.1 | same, then `select ... from edit_wars` |
| Average size of a war | 5.4 reverts, 3.6 editors involved; largest 21 reverts | `select avg(...) from edit_wars` |
| Detection run time | 8.7 s for the whole scan | `time python -m wikipulse.wars` |
| Top scores after the saturating-scale fix | 99.5, 95.0, 94.7, 93.1, 84.6, 78.6 (before the fix, 5 of 21 tied at 100) | `python -m wikipulse.wars --top 6` |
| What Changed, busy real page (24 edits, 6 editors, 12 h) | summary + 6 key changes in 10.5 s, of which ~9 s was waiting on an Action API 429 (shared IP) | `python -m wikipulse.changes "Political views of J. K. Rowling" --hours 12` |
| What Changed, same range again | served from cache in 0.7 s, no API call | same command |
| What Changed on an edit-war page | correctly reports "left the page exactly as it was ... 5 of the 8 edits were reverts" (net diff empty) | `python -m wikipulse.changes "Königsberg Castle" --hours 12` |

The cloud container's shared IP hit Action API 429s regularly; the client waited out every
one (Retry-After), and no request failed.

## Phase 9 - AI Trend Explanations and Story Clusters

Env: cloud dev container, 2026-12-29. Input: **real enwiki article edits** replayed from
EventStreams, 2026-12-25 00:00 to 2026-12-29 13:30 UTC: **440,985 edits** (two producer
runs, `--since 2026-12-25T00:00:00Z` and `--since 2026-12-28T06:00:00Z`, deduplicated by the
processor), then `python -m wikipulse.radar --rebuild --since 2026-12-25T00:00:00Z --once
--no-pageviews` (57.9 s) -> **23 trends in 4.5 days**.

| Metric | Value | Command |
|---|---|---|
| Story clusters formed (stories job replayed every 6 h of event time, 15 runs) | **2 stories**: NFL Christmas games (25-26 Dec: Bills, Broncos, plus a wrong member, "2026-27 Liverpool F.C. season", similarity 0.46) and NFL week 17 (27-28 Dec: up to 7 team-season pages, cohesion 0.62); unrelated trends (Cuba strikes, Serbian election, Chandigarh election...) stayed unclustered | `for t in ...; do python -m wikipulse.ai stories --now $t; done` |
| Story continuity | week-17 story kept one id from 28 Dec 00:00 until retired; before switching matching to the overlap coefficient the same data split it into 2 stories | same |
| Stories run time | 0.0-1.9 s when page summaries are cached; 17-56 s when new pages needed a summary (waits on Wikimedia 429s from the shared cloud IP) | log line `stories: ... in Xs` |
| Embedding model | all-MiniLM-L6-v2, 88 MB in the `hf-cache` volume; first run in Docker (download + load + cluster) 13.4 s | `docker run ... wikipulse-dev:dev python -m wikipulse.ai stories` |
| Dev image size with CPU PyTorch + sentence-transformers | 3.3 GB | `docker images wikipulse-dev:dev` |
| Explanation material (dry run, 5 real trends) | 3 sources each (page summary, edit summaries, diff); prompt 2,022-4,272 characters; gathered in 0.7-2.5 s, or 52 s when an Action API 429 had to be waited out | `python -m wikipulse.ai explain --trend N --dry-run` |
| Usernames in edit summaries sent to the model | before cleaning 4.63 % of 364,621 human edit summaries contain a username-like token; after cleaning 0.30 %, and the top 12 remaining matches are ordinary words or article names that are also usernames ("Design", "Eric Bedford"); **0 of 23 trends** had a username in the material built by `gather()` | `python scripts/check_username_scrub.py` (see D-045) |
| Gemini explanations / titles | see "Real Gemini run" below | |

Clustering thresholds were tuned on a hand-made list of real page titles (14 pages, 4 true
stories), and the same list is a CI test against the real model (`pytest -m ai`).

### Real Gemini run (2027-01-02, the owner's Windows PC, dev container, live local stream)

Model `gemini-3.5-flash-lite`, free tier. Commands: `docker compose run --rm dev python -m
wikipulse.ai explain --any-views`, then `... python -m wikipulse.ai stories`; numbers from
`select purpose, status, count(*), avg(latency_ms), max(latency_ms), avg(input_tokens),
avg(output_tokens) from llm_calls group by 1, 2`.

| Metric | Value |
|---|---|
| Explanations written | **7 of 7 trends, 0 failed**, all verdict "explained" (37.9 s for the run, paced at 10 requests/min) |
| Explanation latency | mean 4,284 ms, max 5,073 ms |
| Explanation tokens | mean 891 input, 78 output |
| Story titles | 1 story ("Saeed Jalili" + "Ali Bagheri Kani", cohesion 0.571), titled in 558 ms, 209 input / 21 output tokens |
| Manual review of the 7 explanations | all neutral, no editor named, each matches its sources (e.g. "2027": edits about the new year arriving in some time zones, with reverts over whether it had begun). Two issues found and fixed in Phase 10: 3 of 7 replies wrote source ids into the prose ("[S2, S3]", now stripped), and the story title named the category ("Iranian Politicians and Diplomats") rather than the event (the title prompt now includes each page's first lead sentence). |

## Phase 10 - API (FastAPI)

Env: cloud dev container (4 cores), 2027-01-02. Data: the Phase 9 database (480,892 real
enwiki edits, 23 trends, 2 stories, 54 edit wars; vandalism model retrained on it with
`python -m wikipulse.ml.train --start 2026-12-25T00:00:00Z --end 2026-12-29T14:00:00Z
--no-mlflow` in 4 min 17 s, and about half the edits scored when measured). API started with
`python -m wikipulse.api serve`; numbers from `python scripts/bench_api.py --key ... -n N -c C`.

| Endpoint | 1 client (n=200): p50 / p95 ms | 8 clients (n=400): p50 / p95 ms, req/s |
|---|---|---|
| `/healthz` | 2.6 / 3.0 | 13.2 / 21.2, 574 |
| `/v1/stats/live?minutes=60` | 4.5 / 5.5 | 30.7 / 43.2, 252 |
| `/v1/trends?hours=168&limit=50` | 5.0 / 5.6 | 34.3 / 50.3, 223 |
| `/v1/trends?...&sort=strength&limit=10` | 4.9 / 5.8 | 33.6 / 45.2, 233 |
| `/v1/stories?status=all` | 4.5 / 5.9 | 29.4 / 41.6, 265 |
| `/v1/edit-wars?status=all&limit=50` | 5.4 / 9.0 | 35.0 / 49.0, 224 |
| `/v1/edits/high-risk?hours=168&limit=50` | 6.1 / 7.6 | 39.7 / 56.5, 196 |
| `/v1/widget/trending` | 4.3 / 5.2 | 27.7 / 39.0, 278 |

The 8-client run shared the 4 cores with the scoring job (`wikipulse-score`), so it is a
conservative figure. Other endpoints, measured with `curl -w %{time_total}`:

| Endpoint | Time |
|---|---|
| `/v1/pages/enwiki/2026_United_States_attack_on_Cuba` | 1.07 s on first view (fetches the page summary from Wikimedia), then 15-40 ms |
| Page lookup by title for a missing page (404) | 0.22 s before adding the `(wiki, page_title)` index, 39 ms after |
| `/v1/edit-wars/49` (42-revert war, timeline) | 0.45 s cold, 13 ms warm |
| `/v1/pages/enwiki/Jarman_Impey/what-changed` | 22.7 s, nearly all waiting on Action API 429s from the shared cloud IP (47 edits, 28 editors); cached afterwards |

Rate limiting and keys (integration tests, `pytest -m integration`): the 4th anonymous
request with a limit of 3/min gets `429` with `Retry-After: 20`; a key raises the limit;
bad and revoked keys get `401`; deleting an account removes its watchlist, preferences and
keys.

## Phase 11 - Web app (Next.js)

Env: cloud dev container, 2027-01-02, against the Phase 10 database (480,892 real enwiki
edits) and API.

| Metric | Value | Command |
|---|---|---|
| Production build | 11.9 s wall (19 routes, all rendered per request) | `cd web && time npx next build` |
| Docker image | 420 MB (`node:22-slim`, standalone server) | `docker images wikipulse-web:dev` |
| Page render, warm (dashboard with 5 parallel API calls, trend, edit war, page view) | 10-50 ms | `curl -w %{time_total} localhost:3000/...` |
| Page render, first request after a database restart | edit war 6.7 s, page view 4.5 s (cold Postgres cache and the war timeline query); 15-25 ms after | same |
| End-to-end run on real data, local server and again in Docker (`web` + `api` containers) | all steps pass, 0 browser console errors (so no hydration mismatches): 8 public pages render; sign-up validation shows 4 messages and keeps typed values; sign-up -> watchlist (2 items) -> preferences saved (Asia/Kolkata, persisted) -> API key created and accepted by the API (limit 600) -> data export matches -> account deleted, signed out, and the deleted account can't sign in | Playwright script (kept for Phase 13's Playwright suite) |
| Bugs found by that run | 4, all fixed (D-051): form values lost on error, time zone silently reset, quiet hours not submitted, raw JSON errors | |

## Tests

| Suite | Count | Date | Command |
|---|---|---|---|
| pytest (Phase 0) | 2 passed | 2026-11-06 | `pytest` (cloud-dev) |
| pytest unit (Phase 1) | 43 passed | 2026-11-09 | `pytest` (cloud-dev) |
| pytest integration (Phase 1) | 1 passed | 2026-11-09 | `pytest -m integration` with the compose stack up (cloud-dev) |
| pytest unit (Phase 2) | 71 passed | 2026-11-09 | `pytest` (cloud-dev) |
| pytest integration (Phase 2) | 10 passed | 2026-11-09 | `pytest -m integration` with the compose stack up (cloud-dev) |
| pytest unit (Phase 3) | 78 passed | 2026-11-09 | `pytest` (cloud-dev) |
| pytest integration (Phase 3) | 16 passed | 2026-11-09 | `pytest -m integration` (cloud-dev) |
| dbt models / data tests (Phase 3) | 9 / 40 (+3 source freshness checks) | 2026-11-09 | `python -m wikipulse.lake dbt build` |
| pytest unit (Phase 4) | 91 passed | 2026-11-09 | `pytest` (cloud-dev) |
| pytest integration (Phase 4) | 20 passed | 2026-11-09 | `pytest -m integration` (cloud-dev) |
| pytest unit (Phase 5) | 118 passed | 2026-11-09 | `pytest` (cloud-dev) |
| pytest integration (Phase 5) | 23 passed | 2026-11-09 | `pytest -m integration` (cloud-dev) |
| pytest unit (Phase 6) | 128 passed | 2026-11-10 | `docker compose run --rm dev pytest` (cloud-dev) |
| pytest integration (Phase 6) | 24 passed | 2026-11-10 | `docker compose run --rm dev pytest -m integration` (cloud-dev) |
| pytest unit (Phase 7) | 130 passed | 2026-11-10 | `pytest` (cloud-dev) |
| pytest spark (Phase 7) | 1 passed | 2026-11-10 | `pytest -m spark` (cloud-dev) |
| pytest unit (Phase 8) | 145 passed, 1 skipped | 2026-12-29 | `pytest` (cloud-dev) |
| pytest integration (Phase 8) | 27 passed | 2026-12-29 | `pytest -m integration` (cloud-dev) |
| pytest unit (Phase 9) | 171 passed, 1 skipped | 2026-12-29 | `pytest` (cloud-dev) |
| pytest integration (Phase 9) | 33 passed, 1 skipped | 2026-12-29 | `pytest -m integration` (cloud-dev) |
| pytest ai, real embedding model (Phase 9) | 1 passed | 2026-12-29 | `pip install -e ".[ai]" && pytest -m ai` (cloud-dev) |
| pytest unit (Phase 10) | 179 passed, 1 skipped | 2027-01-02 | `pytest` (cloud-dev) |
| pytest integration (Phase 10) | 40 passed, 1 skipped | 2027-01-02 | `pytest -m integration` (cloud-dev) |
| pytest ai (Phase 10) | 1 passed | 2027-01-02 | `pytest -m ai` (cloud-dev) |
| Vitest, web app (Phase 11) | 16 passed | 2027-01-02 | `cd web && npm test` (cloud-dev) |
| Playwright | not measured | | |
