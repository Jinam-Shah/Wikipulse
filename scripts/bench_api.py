"""Latency and throughput of the main API endpoints against a running API.

    python -m wikipulse.api keys create --name bench --limit 100000   # note the key
    python scripts/bench_api.py --key wp_... [--base http://localhost:8000] [-n 200] [-c 8]

For each endpoint: n requests split over c concurrent clients; prints p50 / p95 / max
latency and requests per second. What Changed is left out (it calls Wikimedia's API).
"""

from __future__ import annotations

import argparse
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

ENDPOINTS = [
    "/healthz",
    "/v1/stats/live?minutes=60",
    "/v1/trends?hours=168&limit=50",
    "/v1/trends?hours=168&sort=strength&limit=10",
    "/v1/stories?status=all",
    "/v1/edit-wars?status=all&limit=50",
    "/v1/edits/high-risk?hours=168&limit=50",
    "/v1/widget/trending",
]


def run(base: str, path: str, key: str | None, n: int, c: int) -> dict:
    headers = {"X-API-Key": key} if key else {}
    with httpx.Client(base_url=base, headers=headers, timeout=30) as client:
        client.get(path).raise_for_status()  # warm-up

        def one(_):
            t0 = time.perf_counter()
            r = client.get(path)
            r.raise_for_status()
            return (time.perf_counter() - t0) * 1000

        start = time.perf_counter()
        with ThreadPoolExecutor(c) as pool:
            times = sorted(pool.map(one, range(n)))
        elapsed = time.perf_counter() - start
    return {"p50": statistics.median(times), "p95": times[int(0.95 * (len(times) - 1))],
            "max": times[-1], "rps": n / elapsed}  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8000")
    p.add_argument("--key")
    p.add_argument("-n", type=int, default=200)
    p.add_argument("-c", type=int, default=8)
    a = p.parse_args()
    print(f"{'endpoint':48} {'p50 ms':>7} {'p95 ms':>7} {'max ms':>7} {'req/s':>7}")
    for path in ENDPOINTS:
        r = run(a.base, path, a.key, a.n, a.c)
        print(f"{path:48} {r['p50']:7.1f} {r['p95']:7.1f} {r['max']:7.1f} {r['rps']:7.0f}")


if __name__ == "__main__":
    main()
