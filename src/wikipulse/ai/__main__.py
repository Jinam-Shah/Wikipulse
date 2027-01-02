"""AI trend explanations and story clusters (Phase 9).

python -m wikipulse.ai explain                 # explain confirmed trends that are due
python -m wikipulse.ai explain --any-views     # ...also trends page views haven't confirmed
python -m wikipulse.ai explain --trend 42      # (re)explain one trend now
python -m wikipulse.ai explain --trend 42 --dry-run   # show the prompt, call no LLM
python -m wikipulse.ai stories                 # rebuild story clusters
python -m wikipulse.ai run --loop              # both, every 10 minutes (the `ai` service)
python -m wikipulse.ai show                    # print the current stories and explanations
python -m wikipulse.ai check                   # test the Gemini key and model (1 request)

Needs GEMINI_API_KEY for explanations and AI titles; without it, explanations are
skipped and clusters get plain fallback titles. Times are event time (the newest edit).
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import time
from datetime import datetime

import psycopg

log = logging.getLogger("wikipulse.ai")


def _now(conn, arg: str | None) -> datetime:
    if arg:
        return datetime.fromisoformat(arg.replace("Z", "+00:00"))
    now = conn.execute("SELECT max(ts) FROM edits").fetchone()[0]
    if now is None:
        raise SystemExit("no edits in the database yet")
    return now


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m wikipulse.ai", description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["explain", "stories", "run", "show", "check"])
    p.add_argument("--any-views", action="store_true",
                   help="also explain trends that page views have not confirmed")  # fmt: skip
    p.add_argument("--trend", type=int, help="explain (or show) just this trend")
    p.add_argument("--dry-run", action="store_true",
                   help="with explain --trend: print the prompt, call no LLM")  # fmt: skip
    p.add_argument("--limit", type=int, default=20, help="most trends to explain per run")
    p.add_argument("--now", help="override event time 'now' (ISO 8601)")
    p.add_argument("--loop", action="store_true", help="with run: repeat every --interval")
    p.add_argument("--interval", type=float, default=600)
    p.add_argument("--log-level", default="INFO")
    args = p.parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")  # fmt: skip
    for noisy in ("httpx", "httpx2", "sentence_transformers", "huggingface_hub", "urllib3"):
        logging.getLogger(noisy).setLevel("WARNING")

    from wikipulse.ai import explain, stories
    from wikipulse.ai.llm import from_settings
    from wikipulse.config import load_settings
    from wikipulse.db.__main__ import upgrade
    from wikipulse.wikimedia.http import WikimediaClient

    settings = load_settings()
    if args.command == "check":
        return check(settings)
    upgrade(settings.database_url)
    wm = WikimediaClient(settings.user_agent)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        llm = from_settings(settings, conn)
        if llm is None and args.command in ("explain", "run"):
            log.warning("GEMINI_API_KEY is not set: explanations are skipped, "
                        "story titles use the fallback")  # fmt: skip

        if args.command == "show":
            if args.trend:
                print(json.dumps(explain.latest(conn, args.trend), indent=2, default=str))
            else:
                print(json.dumps(stories.active_stories(conn), indent=2, default=str))
                rows = conn.execute(
                    "SELECT DISTINCT ON (trend_id) trend_id FROM trend_explanations "
                    "ORDER BY trend_id, created_at DESC"
                ).fetchall()
                for (tid,) in rows[-10:]:
                    e = explain.latest(conn, tid)
                    print(f"\n[{tid}] {e['page_title']} ({e['verdict']}): {e['text']}")
            return 0

        if args.command == "explain" and args.trend:
            if llm is None and not args.dry_run:
                raise SystemExit("GEMINI_API_KEY is not set (or use --dry-run)")
            row = conn.execute(
                "SELECT trend_id, wiki, page_id, page_title, started_at, "
                "last_active_window + interval '5 minutes', total_edits, distinct_editors, "
                "peak_zscore, views_ratio FROM trends WHERE trend_id = %s",
                (args.trend,),
            ).fetchone()
            if not row:
                raise SystemExit(f"no trend {args.trend}")
            if args.dry_run:
                facts = explain.TrendFacts(*row)
                sources = explain.gather(conn, wm, facts)
                print("SYSTEM:\n" + explain.SYSTEM + "\n\nPROMPT:\n")
                print(explain.build_prompt(facts, sources))
                print("\nSOURCE LINKS:")
                for s in sources:
                    print(f"  [{s.id}] {s.url}")
                return 0
            exp = explain.explain_trend(conn, llm, wm, explain.TrendFacts(*row))
            print(f"{exp.verdict}: {exp.text}")
            for s in exp.sources:
                print(f"  [{s.id}] {s.title}: {s.url}")
            return 0

        embedder = None
        stop = {"flag": False}
        signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
        while True:
            now = _now(conn, args.now)
            if args.command in ("explain", "run") and llm is not None:
                t0 = time.monotonic()
                ok, failed = explain.run(conn, llm, wm, now, any_views=args.any_views,
                                         limit=args.limit)  # fmt: skip
                log.info("explanations: %d written, %d failed (%.1fs)", ok, failed,
                         time.monotonic() - t0)  # fmt: skip
            if args.command in ("stories", "run"):
                if embedder is None:
                    embedder = stories.SentenceTransformerEmbedder(settings.embedding_model)
                t0 = time.monotonic()
                r = stories.update_stories(conn, embedder, llm, wm, now)
                log.info("stories: %d candidate trends -> %d groups; %d active (%d new, %d kept, "
                         "%d retired; LLM: %d titled, %d rejected, %d outlier pages dropped) "
                         "in %.1fs", r.candidates, r.groups, r.active, r.created, r.kept,
                         r.retired, r.titled_by_llm, r.rejected_by_llm, r.outliers_removed,
                         time.monotonic() - t0)  # fmt: skip
            if not (args.command == "run" and args.loop) or stop["flag"]:
                break
            for _ in range(int(args.interval)):
                if stop["flag"]:
                    break
                time.sleep(1)
            if stop["flag"]:
                break
    return 0


def check(settings) -> int:
    """Is the key valid, is the configured model available, does a JSON request work?"""
    from wikipulse.ai.llm import GeminiClient, LLMError

    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not set (see .env.example)")
        return 1
    client = GeminiClient(settings.gemini_api_key, settings.gemini_model)
    try:
        models = client.list_models()
    except LLMError as exc:
        print(f"could not list models: {exc}")
        return 1
    flash = sorted(m for m in models if "flash" in m)
    print(f"key OK; {len(models)} models available; flash models: {', '.join(flash)}")
    if settings.gemini_model not in models:
        print(f"configured model {settings.gemini_model!r} is NOT available to this key; "
              "set WIKIPULSE_GEMINI_MODEL in .env to one of the flash models above")  # fmt: skip
        return 1
    t0 = time.monotonic()
    try:
        reply = client.generate_json(
            'Reply with JSON only: {"ok": true}', "Health check.", temperature=0
        )
    except LLMError as exc:
        print(f"test request failed: {exc}")
        return 1
    print(f"model {reply.model}: {reply.data} in {time.monotonic() - t0:.1f}s "
          f"({reply.input_tokens} input / {reply.output_tokens} output tokens)")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
