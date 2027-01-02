"""WikiPulse API (FastAPI).

Public, read-only endpoints under /v1 (trends, stories, edit wars, high-risk edits, page
views, What Changed, live stats, widget). Anyone may call them; an API key (header
`X-API-Key`) raises the rate limit. Endpoints under /v1/me act for a signed-in user and
are called only by the web app's server, which proves itself with a service token.

Run:  python -m wikipulse.api serve         (docs at http://localhost:8000/docs)
"""

from __future__ import annotations

import hmac
import logging
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg_pool import ConnectionPool

from wikipulse import __version__
from wikipulse.api import keys as apikeys
from wikipulse.api import models as m
from wikipulse.api import queries as q
from wikipulse.api.ratelimit import RateLimiter
from wikipulse.config import Settings, load_settings

log = logging.getLogger("wikipulse.api")

REQUESTS = Counter("wikipulse_api_requests_total", "API requests", ["route", "status"])
LATENCY = Histogram("wikipulse_api_request_seconds", "API request latency", ["route"])
RATE_LIMITED = Counter("wikipulse_api_rate_limited_total", "Requests refused with 429", ["kind"])

DESCRIPTION = """
Real-time Wikipedia intelligence: trending pages (with AI explanations and their sources),
story clusters, edit wars, high-risk edits and What Changed summaries.

**Access.** Public endpoints need no key: anonymous callers get a modest per-IP rate
limit. Send an API key in the `X-API-Key` header for a higher limit. Every response
carries `X-RateLimit-Limit` and `X-RateLimit-Remaining`; a `429` carries `Retry-After`.

**Attribution.** Data comes from Wikipedia and the Wikimedia Foundation; Wikipedia text
is available under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
Show the attribution and link back to the article wherever you show this data.

**Responsible use.** Risk scores are automated estimates, not accusations. Edit war data
describes edit patterns on pages, not people. WikiPulse is independent and not
affiliated with the Wikimedia Foundation.
"""

TAGS = [
    {"name": "trends", "description": "Breaking News Radar trends and AI explanations"},
    {"name": "stories", "description": "Trending pages grouped into stories"},
    {"name": "edit wars", "description": "Pages where editors keep reverting each other"},
    {"name": "edits", "description": "High-risk edit feed (automated estimates)"},
    {"name": "pages", "description": "Everything about one page, and What Changed"},
    {"name": "live", "description": "Whole-wiki activity and the embeddable widget"},
    {"name": "me", "description": "Signed-in user; called by the web app's server only"},
    {"name": "system", "description": "Health and metrics"},
]


# --- callers and rate limits -----------------------------------------------------------


class Caller:
    def __init__(self, kind: str, key: str, limit: int, user_id: int | None = None):
        self.kind, self.key, self.limit, self.user_id = kind, key, limit, user_id


def _client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    with request.app.state.pool.connection() as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


def identify(
    request: Request,
    conn: Conn,
    x_api_key: Annotated[str | None, Header(description="Your API key (optional)")] = None,
    authorization: Annotated[str | None, Header(include_in_schema=False)] = None,
) -> Caller:
    s: Settings = request.app.state.settings
    token = (authorization or "").removeprefix("Bearer ").strip()
    if token and s.api_service_token and hmac.compare_digest(token, s.api_service_token):
        caller = Caller("service", "service", s.api_service_limit)
    elif x_api_key:
        found = apikeys.lookup(conn, x_api_key)
        if found is None:
            raise HTTPException(401, "invalid or revoked API key")
        caller = Caller("key", f"key:{found.key_id}", found.rate_limit_per_minute, found.user_id)
    else:
        ip = _client_ip(request, s.api_trust_proxy)
        caller = Caller("anonymous", f"ip:{ip}", s.api_anon_limit)
    decision = request.app.state.limiter.hit(caller.key, caller.limit)
    request.state.rate = decision
    if not decision.allowed:
        RATE_LIMITED.labels(caller.kind).inc()
        raise HTTPException(
            429, f"rate limit of {caller.limit} requests per minute exceeded",
            headers={"Retry-After": str(decision.retry_after_s)},
        )  # fmt: skip
    return caller


Who = Annotated[Caller, Depends(identify)]


def signed_in_user(
    caller: Who,
    x_user_id: Annotated[int | None, Header(description="Auth.js user id (web app only)")] = None,
) -> int:
    if caller.kind != "service":
        raise HTTPException(401, "this endpoint is only for the WikiPulse web app's server")
    if x_user_id is None:
        raise HTTPException(400, "X-User-Id header is required")
    return x_user_id


UserId = Annotated[int, Depends(signed_in_user)]
WikiQ = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]*wiki$", description="e.g. enwiki")]


def not_found(what: str) -> HTTPException:
    return HTTPException(404, f"{what} not found")


# --- public routes ---------------------------------------------------------------------

public = APIRouter(prefix="/v1", responses={429: {"model": m.Problem}})


@public.get("/stats/live", response_model=m.LiveStats, tags=["live"],
            summary="Edits per minute, bot and anonymous share, new pages")  # fmt: skip
def live(conn: Conn, _: Who, wiki: str = Query("enwiki", pattern=r"^[a-z][a-z0-9_]*wiki$"),
         minutes: int = Query(60, ge=1, le=1440)):  # fmt: skip
    return q.live_stats(conn, wiki, minutes)


@public.get("/trends", response_model=m.TrendList, tags=["trends"],
            summary="Trending pages, newest or strongest first")  # fmt: skip
def list_trends(
    conn: Conn, _: Who,
    status: Literal["open", "ended", "all"] = "all",
    hours: float = Query(24, gt=0, le=168, description="Active within this many hours"),
    wiki: WikiQ = None,
    confirmed_only: bool = Query(False, description="Only trends confirmed by page views"),
    sort: Literal["recent", "strength"] = "recent",
    limit: int = Query(50, ge=1, le=200),
):  # fmt: skip
    return q.trends(conn, status=status, hours=hours, wiki=wiki, confirmed_only=confirmed_only,
                    sort=sort, limit=limit)  # fmt: skip


@public.get("/trends/{trend_id}", response_model=m.TrendDetail, tags=["trends"],
            summary="One trend: timeline, AI explanation with sources, story",
            responses={404: {"model": m.Problem}})  # fmt: skip
def get_trend(conn: Conn, _: Who, trend_id: int = Path(ge=1)):
    t = q.trend(conn, trend_id)
    if t is None:
        raise not_found("trend")
    return t


@public.get("/stories", response_model=m.StoryList, tags=["stories"],
            summary="Story clusters (largest first)")  # fmt: skip
def list_stories(conn: Conn, _: Who, status: Literal["active", "retired", "all"] = "active",
                 limit: int = Query(20, ge=1, le=100)):  # fmt: skip
    return {"stories": q.stories(conn, status=status, limit=limit)}


@public.get("/stories/{cluster_id}", response_model=m.StoryDetail, tags=["stories"],
            responses={404: {"model": m.Problem}})  # fmt: skip
def get_story(conn: Conn, _: Who, cluster_id: int = Path(ge=1)):
    found = q.stories(conn, cluster_id=cluster_id, limit=1)
    if not found:
        raise not_found("story")
    return found[0]


@public.get("/edit-wars", response_model=m.EditWarList, tags=["edit wars"],
            summary="Edit wars, fiercest or most recent first")  # fmt: skip
def list_wars(
    conn: Conn, _: Who,
    status: Literal["active", "ended", "all"] = "active",
    min_score: float = Query(0, ge=0, le=100),
    sort: Literal["score", "recent"] = "score",
    wiki: WikiQ = None,
    limit: int = Query(50, ge=1, le=200),
):  # fmt: skip
    return {"wars": q.edit_wars(conn, status=status, min_score=min_score, sort=sort,
                                limit=limit, wiki=wiki)}  # fmt: skip


@public.get("/edit-wars/{war_id}", response_model=m.EditWarDetail, tags=["edit wars"],
            summary="One edit war with its revert-by-revert timeline",
            responses={404: {"model": m.Problem}})  # fmt: skip
def get_war(conn: Conn, _: Who, war_id: int = Path(ge=1)):
    w = q.edit_war(conn, war_id)
    if w is None:
        raise not_found("edit war")
    return w


@public.get("/edits/high-risk", response_model=m.RiskyEditList, tags=["edits"],
            summary="Newest edits scored above the model's threshold")  # fmt: skip
def high_risk(conn: Conn, _: Who, wiki: WikiQ = None, hours: float = Query(24, gt=0, le=168),
              limit: int = Query(50, ge=1, le=200)):  # fmt: skip
    return q.risky_edits(conn, wiki=wiki, hours=hours, limit=limit)


@public.get("/pages/{wiki}/{title:path}/what-changed", response_model=m.WhatChanged,
            tags=["pages"], summary="Plain-English summary of a page's recent edits",
            responses={404: {"model": m.Problem}, 503: {"model": m.Problem}})  # fmt: skip
def what_changed(request: Request, conn: Conn, _: Who,
                 wiki: str = Path(pattern=r"^[a-z][a-z0-9_]*wiki$"), title: str = Path(),
                 hours: float = Query(24, gt=0, le=168)):  # fmt: skip
    from wikipulse.changes.service import what_changed as build
    from wikipulse.wikimedia.http import WikimediaUnavailable

    page = q.find_page(conn, wiki, title)
    if page is None:
        raise not_found("page")
    try:
        result = build(conn, request.app.state.wikimedia, wiki, page["page_id"], hours=hours)
    except WikimediaUnavailable as exc:
        raise HTTPException(503, "Wikipedia's API is busy; try again shortly") from exc
    return result


@public.get("/pages/{wiki}/{title:path}", response_model=m.PageView, tags=["pages"],
            summary="A page's activity, recent edits, trends and edit wars",
            responses={404: {"model": m.Problem}})  # fmt: skip
def get_page(request: Request, conn: Conn, _: Who,
             wiki: str = Path(pattern=r"^[a-z][a-z0-9_]*wiki$"), title: str = Path()):  # fmt: skip
    from wikipulse.ai.summaries import get_summary

    page = q.find_page(conn, wiki, title)
    if page is None:
        raise not_found("page")
    try:
        summary = get_summary(conn, request.app.state.wikimedia, wiki, page["page_title"])
    except Exception as exc:  # the summary is a nice-to-have; the page view must still work
        log.warning("page summary unavailable for %s: %s", page["page_title"], exc)
        summary = None
    return q.page_view(conn, wiki, page["page_title"], summary)


@public.get("/widget/trending", response_model=m.Widget, tags=["live"],
            summary="Small 'Trending now' list for the embeddable widget")  # fmt: skip
def widget(request: Request, response: Response, conn: Conn, _: Who,
           wiki: str = Query("enwiki", pattern=r"^[a-z][a-z0-9_]*wiki$"),
           limit: int = Query(5, ge=1, le=10)):  # fmt: skip
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"items": q.widget(conn, wiki, limit),
            "more_url": request.app.state.settings.app_url or None}  # fmt: skip


# --- signed-in user routes ---------------------------------------------------------------

me = APIRouter(prefix="/v1/me", tags=["me"],
               responses={401: {"model": m.Problem}, 404: {"model": m.Problem}})  # fmt: skip


def _require_user(conn: psycopg.Connection, user_id: int) -> dict:
    u = q.user(conn, user_id)
    if u is None:
        raise not_found("user")
    return u


@me.get("", response_model=m.User)
def get_me(conn: Conn, user_id: UserId):
    return _require_user(conn, user_id)


@me.get("/watchlist", response_model=list[m.WatchItem])
def get_watchlist(conn: Conn, user_id: UserId):
    _require_user(conn, user_id)
    return q.rows(conn, "SELECT item_id, type, wiki, value, created_at FROM watchlist_items "
                  "WHERE user_id = %s ORDER BY created_at", (user_id,))  # fmt: skip


@me.post("/watchlist", response_model=m.WatchItem, status_code=201,
         responses={409: {"model": m.Problem}})  # fmt: skip
def add_watch(conn: Conn, user_id: UserId, item: m.WatchItemIn):
    _require_user(conn, user_id)
    count = conn.execute("SELECT count(*) FROM watchlist_items WHERE user_id = %s",
                         (user_id,)).fetchone()[0]  # fmt: skip
    if count >= 200:
        raise HTTPException(409, "watchlist is full (200 items)")
    try:
        return q.one(conn, "INSERT INTO watchlist_items (user_id, type, wiki, value) "
                     "VALUES (%s, %s, %s, %s) RETURNING item_id, type, wiki, value, created_at",
                     (user_id, item.type, item.wiki, item.value))  # fmt: skip
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "already on the watchlist") from exc


@me.delete("/watchlist/{item_id}", status_code=204)
def delete_watch(conn: Conn, user_id: UserId, item_id: int):
    cur = conn.execute("DELETE FROM watchlist_items WHERE item_id = %s AND user_id = %s",
                       (item_id, user_id))  # fmt: skip
    if cur.rowcount == 0:
        raise not_found("watchlist item")
    return Response(status_code=204)


PREF_FIELDS = list(m.Preferences.model_fields)


@me.get("/preferences", response_model=m.Preferences)
def get_prefs(conn: Conn, user_id: UserId):
    _require_user(conn, user_id)
    row = q.one(conn, f"SELECT {', '.join(PREF_FIELDS)} FROM preferences WHERE user_id = %s",
                (user_id,))  # fmt: skip
    return row or m.Preferences()


@me.put("/preferences", response_model=m.Preferences)
def put_prefs(conn: Conn, user_id: UserId, prefs: m.Preferences):
    _require_user(conn, user_id)
    values = prefs.model_dump()
    cols = ", ".join(PREF_FIELDS)
    marks = ", ".join(f"%({f})s" for f in PREF_FIELDS)
    updates = ", ".join(f"{f} = EXCLUDED.{f}" for f in PREF_FIELDS)
    conn.execute(f"INSERT INTO preferences (user_id, {cols}) VALUES (%(user_id)s, {marks}) "
                 f"ON CONFLICT (user_id) DO UPDATE SET {updates}, updated_at = now()",
                 {**values, "user_id": user_id})  # fmt: skip
    return prefs


@me.get("/api-keys", response_model=list[m.ApiKeyInfo])
def list_keys(conn: Conn, user_id: UserId):
    _require_user(conn, user_id)
    return q.rows(conn, "SELECT key_id, name, prefix, rate_limit_per_minute, created_at, "
                  "last_used_at FROM api_keys WHERE user_id = %s AND revoked_at IS NULL "
                  "ORDER BY created_at", (user_id,))  # fmt: skip


@me.post("/api-keys", response_model=m.NewApiKey, status_code=201,
         responses={409: {"model": m.Problem}})  # fmt: skip
def create_key(conn: Conn, user_id: UserId, body: m.ApiKeyIn):
    u = _require_user(conn, user_id)
    if u["api_keys"] >= 5:
        raise HTTPException(409, "at most 5 active API keys per account")
    key, key_id = apikeys.create_key(conn, body.name, user_id)
    row = q.one(conn, "SELECT key_id, name, prefix, rate_limit_per_minute, created_at, "
                "last_used_at FROM api_keys WHERE key_id = %s", (key_id,))  # fmt: skip
    return {**row, "key": key}


@me.delete("/api-keys/{key_id}", status_code=204)
def revoke_key(conn: Conn, user_id: UserId, key_id: int):
    if not apikeys.revoke(conn, key_id, user_id):
        raise not_found("API key")
    return Response(status_code=204)


@me.get("/export", summary="Everything stored about the user (data export)")
def export(conn: Conn, user_id: UserId):
    u = _require_user(conn, user_id)
    return {
        "user": q.one(conn, 'SELECT id, name, email, "emailVerified" AS email_verified, '
                      "created_at FROM users WHERE id = %s", (user_id,)),
        "watchlist": get_watchlist(conn, user_id),
        "preferences": get_prefs(conn, user_id),
        "api_keys": list_keys(conn, user_id),
        "notifications": q.rows(conn, "SELECT channel, kind, subject, status, created_at "
                                "FROM notification_log WHERE user_id = %s ORDER BY created_at",
                                (user_id,)),
        "counts": {"watchlist_items": u["watchlist_items"], "api_keys": u["api_keys"]},
    }  # fmt: skip


@me.delete("", status_code=204, summary="Delete the account and all its data")
def delete_me(conn: Conn, user_id: UserId):
    cur = conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    if cur.rowcount == 0:
        raise not_found("user")
    return Response(status_code=204)


# --- system ---------------------------------------------------------------------------------

system = APIRouter(tags=["system"])


@system.get("/healthz", response_model=m.Health)
def health(request: Request):
    try:
        with request.app.state.pool.connection(timeout=5) as conn:
            head = q.stream_head(conn)
        return {"status": "ok", "database": True, "stream_head": head, "version": __version__}
    except Exception:
        return JSONResponse(status_code=503, content={
            "status": "degraded", "database": False, "stream_head": None,
            "version": __version__})  # fmt: skip


@system.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# --- app -------------------------------------------------------------------------------------


def create_app(settings: Settings | None = None, *, wikimedia=None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.pool.open(wait=True, timeout=30)
        try:
            yield
        finally:
            app.state.pool.close()

    app = FastAPI(
        title="WikiPulse API", version=__version__, description=DESCRIPTION,
        openapi_tags=TAGS, lifespan=lifespan,
        license_info={"name": "Code: MIT. Data: CC BY-SA 4.0 (Wikipedia)"},
    )  # fmt: skip
    app.state.settings = settings
    app.state.limiter = RateLimiter()
    app.state.pool = ConnectionPool(
        settings.database_url, min_size=1, max_size=settings.api_pool_size,
        kwargs={"autocommit": True}, open=False, check=ConnectionPool.check_connection,
    )  # fmt: skip
    if wikimedia is None:
        from wikipulse.wikimedia.http import WikimediaClient

        wikimedia = WikimediaClient(settings.user_agent)
    app.state.wikimedia = wikimedia

    # Public data may be read from any site (the widget); only GET, no cookies.
    exposed = ["X-RateLimit-Limit", "X-RateLimit-Remaining", "Retry-After"]
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"],
                       allow_headers=["X-API-Key"], expose_headers=exposed)  # fmt: skip

    @app.middleware("http")
    async def observe(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        name = getattr(route, "path", "unmatched")
        LATENCY.labels(name).observe(time.perf_counter() - started)
        REQUESTS.labels(name, str(response.status_code)).inc()
        rate = getattr(request.state, "rate", None)
        if rate is not None:
            response.headers["X-RateLimit-Limit"] = str(rate.limit)
            response.headers["X-RateLimit-Remaining"] = str(rate.remaining)
        return response

    app.include_router(public)
    app.include_router(me)
    app.include_router(system)
    return app
