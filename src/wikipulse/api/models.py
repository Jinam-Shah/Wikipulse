"""Response and request models: these drive validation and the OpenAPI docs."""

from __future__ import annotations

from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

ATTRIBUTION = (
    "Data from Wikipedia and the Wikimedia Foundation. Wikipedia text is available under "
    "CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/)."
)


class Attributed(BaseModel):
    attribution: str = ATTRIBUTION


# --- public data ---------------------------------------------------------------------


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool
    stream_head: datetime | None = Field(None, description="Time of the newest edit stored")
    version: str


class MinutePoint(BaseModel):
    minute: datetime
    edits: int
    bot_edits: int
    anon_edits: int
    new_pages: int
    reverts: int


class LiveStats(Attributed):
    wiki: str
    as_of: datetime | None = Field(description="End of the newest complete minute")
    minutes: int
    edits_per_minute: float
    bot_share: float = Field(description="Share of edits made by bots (0-1)")
    anon_share: float = Field(description="Share of edits by anonymous/temporary accounts")
    new_pages_per_minute: float
    reverts_per_minute: float
    series: list[MinutePoint]


class ExplanationShort(BaseModel):
    text: str
    verdict: Literal["explained", "unclear"]
    label: str = "AI-generated from Wikipedia sources"


class Source(BaseModel):
    id: str
    kind: str
    title: str
    url: str | None
    excerpt: str


class Explanation(ExplanationShort):
    sources: list[Source]
    model: str
    created_at: datetime


class StoryRef(BaseModel):
    cluster_id: int
    title: str


class TrendSummary(BaseModel):
    trend_id: int
    wiki: str
    page_id: int
    page_title: str
    page_url: str | None
    status: Literal["open", "ended"]
    started_at: datetime
    peak_at: datetime
    ended_at: datetime | None
    peak_zscore: float
    total_edits: int
    distinct_editors: int = Field(description="Most distinct editors in one 5-minute window")
    views_status: str = Field(description="pending | confirmed | not_confirmed | unavailable")
    views_ratio: float | None
    story: StoryRef | None
    explanation: ExplanationShort | None


class TrendWindow(BaseModel):
    window_start: datetime
    edits: int
    distinct_editors: int
    zscore: float


class TrendDetail(Attributed, TrendSummary):
    explanation: Explanation | None  # type: ignore[assignment]
    windows: list[TrendWindow]


class TrendList(Attributed):
    as_of: datetime | None
    trends: list[TrendSummary]


class StoryPage(BaseModel):
    trend_id: int
    wiki: str
    page_title: str
    page_url: str | None
    similarity: float
    explanation: ExplanationShort | None = None


class Story(BaseModel):
    cluster_id: int
    title: str
    title_source: Literal["AI-generated", "automatic"]
    status: Literal["active", "retired"]
    cohesion: float
    updated_at: datetime
    pages: list[StoryPage]


class StoryList(Attributed):
    stories: list[Story]


class StoryDetail(Attributed, Story):
    pass


class EditWarSummary(BaseModel):
    war_id: int
    wiki: str
    page_id: int
    page_title: str
    page_url: str | None
    status: Literal["active", "ended"]
    started_at: datetime
    last_revert_at: datetime
    ended_at: datetime | None
    revert_count: int
    editors_involved: int
    mutual_pairs: int
    score: float = Field(description="0-100; higher means a fiercer back-and-forth")


class TimelineEvent(BaseModel):
    ts: datetime
    reverter: str | None
    reverted: list[str]
    reverted_bytes: int
    revision_id: int
    diff_url: str | None


class EditWarList(Attributed):
    wars: list[EditWarSummary]


class EditWarDetail(Attributed, EditWarSummary):
    timeline: list[TimelineEvent]
    note: str = "Describes edit patterns on the page, not the people involved."


class RiskyEdit(BaseModel):
    revision_id: int
    wiki: str
    page_title: str
    page_url: str | None
    ts: datetime
    bytes_delta: int | None
    risk_score: float
    model_version: str | None
    diff_url: str | None


class RiskyEditList(Attributed):
    threshold: float | None
    label: str = (
        "Automated estimate of the chance an edit gets reverted. It is a probability, "
        "not an accusation, and says nothing about the person who made the edit."
    )
    edits: list[RiskyEdit]


class PagePoint(BaseModel):
    window_start: datetime
    edits: int
    distinct_editors: int
    reverts: int


class RecentEdit(BaseModel):
    revision_id: int
    ts: datetime
    bytes_delta: int | None
    is_revert: bool
    risk_score: float | None
    diff_url: str | None


class PageView(Attributed):
    wiki: str
    page_id: int
    page_title: str
    page_url: str | None
    description: str | None
    extract: str | None
    as_of: datetime | None
    edits_24h: int
    editors_24h: int
    reverts_24h: int
    activity: list[PagePoint]
    recent_edits: list[RecentEdit]
    trends: list[TrendSummary]
    edit_wars: list[EditWarSummary]


class WhatChanged(Attributed):
    wiki: str
    page_id: int
    page_title: str
    hours: float | None = None
    edits: int
    editors: int | None = None
    summary: str
    cached: bool
    key_changes: list[dict] = []
    sections: list[str] = []
    links: dict = {}


class WidgetItem(BaseModel):
    page_title: str
    page_url: str | None
    started_at: datetime
    explanation: str | None


class Widget(Attributed):
    title: str = "Trending on Wikipedia now"
    items: list[WidgetItem]
    more_url: str | None = None


# --- signed-in user (called by the web app's server) -------------------------------


class User(BaseModel):
    id: int
    name: str | None
    email: str | None
    watchlist_items: int
    api_keys: int


class WatchItemIn(BaseModel):
    type: Literal["page", "keyword", "category"]
    value: str = Field(min_length=1, max_length=255)
    wiki: str = Field("enwiki", pattern=r"^[a-z][a-z0-9_]*wiki$")

    @field_validator("value")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.replace("_", " ").split())
        if not v:
            raise ValueError("value is empty")
        return v.removeprefix("Category:") if v.startswith("Category:") else v


class WatchItem(WatchItemIn):
    item_id: int
    created_at: datetime


class Preferences(BaseModel):
    email_alerts: bool = True
    push_alerts: bool = False
    sensitivity: Literal["big", "notable"] = "big"
    max_alerts_per_hour: int = Field(5, ge=1, le=60)
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    digest_enabled: bool = True
    digest_time: time = time(8, 0)
    time_zone: str = "UTC"

    @field_validator("time_zone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {v!r}") from exc
        return v

    @model_validator(mode="after")
    def _quiet_pair(self) -> Preferences:
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("set both quiet_hours_start and quiet_hours_end, or neither")
        return self


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ApiKeyInfo(BaseModel):
    key_id: int
    name: str
    prefix: str
    rate_limit_per_minute: int
    created_at: datetime
    last_used_at: datetime | None


class NewApiKey(ApiKeyInfo):
    key: str = Field(description="Shown once. Send it as the X-API-Key header.")


class Problem(BaseModel):
    detail: str
