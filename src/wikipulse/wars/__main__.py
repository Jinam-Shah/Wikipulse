"""Edit War Detector command line.

python -m wikipulse.wars              # detect wars in recent edits, print the hottest
python -m wikipulse.wars --timeline 12345    # revert timeline of the war with that id
"""

from __future__ import annotations

import argparse

import psycopg

from wikipulse.config import load_settings
from wikipulse.db.__main__ import upgrade
from wikipulse.wars.store import detect, timeline


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m wikipulse.wars")
    p.add_argument("--timeline", type=int, metavar="WAR_ID")
    p.add_argument("--top", type=int, default=10)
    args = p.parse_args(argv)
    settings = load_settings()
    upgrade(settings.database_url)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.timeline:
            row = conn.execute(
                "SELECT wiki, page_id, page_title, started_at, last_revert_at FROM edit_wars "
                "WHERE war_id = %s",
                (args.timeline,),
            ).fetchone()
            if not row:
                print("no such war")
                return 1
            wiki, page_id, title, start, end = row
            print(f"{title} ({wiki}) {start:%Y-%m-%d %H:%M} -> {end:%Y-%m-%d %H:%M} UTC")
            for ev in timeline(conn, wiki, page_id, start, end):
                print(
                    f"  {ev['ts'][:16]}  {ev['reverter']} reverted {', '.join(ev['reverted'])}"
                    f"  ({ev['reverted_bytes']} bytes)  {ev['diff_url']}"
                )
            return 0
        r = detect(conn)
        print(
            f"scanned {r.pages_scanned} pages with recent reverts; "
            f"{r.wars_upserted} war episodes stored; {r.active} active (stream head {r.head})"
        )
        for row in conn.execute(
            "SELECT war_id, status, round(score::numeric, 1), page_title, revert_count, "
            "editors_involved, mutual_pairs, max_reverts_one_editor_24h FROM edit_wars "
            "ORDER BY status, score DESC LIMIT %s",
            (args.top,),
        ):
            print(
                "  #{} {:6} score={:5} {} - {} reverts, {} editors, {} back-and-forth pairs, "
                "max {} by one editor in 24 h".format(*row)
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
