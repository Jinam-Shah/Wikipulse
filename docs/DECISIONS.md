# Decisions

Each significant choice: the problem, the options, what we chose, and why.
Newest at the bottom. Format: `D-<number> (<date>, Phase <n>)`.

---

## D-001 (2026-11-06, Phase 0) - One Postgres container for app data and Airflow metadata

- **Problem:** Airflow needs a metadata database, and the app needs Postgres too.
- **Options:** (a) two Postgres containers; (b) one container, two databases.
- **Choice:** (b). The container creates `wikipulse` by default and an init script
  (`infra/postgres/init/01-create-databases.sql`) creates `airflow`.
- **Why:** saves RAM on a laptop; the databases stay logically separate, so app tables
  never mix with Airflow's. In hosted mode the app database is Neon, which is unaffected.

## D-002 (2026-11-06, Phase 0) - Airflow is opt-in (compose profile) and uses LocalExecutor

- **Problem:** The official Airflow compose file uses CeleryExecutor + Redis + workers and
  recommends at least 4 GB RAM for Airflow alone. Phases 1-3 don't need Airflow at all.
- **Options:** (a) official Celery setup always on; (b) LocalExecutor, always on;
  (c) LocalExecutor behind a `profiles: ["airflow"]` compose profile.
- **Choice:** (c). `docker compose up -d` starts only Redpanda, Console and Postgres;
  `docker compose --profile airflow up -d` adds Airflow (api-server, scheduler,
  dag-processor). No Redis, no Celery workers, no triggerer yet.
- **Why:** WikiPulse's DAGs are a few hourly/weekly jobs; LocalExecutor runs them fine
  on one machine. Measured on 2026-11-06 the Airflow containers used roughly 630 MiB
  together (see METRICS.md). A triggerer can be added if a DAG ever uses deferrable operators.

## D-003 (2026-11-06, Phase 0) - Airflow SimpleAuthManager with "all admins" locally

- **Problem:** Airflow 3 needs an auth manager; FAB adds users/passwords to manage.
- **Choice:** `SimpleAuthManager` with `SIMPLE_AUTH_MANAGER_ALL_ADMINS=True`.
- **Why:** Airflow only runs on localhost in full streaming mode and is never deployed.
  **This must not be exposed publicly.**

## D-004 (2026-11-06, Phase 0) - Redpanda in dev-container mode with two listeners

- **Problem:** Containers and the laptop need to reach the broker at different addresses.
- **Choice:** an internal listener `redpanda:9092` for containers and an external one
  `localhost:19092` for scripts run on the host. `--mode=dev-container`, 1 core, 1 GB.
- **Why:** this is Redpanda's documented single-node quickstart pattern; dev-container mode
  relaxes fsync settings that only matter for production durability.

## D-005 (2026-11-06, Phase 0) - Python 3.12, src layout, Ruff, pytest

- **Choice:** Python 3.12 (container images and CI), `src/wikipulse` package,
  Ruff for lint + formatting, pytest.
- **Why:** 3.12 is supported by every library in the planned stack (confluent-kafka,
  LightGBM, PyIceberg, dbt, Airflow image tag `3.4.0-python3.12`). Ruff replaces
  flake8/isort/black with one fast tool.

## D-006 (2026-11-06, Phase 0) - Wikimedia contact info comes from the environment

- **Problem:** Wikimedia requires contact info in the User-Agent, but personal emails
  shouldn't be hard-coded in a public repo.
- **Choice:** `WIKIPULSE_CONTACT` env var; default is the repo's GitHub issues URL
  (the policy accepts "an email or full URL").

## D-007 (2026-11-09, Phase 1) - Main stream is `mediawiki.page_change.v1`, not `recentchange`

- **Problem:** The spec names `recentchange` as the main stream. Inspecting 500 live
  `recentchange` events showed it has **no `page_id`** (needed for the `edits` and
  `page_metrics_5min` keys) and no reliable "anonymous" flag now that Wikimedia uses
  temporary accounts instead of showing IP addresses.
- **Options:** (a) `recentchange` + look up page IDs through the API (extra calls, rate
  limits); (b) `recentchange` keyed by title (titles change on page moves);
  (c) `mediawiki.page_change.v1`.
- **Choice:** (c).
- **Why:** each `page_change` event carries `page_id`, `performer.is_temp`, `is_bot`,
  `groups`, the editor's `edit_count` and `registration_dt`, the new and previous
  revision sizes, and `rev_sha1` (a content hash). The editor fields are strong vandalism
  features; matching `rev_sha1` values detect exact reverts for the edit war detector.
  All of it comes free, with no extra API calls.
- **Trade-offs:** `page_change` has no `log`/`categorize` events (we don't need them).
  Any fields we later need from `recentchange` can be added by a second normalizer.

## D-008 (2026-11-09, Phase 1) - Own small SSE client on top of httpx

- **Options:** `requests-sseclient`/`httpx-sse`/`aiohttp-sse-client`, or about 80 lines of our own.
- **Choice:** our own `wikipulse.wikimedia.sse` (parser + reconnecting client).
- **Why:** reconnect behaviour is the part that matters (backoff with jitter, honouring
  `Retry-After` on 429, not retrying 4xx configuration errors, resuming with
  `Last-Event-ID`), and owning it makes each behaviour unit-testable with
  `httpx.MockTransport`. httpx is also what later phases use for Wikimedia REST calls.

## D-009 (2026-11-09, Phase 1) - Resume checkpoint saved only after Kafka confirms delivery

- **Problem:** restart without losing events, and without trusting events Kafka never stored.
- **Options:** (a) save the SSE ID as soon as it's read; (b) store it in Kafka headers and
  read the topic tail on start; (c) save it to a file right after a successful `flush()`.
- **Choice:** (c), flushing every `WIKIPULSE_FLUSH_INTERVAL_S` (default 1 s). If any
  message fails or stays unconfirmed, the checkpoint is not advanced and the producer exits.
- **Why:** (a) can lose events in a crash; (b) is fiddly with several partitions.
  (c) gives **at-least-once**: after a crash, up to about one flush interval of events is
  re-sent. Downstream writes upsert on `event_id`, so duplicates are harmless. Measured: a
  `kill -9` + 20 s outage produced exactly 1 duplicate and no gap (METRICS.md).
- **Limit:** Wikimedia keeps only a limited history, so a producer that stays down for
  a long time cannot fully catch up.

## D-010 (2026-11-09, Phase 1) - Topics, keys, partitions, retention, serialization

- `wikipulse.edits.v1`: 3 partitions, key `<wiki>:<page_id>`, so all edits to one page
  land in one partition, in order (the Phase 2 window aggregation relies on this). 7-day retention.
- `wikipulse.edits.dlq.v1`: 1 partition, 14-day retention. Value = reason
  (`invalid_json`, `schema_validation`, `unexpected_error`), the error text, the raw
  payload (truncated to 100 KB) and the SSE ID. A `reason` header allows filtering
  without parsing.
- Values are JSON with a `schema_version` field and header. Avro/Protobuf with the
  Redpanda schema registry is a possible upgrade later; JSON keeps Phase 1 simple and
  readable in Redpanda Console.
- Producer: `enable.idempotence=true` (implies `acks=all`), lz4 compression, `linger.ms=20`.
- The `.v1` suffix lets a breaking schema change go to a new topic instead of breaking consumers.

## D-011 (2026-11-09, Phase 1) - What is filtered vs dead-lettered

- **Filtered (counted, not stored):** other wikis, non-article namespaces (configurable
  via `WIKIPULSE_WIKIS` / `WIKIPULSE_NAMESPACES`), change kinds other than
  `edit`/`create` (delete, move, undelete, visibility), and Wikimedia `canary` test events.
- **Dead-lettered:** only events we *wanted* but couldn't use: invalid JSON, or a tracked
  event missing a required field or with the wrong type.
- **Why:** filtering runs on the raw dict *before* validation, so a schema quirk on a wiki
  we don't track never inflates our dead-letter rate. Unknown extra fields are ignored,
  so Wikimedia adding fields never breaks us.

## D-012 (2026-11-09, Phase 1) - "Anonymous" means temporary account or IP editor

- Wikimedia now gives logged-out editors **temporary accounts** (usernames starting
  with `~`, `performer.is_temp = true`) instead of showing their IP address.
  `is_anon = is_temp OR (username present AND no user_id)`; the second part covers
  wikis that still show IPs. In a 180-second enwiki sample, 5.4 % of edits were anonymous.
- Suppressed usernames (hidden by Wikipedia admins) arrive with no `user_text`; we
  keep the edit with `user_name = null` and never try to recover the name.

## D-013 (2026-11-09, Phase 2) - Plain confluent-kafka consumer, metrics recomputed in Postgres

- **Problem:** turn the edit stream into per-page 5-minute windows (and per-wiki 1-minute
  windows for the dashboard) with at-least-once delivery and **no double counting on replay**.
- **Options:** (a) Quix Streams (windowing + RocksDB state, its own checkpointing);
  (b) plain consumer, windows kept in Python memory, flushed as increments;
  (c) plain consumer; store raw edits keyed by `event_id`, then *recompute* each
  affected window from the stored edits in SQL and upsert it.
- **Choice:** (c).
- **Why:**
  - Idempotent by construction: a window row is a pure function of the `edits` table,
    and an edit is stored once (`ON CONFLICT (event_id) DO NOTHING`). Replays,
    duplicates, out-of-order and late events all give the same numbers. The integration
    tests check exactly this (replay, shuffled order, small batches).
  - One Postgres transaction per batch, then the Kafka offset commit, so the "commit
    offsets only after a successful DB write" rule holds with no extra state store.
    Quix keeps its own state and commit schedule, which would put a second source of
    truth beside Postgres.
  - The same code works in hosted mode (Phase 13), where a GitHub Actions run drains
    the topic and exits (`--max-idle-seconds`).
  - Cost: recomputing a window reads that page's edits in the window (a handful of
    rows, indexed on `(wiki, page_id, ts)`). Measured throughput is in METRICS.md.
- Windows use **event time** (`ts`, when Wikipedia saved the revision), via
  `date_bin('5 minutes', ts, '2000-01-01')`.

## D-014 (2026-11-09, Phase 2) - Retention, late events, schema migrations

- Raw `edits` are kept for `WIKIPULSE_RETENTION_DAYS` (default 7) and pruned by the
  processor every 10 minutes. Window tables are kept, because they are small.
- Events older than the retention cutoff are **dropped and counted** (`too_old`): their
  windows may already be pruned, and recomputing them would undercount.
- Schema is owned by **Alembic** from the start (the spec names it for the backend).
  Migrations are hand-written SQL, applied with `python -m wikipulse.db upgrade`;
  the processor applies them on start, which is safe to repeat.
- **Neon free tier (to verify in Phase 13):** a full 7 days of enwiki article edits
  (about 2 edits/s, so about 1.2 million rows) is likely more than Neon's free storage.
  Hosted mode only samples the stream, so it stores far fewer rows; if needed, hosted
  mode will use a shorter retention.

## D-015 (2026-11-09, Phase 2) - Revert signals (for now)

- `revert_kind = 'sha1'`: the edit's content hash equals an earlier revision's hash on the
  same page (an exact revert). Checked over every stored edit of the pages in each batch,
  so it is correct whatever order events arrive in.
- `revert_kind = 'comment'`: the edit summary starts with a revert phrase ("Reverted",
  "Undid revision", "Restored revision", "rv", "rvv", ...; see `processor/revert.py`).
- **Known gaps:** partial or manual reverts with ordinary summaries are missed; the sha1
  check only sees revisions within our retention window; a summary starting with "Revert"
  that isn't really a revert is counted. Phase 6 adds Wikimedia's own revert tags
  (`mw-reverted`, `mw-undo`, `mw-rollback`, `mw-manual-revert`) from
  `mediawiki.revision-tags-change` for model labels.

## D-016 (2026-11-09, Phase 2) - Observability: Prometheus now, Grafana in Phase 13

- Producer (`:9107/metrics`) and processor (`:9108/metrics`) expose Prometheus metrics:
  events by outcome (so the dead-letter rate is
  `dead_letter / (produced + dead_letter)`), consumer lag per partition, batch duration,
  end-to-end latency (revision saved -> row committed), last commit time, pruned rows.
- A Prometheus container (`--profile pipeline`, http://localhost:9090) scrapes both,
  whether they run in containers or directly on your machine (`host.docker.internal`).
- The Grafana dashboard is Phase 13 in the spec; Prometheus' own graph page is enough until then.

## D-017 (2026-11-09, Phase 3) - Hourly exports come from Postgres, not straight from Kafka

- **Problem:** the spec's diagram has hourly Parquet files coming out of the stream processing.
- **Options:** (a) a second Kafka consumer group that buffers an hour and writes Parquet;
  (b) export each finished hour from the Postgres `edits` table.
- **Choice:** (b), `python -m wikipulse.lake export|run`.
- **Why:** Postgres already holds exactly-once, deduplicated edits with the revert flags
  the processor computed, so the lake can never disagree with the live app (an
  integration test checks the gold totals against `page_metrics_5min`). An hour is a
  simple `WHERE ts` query, and re-exporting it later picks up late events. Option (a)
  would repeat the dedupe and revert logic.
- **Safety rules:** unfinished hours are refused; hours older than Postgres retention
  are refused (they would overwrite a good file with an empty one). Files are written to
  a temp name and atomically renamed; each hour has a `_manifest.json` with its row count.
- **Layout:** Hive-style `raw/edits/date=YYYY-MM-DD/hour=HH/edits.parquet` (zstd), so
  Spark/Databricks (Phase 7) can read it as a partitioned dataset.

## D-018 (2026-11-09, Phase 3) - Iceberg medallion with PyIceberg + SQLite catalog, hourly overwrite

- bronze = raw + `_export_hour`/`_loaded_at`; silver = deduped by `event_id`, typed, with
  derived columns (`user_type`, `account_age_days`, `comment_length`, `bytes_delta`,
  `is_revert`, `event_hour`, `ingest_lag_seconds`); gold = `page_hourly`, `wiki_hourly`.
- **Idempotency:** each hour is written with `overwrite(df, overwrite_filter=<that hour>)`:
  one atomic snapshot that replaces the hour. Rebuilding never duplicates. Tested,
  including a late event that updates its hour.
- **Partitioning:** Iceberg *hidden* partitioning by `day(ts)`; queries filter on the
  timestamp and Iceberg prunes files. Day rather than hour partitions avoids lots of tiny files.
- **Time travel:** every hourly load is a snapshot; `table.scan(snapshot_id=...)` reads
  the old version (tested). Snapshots older than 7 days are expired after each run.
- **Catalog:** PyIceberg's SQL catalog on a local SQLite file (`data/lake/catalog.db`),
  as the spec asks. The warehouse is a plain absolute path, which PyIceberg 0.12 handles on
  Windows (drive letters) as well as Linux.
- Transformations are SQL run by in-process DuckDB on Arrow tables, which is readable
  and fast (3 real hours, 14,802 edits, in 2.4 s; METRICS.md).
- Requires the `pyiceberg-core` extra (Rust) to write partitioned tables.

## D-019 (2026-11-09, Phase 3) - dbt-duckdb reads Iceberg through its PyIceberg plugin

- **Options:** (a) DuckDB's `iceberg` extension (downloaded at runtime, needs metadata
  file paths); (b) dbt-duckdb's built-in `iceberg` plugin, which loads tables through
  the same PyIceberg catalog.
- **Choice:** (b). Sources declare `meta: {plugin: iceberg}`; no extension downloads, and
  the same catalog config as the Python side. Marts live in `data/lake/analytics.duckdb`.
- `threads: 1`: the plugin loads sources lazily, and parallel loads raced on creating
  the same DuckDB schema. Total build time is a few seconds, so this costs little.
- **Tests (40):** not_null, unique, accepted_values, relationships, value ranges, unique
  key combinations, source freshness (warn after 3 h, error after 26 h), and a
  reconciliation test (daily totals from gold equal a direct count of silver edits).
- **Spec deviation:** Part I says "dbt build against a Postgres service container". Part F
  chooses dbt + DuckDB for analytics, so CI runs `dbt build` on DuckDB over the Iceberg
  tables, which are built from Postgres running as a container in CI.
- **Docs:** `dbt docs generate --static` is published to GitHub Pages by
  `.github/workflows/dbt-docs.yml`, built on synthetic sample data (CI has no real stream).
- `python -m wikipulse.lake dbt <args>` sets absolute paths and runs dbt in-process, so
  it works from any folder on Windows and Linux.

## D-020 (2026-11-09, Phase 3) - Synthetic sample data lives in its own wiki id

- `python -m wikipulse.devtools.sample` writes deterministic synthetic edits for wiki
  `samplewiki` (never `enwiki`) through the processor's own store, so CI, tests and demos
  exercise the real code paths without touching real data or calling Wikimedia.
- Shape (bot/anon shares, reverts, a burst on one page) is modelled on Phase 1 measurements.

## D-021 (2026-11-09, Phase 3) - "is a revert" is not "was reverted"

- `is_revert` / `revert_kind` mark the edit that **does** the reverting. On real data
  (METRICS.md) registered editors have the highest `is_revert` rate (4.6 %) and anonymous
  editors only 1.7 %, because reverting is mostly done by experienced editors.
- The vandalism model (Phase 6) needs the opposite label: "this edit **was** reverted
  later". That will come from Wikimedia's `mw-reverted` tag plus our sha1 matches, by
  linking each revert back to the edits it undid. Not the same column, and not to be confused.

## D-022 (2026-11-09, Phase 3) - Cap pyarrow < 26 and duckdb < 2

- **Problem:** on the Windows dev machine, `import pyarrow.parquet` failed with
  "DLL load failed ... An Application Control policy has blocked this file". Windows
  (Smart App Control or a similar policy) can block brand-new native files that don't yet
  have a reputation, and pyarrow 26.0.1 was 6 days old. Older native packages (confluent-kafka,
  psycopg) loaded fine.
- **Choice:** pin `pyarrow>=20,<26` and `duckdb>=1.4,<2` (resolving to pyarrow 25.0.1 and
  duckdb 1.5.6 at the time of writing), so every machine and CI use the same,
  better-established releases. The code supports both DuckDB 1.x and 2.x APIs; the full
  test suite passes on both (78 unit + 16 integration).
- **Revisit** when the next phase needs a newer feature, or once the newer releases are
  established.

## D-023 (2026-11-09, Phase 3) - A Linux "dev" container for tests, lakehouse and dbt

- **Problem:** on the Windows dev machine, an Application Control policy blocks
  pyarrow's Parquet DLL in *every* version tried (26.0.1 and 25.0.1), so the lakehouse
  and its tests can't run natively. Packages without that DLL (producer, processor) run
  fine on Windows.
- **Options:** (a) turn off Smart App Control (Windows can't turn it back on without a
  reinstall); (b) WSL 2 with a Linux Python; (c) a `dev` service in docker-compose
  (profile `tools`) built from `Dockerfile.dev`.
- **Choice:** (c). Docker Desktop is already required, nothing on Windows needs to change,
  and it's the same Linux environment CI and Airflow (Phase 4) use.
  `docker compose run --rm dev <command>` runs any command with the repo mounted at `/app`
  (edits are picked up without rebuilding). It talks to `redpanda:9092` and `postgres:5432`
  on the compose network.
- The lake directory is a **named volume** (`lake-data`) instead of the Windows bind mount,
  because SQLite (Iceberg catalog) and DuckDB rely on file locking that bind mounts
  from Windows don't guarantee. Copy files out with `docker compose cp` if needed.
- D-022's version caps stay: they cost nothing and keep CI and the container on the
  same releases.

## D-024 (2026-11-09, Phase 4) - Airflow runs WikiPulse code from its own virtualenv

- **Problem:** WikiPulse needs dbt, PyIceberg, DuckDB, pyarrow and SQLAlchemy 2.1; Airflow
  pins its own versions of several of these. Installing both into one environment risks
  breaking Airflow or our code.
- **Options:** (a) `pip install` into Airflow's environment; (b) DockerOperator (needs
  the Docker socket inside Airflow); (c) a separate virtualenv inside a custom Airflow image.
- **Choice:** (c). `Dockerfile.airflow` builds on `apache/airflow:3.4.0-python3.12` and adds
  `/opt/wikipulse/venv`. Tasks are `BashOperator`s that call the existing CLIs through
  `$WIKIPULSE_PYTHON`, so DAG files import only Airflow.
- `./src` and `./dbt` are mounted read-only, so code edits are used by the next task run
  without a rebuild (rebuild only when dependencies change). dbt's build output goes to
  the shared `lake-data` volume (`DBT_TARGET_PATH`, `DBT_LOG_PATH`).
- Airflow and the dev container share the `lake-data` volume and run as the same uid
  (`AIRFLOW_UID`, default 50000), so files either one writes stay writable by the other.
  `airflow-init` and `lake-init` fix ownership at start (volumes from earlier versions
  were root-owned).

## D-025 (2026-11-09, Phase 4) - Hourly DAG: re-process 3 hours, check the settled one

- `wikipulse_hourly_lake` runs `@hourly`. Each run rebuilds the 3 hours ending at
  `data_interval_end` (E). Late edits (the processor's p99 latency is about 13 s, and a restart
  can delay more) are picked up by the next two runs, so an hour is final about 3 hours later.
  Every step is idempotent, so the overlap costs only a few seconds.
- Templates use only `data_interval_end`. In Airflow 3, cron schedules default to
  trigger timetables where start == end, so `data_interval_start` would be misleading.
- `max_active_runs=1` plus a one-slot `lake` pool: never two writers on the Iceberg
  SQLite catalog or the DuckDB file at once.
- Retries: 2 for load/dbt tasks (transient errors); 0 for checks, because a failed check is a finding.

## D-026 (2026-11-09, Phase 4) - Data-quality checks and where alerts go (for now)

| Check | Pass | Warn | Fail |
|---|---|---|---|
| `stream_freshness` (latest `processed_at`) | <= 15 min old | 15-60 min | > 60 min or no data |
| `hourly_volume` (vs median of previous 24 h *with data*) | 0.2x-5x | > 5x (could be big news) | < 0.2x |
| `lake_reconciliation` (gold.wiki_hourly vs Postgres) | equal | - | any difference, or hour missing |
| `revert_rate` | <= 15 % | > 15 % (>= 50 edits) | - |

- Checked hour = E-2h, old enough that late events have settled (checking the hour that
  just ended would flag false mismatches).
- Volume needs 6 earlier hours of history before judging; hours when the pipeline was off
  are absent from the baseline rather than counted as zero.
- **Alerts:** every result is stored in `data_quality_checks` (history for the dashboard),
  printed in the task log, and a `fail` fails the task (red in the Airflow UI). Email and
  push delivery arrive with the alerting system in Phase 12.
- The dead-letter rate isn't checked here: it lives in Kafka/Prometheus, not Postgres. It's
  in the Prometheus metrics (D-016) and will be alerted on with Grafana in Phase 13.

## D-027 (2026-11-09, Phase 4) - Weekly retraining DAG before the model exists

- `wikipulse_weekly_retrain` (Sundays 03:17 UTC) already writes the weekly training
  snapshot: 7 days of `silver.edits` to `training/edits_<date>.parquet`, with a manifest
  holding the Iceberg snapshot id, so each model can be traced to exact data.
- `train_model` runs `python -m wikipulse.ml.train` once it exists (Phase 6); until then it
  exits 99, which Airflow treats as **skipped**, not failed or faked.

## D-028 (2026-11-09, Phase 4) - The lake is mounted at the same path in every container

- **Found while testing Phase 4:** Iceberg metadata (and the SQLite catalog) store
  **absolute** file locations. Airflow mounted the lake at `/opt/wikipulse/data` while the
  dev container used `/app/data`, so tables written by one were unreadable by the other
  ("Failed to open local file /opt/wikipulse/...").
- **Fix:** every container mounts the `lake-data` volume at `/opt/wikipulse/data`
  (`WIKIPULSE_LAKE_DIR=/opt/wikipulse/data/lake`). A lake built natively on a machine
  (`./data/lake`) is a *separate* lake; don't mix the two.
- **Migration:** a `lake-data` volume built by the Phase 3 dev container has `/app/...`
  paths baked in. Delete the volume once (`docker volume rm wikipulse_lake-data`) and let the
  next run rebuild it. The lake can be rebuilt from Postgres for any hour within retention.

## D-029 (2026-11-09, Phase 5) - Spike detector: per-page EWMA z-score, gated by editors

- **Baseline:** exponentially weighted mean and variance of each page's edits per
  5-minute window, half-life 72 windows (6 hours). Windows without edits count as zero
  and are applied lazily, in closed form, when the page next appears, so the ~99 % of
  pages that are quiet cost nothing. Baselines unseen for 3 days are deleted (by then they
  have decayed to the same state as a brand-new page).
- **Score:** `z = (edits - mean) / sqrt(var + 1.0)`. The `+ 1.0` variance floor keeps a
  page with a flat history from scoring z = 50 on a single edit; a quiet page needs about
  5 edits in 5 minutes to reach z = 4, while a page that normally gets 6 edits per window
  needs about 25.
- **Opening a trend needs all of:** z >= 4, >= 5 edits, >= 3 distinct editors, <= 50 %
  bot edits. The editor rule is the spec's "one person can't create a trend". Phase 3's
  real data showed why: the most-edited pages were often edited by a single person.
- **Closing:** after 3 consecutive windows (15 min) with z < 1. `ended_at` = end of the
  last active window. The baseline keeps learning during a trend (the slow 6-hour
  half-life means a short spike barely moves it).
- **Event time, not wall time:** a window is judged only after the *stream* has moved
  2 minutes past its end (latest edit `ts`), so replaying history (backfill) produces
  exactly the same trends as live running (tested). `detected_at` records wall-clock time.
- **Known limits:** edits arriving after their window was judged are ignored by the
  radar (they still count in the metrics); thresholds are hand-set, and the lead-time
  study (D-031) is the first evidence about them; a page that is always busy can still
  trend, but only on a large relative jump.

## D-030 (2026-11-09, Phase 5) - Page-view confirmation

- Source: Wikimedia Pageviews API, per-article, hourly, `agent=user` (excludes
  self-identified bots and automated traffic).
- **Confirmed** if any of the 4 hours starting at the trend's start hour has >= 3x the
  page's median hourly views over the previous 71 hours (hours absent from the API = 0
  views), and >= 200 views. **Not confirmed** if that hasn't happened once all 4 hours
  should have data (data delay assumed 4 h). Until then **pending**, re-checked every 30 min.
- Hourly page-view data is published with a delay: the public hourly dump for 16:00 UTC
  appeared at 18:51 UTC on 2026-11-09, so confirmation trails detection by hours. That's
  the point of measuring both: the radar flags from edits within minutes, and page views
  confirm later that the public cared.
- Etiquette: one request per trend covering 75 hours, at most 60 requests/min (limit
  200), Retry-After honoured, every hour cached in `page_views_hourly`.
- Wikis without a Pageviews project (Commons, Wikidata, `samplewiki`, ...) get
  `views_status = 'unavailable'`.
- From the cloud dev container the API answered 429 (shared IP), so confirmation was
  tested with a mocked API there; it runs for real from a home connection.

## D-031 (2026-11-09, Phase 5) - How lead time is measured

- EventStreams keeps at least 10 days of history (checked: a `since=` 10 days back
  returned events from then), so the radar can be run over a replayed day of real edits.
- For a sample of the strongest trends in that replay, the real-world event time is
  taken from public reporting (sources linked in `docs/LEAD_TIME.md`), and
  **lead time = trend start (first spiking window) - event time**. A small positive number
  means WikiPulse flagged it soon after the event; it can't be negative unless the event
  time was wrong.
- Honest limits: the sample is small and picked from WikiPulse's own detections, so it
  shows *how fast* detection is when it works, not *how many* news events it catches
  (recall). Event times from news reports are themselves approximate.

## D-032 (2026-11-09, Phase 5) - Revert gate: revert-heavy spikes aren't news

- **Found in the first real replay (26 h of enwiki):** with D-029's rules, 20 trends were
  found; 12 started in windows where 30-83 % of edits were reverts. These were vandalism
  followed by cleanup (a vandal plus two reverting editors pass the "3 editors" rule), not news.
- **Rule added:** a window can't open a trend if >= 30 % of its edits are reverts
  (`max_revert_share`). Result on the same replay: 8 trends, 6 of them news.
- **Why it's principled, not just tuning:** revert-heavy activity is exactly what the Edit
  War Detector (Phase 8) and the vandalism score (Phase 6) are for; the radar's job is
  "the world is talking about this page".
- **Caveat:** the threshold was chosen on the same data it was evaluated on
  (docs/LEAD_TIME.md says so). Re-check on a different day before trusting the precision figure.

## D-033 (2026-11-10, Phase 6) - Lift Wing comparison via its EventStreams stream

- **Options:** (a) call the Lift Wing API (`revertrisk-language-agnostic:predict`) for each
  test edit (200 requests/min limit, so about 4 hours for 50,000 edits, and re-done every
  week); (b) consume `mediawiki.page_revert_risk_prediction_change.v1`, where Wikimedia
  publishes that model's prediction for each new revision.
- **Choice:** (b), `python -m wikipulse.ml.liftwing_stream` -> `liftwing_scores`, also
  replayable with `--since`. No rate limits, full coverage, and the exact model version
  (`revertrisk-language-agnostic`, v3 on 2026-11-10) is stored with each score.
- The comparison is made on the same test edits, with Lift Wing's threshold chosen the same
  way as ours (max F1 on the same validation edits), so neither side is tuned on the test set.

## D-034 (2026-11-10, Phase 6) - Label: "reverted within W hours" by exact content hash

- Spec: "damaging if it is reverted within a set time window". An edit is reverted when a
  later edit restores the page's SHA-1 content hash to its state *before* the edit, the same
  identity test MediaWiki uses for its `mw-reverted` tag. This needed the parent revision's
  hash, so the producer now carries `parent_rev_sha1` (`page_change.prior_state`, event
  schema v2, backward compatible).
- Rollbacks of consecutive edits label each of them, up to 15 per revert (MediaWiki's default
  depth). Null edits (hash unchanged) never count as reverts.
- **W** is chosen from the measured revert-delay distribution (METRICS.md): it must cover
  most reverts while still leaving recent edits usable. Edits younger than W at the data's
  end are excluded, so "not reverted *yet*" is never labelled "not reverted".
- **Limitations, stated plainly:** partial reverts or manual rewrites aren't detected
  (missed positives); good-faith edits reverted in content disputes *are* positives (the
  label is "reverted", not "malicious", the same definition Lift Wing's revert-risk uses);
  self-reverts count.

## D-035 (2026-11-10, Phase 6) - Features: no diff text, same code for training and serving

- 31 features from the edit itself (anonymous, bot, minor, page creation, is-a-revert, byte
  change and relative change), the editor (edit count, account age, edits in the last
  1 h / 24 h, edits already reverted in the last 24 h), the comment (empty, length, caps
  ratio, profanity, "!", MediaWiki's auto-summaries such as "Blanked the page"), time (hour of
  day, weekend) and the page (edits and reverts in the last 1 h / 24 h, time since the
  previous edit, same editor as the previous edit).
- **Point in time:** windows look strictly backwards, and "already reverted" counts only
  reverts that happened before the edit. Unit-tested: appending future edits leaves every
  feature unchanged.
- **Not used:** diff text and page protection level, which need one Action API call per
  edit (~5,000/hour for enwiki articles, far beyond polite use of a 200/min shared limit).
  The spec lists them; this is a deliberate deviation. The What Changed feature (Phase 8)
  fetches diffs on demand instead.
- Training (`ml.train`) and live scoring (`ml.score`) call the same `build_features`, so
  the served features can't drift from the trained ones.

## D-036 (2026-11-10, Phase 6) - Time-based evaluation, two models, MLflow on SQLite

- Edits sorted by time: oldest 70 % train, next 10 % validation (threshold = max F1;
  LightGBM early stopping on average precision), newest 20 % test. No shuffling, so the
  test is "the future", as the spec asks.
- Models: logistic regression (standardised features, class-balanced) as the baseline;
  LightGBM (63 leaves, learning rate 0.03, early stopping) as the main model.
- Reported on test: precision, recall, F1 at the validation-chosen threshold, PR-AUC
  (average precision), ROC-AUC, base rate. PR-AUC is the headline because reverted edits
  are rare.
- MLflow with `mlflow-skinny` (tracking client only) and a SQLite backend
  (`data/mlflow/mlflow.db`, artifacts next to it). MLflow's file store is in maintenance
  mode. The UI runs from the official image (`docker compose --profile tools up mlflow`).
- Each run writes `data/models/<version>/{model.txt, meta.json}` and updates
  `current.json` and `model_runs` (`is_current`); the scorer reloads within 5 minutes.
- Training reads Postgres (7-day window), not the lake snapshot, because labels need
  content hashes (`rev_sha1`, `parent_rev_sha1`) that silver doesn't carry. The weekly
  snapshot stays as the record of what the lake looked like at training time.

## D-037 (2026-11-10, Phase 6) - Live scoring and responsible use

- `python -m wikipulse.ml.score` (container `scorer`) scores new edits every 15 s and writes
  `risk_score` and `model_version` on `edits`. `risk_score >= threshold` (from the model's
  metadata) is the high-risk feed (served by the API in Phase 10).
- The score is "estimated probability this edit gets reverted". The UI must label it as an
  automated estimate and never call a person a vandal (spec Part J); usernames are never
  model features (only counts about the account).

## D-038 (2026-11-10, Phase 7) - Databricks notebook: batch + MERGE, runnable off Databricks

- **Free tier checked (rule 1):** Databricks Free Edition is free with no credit card,
  serverless only, non-commercial, with a daily compute quota (official limitations pages,
  updated 2026-10-18 and 2026-11-05). Python is supported; R/Scala aren't.
- **Data path:** `python -m wikipulse.lake bundle` zips the raw hourly Parquet (Hive layout).
  The UI uploads files, not folder trees, into a Unity Catalog volume, and the notebook unzips
  it there.
- **Bronze:** batch read + `replaceWhere` on the days present, so re-running reloads
  exactly those days. Auto Loader would be the incremental option on Databricks, but isn't
  available in open-source Spark, and the same notebook must run in CI.
- **Silver:** `MERGE ... ON event_id` (insert new, update only if the source row is newer),
  liquid clustering on `(wiki, page_id)`, change data feed on. **Gold:** `MERGE` for hourly
  page activity; a small `CREATE OR REPLACE` daily summary.
- **Time travel:** `DESCRIBE HISTORY`, `versionAsOf`, and the change feed of the latest
  version. **OPTIMIZE** compacts and clusters silver.
- **Features at scale:** the vandalism label and point-in-time features with window
  functions (`rangeBetween(-seconds, -1)`: strictly earlier edits). The Spark label first
  disagreed with the Python one on 133 of 123,117 edits. Spark picked the *earliest* edit
  made on the restored state instead of the most recent, which wrongly included an earlier
  revert, and it lacked the 15-edit depth cap. After fixing both: **100 % agreement**, now
  asserted in CI.
- **Serverless rules respected:** no RDD/SparkContext/cache-table SQL, no DBFS,
  `_metadata.file_path` instead of `input_file_name()`, absolute paths.
- The notebook detects `dbutils`; without it (local Spark), it uses an env-var volume and the
  default catalog, and `databricks/run_local.py` runs it unchanged with Delta Lake OSS.

## D-039 (2026-11-10, Phase 7) - Raw exports carry parent_rev_sha1; Iceberg evolves in place

- The Spark labels need the parent content hash, so the raw export schema gained
  `parent_rev_sha1` (nullable). Existing Iceberg tables (like a lake built in Phases 3-6) get
  the column through `update_schema().union_by_name(...)`: a metadata-only change, where old
  data files read it as null and nothing is rewritten. Unit-tested.
- Hours exported before Phase 7 have null parent hashes, so labels for them rely on earlier
  revisions seen in the data (D-034). Re-export them (`lake run --start ...`) while they're
  still in Postgres to fill the column.

## D-040 (2026-12-29, Phase 8) - Edit war = back-and-forth reverts, scored on a saturating scale

- **Revert events** come from exact content-hash reverts (`labels.find_reverts`, the same
  logic as the model's labels), which say exactly whose edits were undone. Reverts flagged only
  by their summary ("rv", "undid") are attributed to the author of the previous revision.
  Self-reverts are ignored. A suppressed username can't be attributed, so it's skipped.
- **Episodes:** a page's revert events split wherever there's a gap of more than 24 h.
  **Edit war** = an episode with >= 3 revert events **and** at least one pair of editors who
  reverted *each other*. That second rule separates a dispute from patrollers cleaning up
  one-off vandalism (unit-tested both ways).
- **Signals stored** (spec D6): revert count, editors involved, reverting editors,
  back-and-forth pairs, most reverts by one editor in any 24 h (Wikipedia's three-revert
  rule is about more than 3), and reverted bytes.
- **Score:** raw = 8 x reverts + 20 x mutual pairs + 4 x (editors - 2) + 15 if anyone made
  more than 3 reverts in 24 h + 3 x log10(1 + reverted bytes); shown as 100 x (1 - e^(-raw/60)).
  A first version capped raw at 100, and on real data 5 of 21 wars tied at exactly 100; the
  saturating scale keeps them ranked (78.6 to 99.5 for the top six).
- **Runs** inside the radar loop every 5 minutes (no extra container), in event time
  (stream head = newest edit), upserting on (wiki, page, episode start): idempotent and
  replay-safe. A war ends 24 h after its last revert.
- **Wording rule (spec Part J):** the UI shows usernames only as Wikipedia shows them, and
  describes what happened on the page ("A reverted B 4 times"), never what a person is.
- **Bug found while testing:** rows that pass through pandas carry `NaN` for missing values,
  and `NaN` is truthy in Python, so an empty `revert_kind` looked like a summary revert (an
  ordinary edit was counted as "reverting" the previous author). Fixed with explicit string
  checks plus a regression test.

## D-041 (2026-12-29, Phase 8) - What Changed: one net diff, rule-based summary, cached

- For a page and a period, the range is [parent of the first edit, last edit], so **one**
  `action=compare` call covers every edit in the window, which keeps API use minimal
  (requests go through `WikimediaClient`: User-Agent, <= 60/min, Retry-After honoured).
- The diff (MediaWiki table format, checked against a real response on 2026-12-29) is
  parsed with the standard library: added / removed / changed lines, then wiki markup is
  stripped and changed lines are compared sentence by sentence to find what was reworded.
- The summary is **rule-based** for now ("24 edits by 6 editors in the last 12 hours added
  about 546 words, and removed about 524 words and 2 references in the 'Harry Potter' ...
  sections"), with the key changed sentences and links to the full diff, the history, and
  each edit. Phase 9 adds an AI-written summary on top of the same material.
- **Honest edge cases:** when the net diff is empty (an edit war that ended where it
  started), it says the edits cancelled each other out and how many were reverts, rather than
  "formatting changes" (found on a real edit-war page). Markup-only changes say exactly that.
- Cached in `change_summaries` by (wiki, from_revision, to_revision): built on demand, then
  served instantly until a newer edit changes the range. Attribution (CC BY-SA 4.0) is
  stored with every summary.

## D-042 (2026-12-29, Phase 9) - Gemini free tier over plain REST, with a hard daily budget

- **Problem:** spec D4/D8 need an LLM for trend explanations and cluster titles, and Part A
  rule 1 says free only.
- **Checked on Google's own pages (2026-12-29):** the Gemini API pricing page lists a
  **Free tier** ("Free of charge" input and output) for its Flash and Flash-Lite models; a key
  comes from Google AI Studio, and billing is only needed to *leave* the free tier. Free-tier
  prompts may be used by Google to improve its products, which is acceptable here because we
  only send public Wikipedia text and edit summaries (never usernames or anything private).
  Google publishes per-model free limits on the AI Studio rate-limit page rather than in the
  docs, so the defaults below are conservative and configurable.
- **Options:** Google's `google-genai` SDK; plain REST with httpx (already a dependency).
- **Choice:** plain REST, one endpoint (`models/{model}:generateContent`), JSON mode
  (`responseMimeType: application/json`), key in the `x-goog-api-key` **header** so it never
  appears in a URL or a log. Model is configurable (`WIKIPULSE_GEMINI_MODEL`, default a
  Flash-Lite model); `python -m wikipulse.ai check` lists the models the key can use and makes
  one test request.
- **Guard rails:** paced to 10 requests/min, retries 429/5xx with backoff, and a hard
  **daily budget** (`WIKIPULSE_GEMINI_MAX_PER_DAY`, default 200) enforced from the `llm_calls`
  table, which also records tokens and latency for METRICS.md. With no key everything still
  runs: explanations are skipped and clusters get plain fallback titles.

## D-043 (2026-12-29, Phase 9) - Trend explanations: numbered sources, "unclear" allowed, refresh on growth

- **Trigger:** trends confirmed by page views (spec D4). `--any-views` also explains
  unconfirmed ones, for when the Pageviews API is unreachable (our cloud IP is often 429'd).
- **Material**, each a numbered source with a link: S1 the REST page summary (cached a day in
  `page_summaries`), S2 up to 20 distinct human edit summaries from the trend (section
  markers made readable, **usernames removed**, see D-045), S3 the Phase 8 net diff of the
  whole trend (one Action API call, reused from the `change_summaries` cache).
- **Prompt rules:** only the given material, no outside knowledge or guessed events; 2-3
  neutral sentences; describe the page, never the editors; say it is **unclear** when the
  edits don't explain the spike; reply as JSON with the source ids used. The reply is
  validated (non-empty text, verdict, only real source ids) and stored with the cited
  sources, the model name and a prompt version.
- **Refresh:** a new explanation only when the trend has at least **doubled** in edits *and*
  gained 10 or more since the last one; history is kept (latest row wins).
- **Labelling:** shown as "AI-generated from the sources below" with CC BY-SA attribution.

## D-044 (2026-12-29, Phase 9) - Story clusters: MiniLM embeddings + average-linkage clustering

- **Embeddings:** `sentence-transformers/all-MiniLM-L6-v2` on CPU (free, local, 384-dim),
  over "title. short description. first two sentences of the lead". It's an optional extra
  (`.[ai]`); CPU-only PyTorch keeps the image a few GB smaller than the default CUDA build.
- **Clustering, tried first:** scikit-learn's HDBSCAN (the spec's example). On our sizes
  (tens of trending pages) it was unreliable: three near-identical vectors came out as
  **all noise** with `leaf` selection, and `eom` dropped one of the three. That is expected
  behaviour for a density method on tiny sets, not a bug we can tune away.
- **Choice:** average-linkage agglomerative clustering on cosine distance, cut at
  1 - 0.40, so two groups merge only when their **mean pairwise cosine similarity** is at
  least 0.40, then each member must average at least 0.35 with the rest. Cohesion is pairwise
  on purpose: similarity to the centroid flatters pairs (two pages with cosine 0.15 both score
  about 0.76 against their midpoint), which let "Ancient Egypt" + "Python" through in an early
  version. Thresholds were tuned on real page titles and are checked in CI against the real
  model (`pytest -m ai`).
- **Second check:** the LLM writes the headline *and* says whether the pages really share a
  story; if not, the group is dropped.
- **Outliers:** the LLM may also name pages that belong to a different topic; they are
  dropped and remembered (`clusters.excluded_trend_ids`) so later runs keep them out. Found
  on real data: "2026-27 Liverpool F.C. season" sat at similarity 0.46 inside an NFL story,
  while "2026 Chilean presidential election" (which does belong with its candidates) scores
  0.435 in the tuning set, so no threshold separates the two; the LLM can.
- **Stability:** each new group is matched to the active clusters by the **overlap
  coefficient** (|A & B| / min(|A|, |B|) >= 0.5, ties by Jaccard), so a story keeps its id and
  title as pages join *and* as older pages age out. Jaccard was used first and split a real
  story in two when 4 of its 7 pages left the 24 h window (3/7 = 0.43). A story is retitled only
  when membership changes a lot (Jaccard < 0.67) or it still has a fallback title (fallback
  titles are recomputed every run). Clusters whose pages stop trending (24 h, event time) are
  retired. `trends.cluster_id` points at the current story.
- **Where it runs:** the `ai` compose service (pipeline profile) runs explanations + stories
  every 10 minutes; it uses the dev image because that has PyTorch, keeping the slim
  pipeline image unchanged.

## D-045 (2026-12-29, Phase 9) - Never send usernames to the LLM

- **Problem:** spec Part J (edit views describe pages, not people) and our own prompt rule
  "never name editors". A dry run on the real 2026 Serbian presidential election trend showed
  automatic summaries carry usernames: "Undid revision 1393583843 by
  [[Special:Contributions/X|X]] ([[User talk:X|talk]])", temporary accounts (`~2026-...`),
  rollback's plain-text "to last version by X", citation-bot "Suggested by X", and bots
  signing their own summaries.
- **Choice:** `clean_comment` replaces any user / talk / contributions link and temporary
  account with "an editor", reduces other wiki links to their text, rewrites the rollback and
  "Suggested by" patterns, and replaces every plain-text occurrence of the names of the
  page's editors in the trend window (whole words). Bot summaries are left out entirely.
- **Measured** on 364,621 real human summaries: username-like tokens drop from 4.63 % to
  0.30 %, and the remaining matches checked by hand are ordinary words or article names that
  happen to be usernames; 0 of 23 real trends had a username in the material. Unit tests use
  the real summaries.

## D-046 (2027-01-02, Phase 9 follow-up) - Fixes from the first real Gemini run

- The owner's run (7 explanations, 1 story) was good, with two issues: 3 of 7 replies wrote
  the source ids into the prose ("... [S2, S3]", "Sources S1, S2, S3"), and the story title
  named a category ("Iranian Politicians and Diplomats") rather than the event.
- **Fixes:** ids are stripped from the text (the cited sources are already stored and shown
  with links), with the real replies as test cases; the title prompt now includes each page's
  first lead sentence and asks for the shared *event*.

## D-047 (2027-01-02, Phase 10) - API: FastAPI, sync handlers on a psycopg pool, published OpenAPI

- **FastAPI** (spec Part F) with Pydantic response models, so validation and the OpenAPI
  docs (`/docs`, `/openapi.json`) come from one place. The schema is also committed as
  `docs/openapi.json`, and a unit test fails when it is stale.
- **Sync handlers + `psycopg_pool`** rather than async: the rest of the codebase (queries,
  What Changed, the edit war timeline) is synchronous psycopg, and FastAPI runs sync
  handlers in a thread pool. Measured on real data, p50 is about 5 ms per request
  (METRICS.md), so async would add complexity without a visible gain.
- **Event time:** "last 24 hours" means 24 hours before the newest stored edit, like the
  radar and stories, so a replayed or paused stream still shows its latest activity;
  responses include `as_of`.
- **Versioned paths** (`/v1/...`), attribution (CC BY-SA 4.0) in every data response,
  `Cache-Control` on the widget endpoint, CORS open for **GET only** (public data, no
  cookies), Prometheus metrics at `/metrics`, and `/healthz` for the host.
- **Responsible use:** the high-risk feed and page views show risk scores **without
  usernames**, with a label saying it is an automated estimate, so a score never sits next
  to a person's name. Edit war timelines keep usernames as Wikipedia shows them (D-040),
  with a note that they describe edit patterns, not people.

## D-048 (2027-01-02, Phase 10) - Access: anonymous, API keys, and a service token; in-memory limits

- **Who can call what:** the public endpoints are open (the website and the embeddable
  widget need them without sign-up) at 60 requests/min per IP. An **API key**
  (`X-API-Key`, default 600/min) raises the limit and identifies usage; keys are 256-bit
  random strings stored only as SHA-256 hashes, shown once, revocable, at most 5 per
  account. `/v1/me/*` acts for a signed-in user and accepts only the web app's server,
  which sends a shared **service token** plus the Auth.js user id: browsers never hold the
  token, and the API never handles passwords or sessions.
- **Rate limiting:** a token bucket per caller (burst up to the limit, then limit/min),
  returning `429` with `Retry-After`, plus `X-RateLimit-Limit/Remaining` on every response.
  It is kept **in process memory**: right for one instance (the free hosting plan runs
  one); several instances would need a shared store such as Redis. Behind a proxy the
  client IP comes from `X-Forwarded-For` only when `WIKIPULSE_API_TRUST_PROXY=1`, so the
  header can't be spoofed to dodge the limit otherwise.
- **Accounts schema:** migration 0007 creates the tables exactly as Auth.js's Postgres
  adapter expects (`users`, `accounts`, `sessions`, `verification_token`), plus
  `password_hash` for email + password sign-in, so the Next.js app (Phase 11) plugs in
  without another migration. Watchlists, preferences (validated time zone, quiet hours as a
  pair, 1-60 alerts/hour), push subscriptions and the notification log (Phase 12) hang off
  `users` with `ON DELETE CASCADE`, so **deleting an account removes everything**;
  `/v1/me/export` returns everything stored about the user (spec D1).

## D-049 (2027-01-02, Phase 11) - Frontend stack and pinned versions

- **Stack (spec Part F):** Next.js 16 (App Router, React 19 Server Components),
  TypeScript, Tailwind CSS 4, Recharts, and shadcn/ui-style components (written into
  `web/src/components/ui` with class-variance-authority + tailwind-merge, as shadcn
  intends, not installed as a package). Tests: Vitest + Testing Library.
- **Versions are pinned exactly** in `web/package.json` (with `package-lock.json`):
  - **Auth.js v5 is still a beta** (`next-auth@5.0.0-beta.32`; the stable line is v4). We use
    v5 because it is the version built for the App Router and the one `@auth/pg-adapter`
    targets; both resolve to the same `@auth/core` 0.41.3. Pinning keeps a beta from
    changing under us.
  - **TypeScript 6.0.x, ESLint 9.39:** `eslint-config-next` 16 supports TypeScript < 6.1
    and its bundled plugins only ESLint <= 9 (ESLint 10 gave peer conflicts), even though
    npm marks ESLint 9 as out of support.
- **Rendering:** every page is rendered per request (`dynamic = "force-dynamic"`), since
  all of it is live data and the build must not need a running API. Server-side `fetch`
  caches public API responses for 10-60 s; user data is never cached.
- **Live updates:** pages with live data re-render their server data every 30 s while the
  tab is visible (`router.refresh()`), with a pause button. This is simpler than a
  websocket and matches how often the API's data changes. Charts don't animate, so a
  refresh doesn't replay an animation.
- `output: "standalone"` gives a small Node server for the Docker image; Next's anonymous
  telemetry is switched off (`NEXT_TELEMETRY_DISABLED=1`).

## D-050 (2027-01-02, Phase 11) - Sign-in: Auth.js credentials + optional Google, JWT sessions

- **Email + password:** sign-up is a server action that validates (zod; passwords of at
  least 10 characters), hashes with **bcrypt (cost 12)** and inserts into `users`
  (unique, case-insensitive email). Sign-in uses Auth.js's Credentials provider against
  that hash. Failed sign-ins are throttled per email (10 per 15 minutes, in memory).
- **Google** is enabled only when `AUTH_GOOGLE_ID`/`AUTH_GOOGLE_SECRET` are set (a free
  OAuth client); `@auth/pg-adapter` stores those users and accounts in the same tables.
- **Sessions are signed JWT cookies** (`AUTH_SECRET`): the Credentials provider requires
  them, and they need no session table lookups. The user id in the token is what the web
  server sends to the API as `X-User-Id`, with the service token (D-048). The browser
  never sees the service token; all API calls happen on the server, including the
  What Changed loader, which goes through the app's own `/api/what-changed` route.
- **Deferred to Phase 12 (needs an email provider):** email verification and password
  reset (spec D1). Until then, an email address is not proven to belong to the user, so
  Phase 12 must verify it before sending alerts to it.

## D-051 (2027-01-02, Phase 11) - Embeddable widget: sandboxed iframe, framing allowed only there

- The widget is an iframe of `/embed/trending`, added by a one-line script
  (`/widget.js`) that other sites paste with a `<div data-wikipulse-trending>`. The
  script only inserts the iframe (it reads nothing from the host page), and the iframe is
  `sandbox`ed (no scripts from us run on the host, links open in a new tab).
- Framing policy: `Content-Security-Policy: frame-ancestors *` on `/embed/*` only; every
  other page sends `frame-ancestors 'none'` (no clickjacking of the signed-in pages).
- **Bugs found by the end-to-end run on real data (and fixed):** React 19 resets a form
  after its action, so a failed sign-up wiped what was typed (actions now return the
  typed values, never passwords, to refill the form); Node's time-zone list still says
  "Asia/Calcutta", so a user saved as "Asia/Kolkata" would have been silently reset to
  UTC on the next save (the list now uses current names and always includes the saved
  one); disabled quiet-hours inputs weren't submitted when ticked before the page
  finished loading (inputs are always enabled now; the checkbox decides); API validation
  errors were shown as raw JSON (now one readable sentence).
