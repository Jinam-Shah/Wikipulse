"""Pack raw hourly Parquet exports into one zip, for uploading to a Databricks volume.

The Databricks UI uploads files, not folder trees, so the Hive-style layout
(date=YYYY-MM-DD/hour=HH/edits.parquet) travels inside a zip, and the notebook unzips it
in the volume. Parquet is already compressed, so the zip only stores the files (no
recompression).
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

from wikipulse.lake.paths import LakePaths


@dataclass(frozen=True)
class Bundle:
    path: Path
    hours: int
    rows: int
    bytes: int


def make_bundle(paths: LakePaths, hours: list[datetime], out_dir: Path) -> Bundle:
    out_dir.mkdir(parents=True, exist_ok=True)
    present = [h for h in hours if (paths.raw_hour_dir(h) / "edits.parquet").exists()]
    if not present:
        raise FileNotFoundError("no raw hourly exports in that range; run the lake first")
    name = f"wikipulse_raw_{present[0]:%Y%m%dT%H}_{present[-1]:%Y%m%dT%H}.zip"
    target = out_dir / name
    rows = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as zf:
        for h in present:
            f = paths.raw_hour_dir(h) / "edits.parquet"
            rows += pq.read_metadata(f).num_rows
            zf.write(f, f.relative_to(paths.raw_edits.parent).as_posix())
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "created_at": datetime.now(UTC).isoformat(),
                    "first_hour": present[0].isoformat(),
                    "last_hour": present[-1].isoformat(),
                    "hours": len(present),
                    "rows": rows,
                    "layout": "edits/date=YYYY-MM-DD/hour=HH/edits.parquet",
                },
                indent=2,
            ),
        )
    return Bundle(target, len(present), rows, target.stat().st_size)
