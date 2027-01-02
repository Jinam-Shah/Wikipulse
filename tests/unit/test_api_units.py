"""API building blocks without a database: rate limiter, keys, models, OpenAPI."""

from __future__ import annotations

import json
from datetime import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from wikipulse.api import keys
from wikipulse.api.models import Preferences, WatchItemIn
from wikipulse.api.ratelimit import RateLimiter


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_bucket_allows_a_burst_then_refuses_with_retry_after():
    clock = Clock()
    rl = RateLimiter(clock)
    decisions = [rl.hit("ip:1", 3) for _ in range(4)]
    assert [d.allowed for d in decisions] == [True, True, True, False]
    assert [d.remaining for d in decisions[:3]] == [2, 1, 0]
    assert decisions[3].retry_after_s == 20  # 3/min refills one token every 20 s
    clock.t += 20
    assert rl.hit("ip:1", 3).allowed
    assert rl.hit("ip:2", 3).allowed  # callers don't share buckets


def test_refill_is_capped_and_idle_buckets_are_forgotten():
    clock = Clock()
    rl = RateLimiter(clock, idle_ttl_s=600)
    rl.hit("a", 60)
    clock.t += 3600  # an hour idle refills to the limit, not beyond
    assert rl.hit("a", 60).remaining == 59
    rl.hit("b", 60)
    clock.t += 601
    rl.hit("c", 60)  # triggers the sweep
    assert len(rl) == 1


def test_keys_are_random_prefixed_and_stored_as_hashes():
    a, b = keys.new_key(), keys.new_key()
    assert a != b and a.startswith("wp_") and len(a) == 46
    assert keys.hash_key(a) == keys.hash_key(a) != keys.hash_key(b)
    assert len(keys.hash_key(a)) == 64 and a not in keys.hash_key(a)
    assert keys.display_prefix(a) == a[:10]


def test_watch_item_is_normalised():
    assert WatchItemIn(type="page", value="  Storm_Zed  ").value == "Storm Zed"
    assert WatchItemIn(type="category", value="Category:Storms").value == "Storms"
    with pytest.raises(ValidationError):
        WatchItemIn(type="page", value="   ")
    with pytest.raises(ValidationError):
        WatchItemIn(type="user", value="x")
    with pytest.raises(ValidationError):
        WatchItemIn(type="page", value="x", wiki="en.wikipedia.org")


def test_preferences_validate_time_zone_and_quiet_hours():
    p = Preferences(time_zone="Asia/Kolkata", quiet_hours_start="22:00", quiet_hours_end="07:00")
    assert p.quiet_hours_start == time(22, 0)
    with pytest.raises(ValidationError, match="unknown time zone"):
        Preferences(time_zone="Mars/Base")
    with pytest.raises(ValidationError, match="both"):
        Preferences(quiet_hours_start="22:00")
    with pytest.raises(ValidationError):
        Preferences(max_alerts_per_hour=0)


def test_openapi_schema_is_complete_and_published_copy_is_current():
    from wikipulse.api.__main__ import openapi_schema

    schema = openapi_schema()
    paths = schema["paths"]
    for p in ["/v1/trends", "/v1/trends/{trend_id}", "/v1/stories", "/v1/edit-wars",
              "/v1/edit-wars/{war_id}", "/v1/edits/high-risk", "/v1/pages/{wiki}/{title}",
              "/v1/pages/{wiki}/{title}/what-changed", "/v1/stats/live",
              "/v1/widget/trending", "/v1/me/watchlist", "/v1/me/preferences",
              "/v1/me/api-keys", "/v1/me/export", "/healthz"]:  # fmt: skip
        assert p in paths, p
    for p, ops in paths.items():
        if p.startswith("/v1/") and not p.startswith("/v1/me"):
            assert "429" in ops["get"]["responses"], p
    assert "CC BY-SA 4.0" in schema["info"]["description"]
    published = json.loads(Path("docs/openapi.json").read_text())
    assert published == json.loads(json.dumps(schema)), (
        "docs/openapi.json is stale: run `python -m wikipulse.api openapi > docs/openapi.json`"
    )
