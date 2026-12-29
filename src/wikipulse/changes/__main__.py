"""What Changed command line.

python -m wikipulse.changes "Taylor Swift"            # last 24 hours on enwiki
python -m wikipulse.changes "Taylor Swift" --hours 1
"""

from __future__ import annotations

import argparse
import logging

import psycopg

from wikipulse.changes.service import what_changed
from wikipulse.config import load_settings
from wikipulse.db.__main__ import upgrade
from wikipulse.wikimedia.http import WikimediaClient


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m wikipulse.changes")
    p.add_argument("page", help="page title (or page id)")
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--wiki", default="enwiki")
    args = p.parse_args(argv)
    logging.basicConfig(level="WARNING", format="%(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    upgrade(settings.database_url)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        r = what_changed(conn, WikimediaClient(settings.user_agent), args.wiki, args.page,
                         args.hours)  # fmt: skip
    if r is None:
        print("page not found in recent edits")
        return 1
    print(r["summary"] + ("  (cached)" if r.get("cached") else ""))
    for k in r.get("key_changes", []):
        if k["kind"] == "reworded":
            print(f"  ~ reworded: '{k['before'][:160]}' -> '{k['after'][:160]}'")
        else:
            print(f"  {'+' if k['kind'] == 'added' else '-'} {k['kind']}: {k['text'][:200]}")
    if r.get("links"):
        print("Full diff:", r["links"]["diff"])
        print(r["attribution"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
