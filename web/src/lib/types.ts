// Shapes returned by the WikiPulse API (see docs/openapi.json).

export interface ExplanationShort {
  text: string;
  verdict: "explained" | "unclear";
  label: string;
}

export interface Source {
  id: string;
  kind: string;
  title: string;
  url: string | null;
  excerpt: string;
}

export interface Explanation extends ExplanationShort {
  sources: Source[];
  model: string;
  created_at: string;
}

export interface StoryRef { cluster_id: number; title: string }

export interface Trend {
  trend_id: number;
  wiki: string;
  page_id: number;
  page_title: string;
  page_url: string | null;
  status: "open" | "ended";
  started_at: string;
  peak_at: string;
  ended_at: string | null;
  peak_zscore: number;
  total_edits: number;
  distinct_editors: number;
  views_status: string;
  views_ratio: number | null;
  story: StoryRef | null;
  explanation: ExplanationShort | null;
}

export interface TrendWindow { window_start: string; edits: number; distinct_editors: number; zscore: number }

export interface TrendDetail extends Omit<Trend, "explanation"> {
  explanation: Explanation | null;
  windows: TrendWindow[];
  attribution: string;
}

export interface TrendList { as_of: string | null; trends: Trend[]; attribution: string }

export interface StoryPage {
  trend_id: number;
  wiki: string;
  page_title: string;
  page_url: string | null;
  similarity: number;
  explanation: ExplanationShort | null;
}

export interface Story {
  cluster_id: number;
  title: string;
  title_source: "AI-generated" | "automatic";
  status: "active" | "retired";
  cohesion: number;
  updated_at: string;
  pages: StoryPage[];
}

export interface EditWar {
  war_id: number;
  wiki: string;
  page_id: number;
  page_title: string;
  page_url: string | null;
  status: "active" | "ended";
  started_at: string;
  last_revert_at: string;
  ended_at: string | null;
  revert_count: number;
  editors_involved: number;
  mutual_pairs: number;
  score: number;
}

export interface TimelineEvent {
  ts: string;
  reverter: string | null;
  reverted: string[];
  reverted_bytes: number;
  revision_id: number;
  diff_url: string | null;
}

export interface EditWarDetail extends EditWar { timeline: TimelineEvent[]; note: string; attribution: string }

export interface RiskyEdit {
  revision_id: number;
  wiki: string;
  page_title: string;
  page_url: string | null;
  ts: string;
  bytes_delta: number | null;
  risk_score: number;
  model_version: string | null;
  diff_url: string | null;
}

export interface RiskyEditList { threshold: number | null; label: string; edits: RiskyEdit[]; attribution: string }

export interface MinutePoint { minute: string; edits: number; bot_edits: number; anon_edits: number; new_pages: number; reverts: number }

export interface LiveStats {
  wiki: string;
  as_of: string | null;
  minutes: number;
  edits_per_minute: number;
  bot_share: number;
  anon_share: number;
  new_pages_per_minute: number;
  reverts_per_minute: number;
  series: MinutePoint[];
}

export interface PagePoint { window_start: string; edits: number; distinct_editors: number; reverts: number }

export interface RecentEdit {
  revision_id: number;
  ts: string;
  bytes_delta: number | null;
  is_revert: boolean;
  risk_score: number | null;
  diff_url: string | null;
}

export interface PageView {
  wiki: string;
  page_id: number;
  page_title: string;
  page_url: string | null;
  description: string | null;
  extract: string | null;
  as_of: string | null;
  edits_24h: number;
  editors_24h: number;
  reverts_24h: number;
  activity: PagePoint[];
  recent_edits: RecentEdit[];
  trends: Trend[];
  edit_wars: EditWar[];
  attribution: string;
}

export interface WhatChanged {
  page_title: string;
  edits: number;
  editors: number | null;
  summary: string;
  cached: boolean;
  key_changes: { kind: string; text?: string; before?: string; after?: string }[];
  links: { diff?: string; history?: string; page?: string };
  attribution: string;
}

export interface WidgetItem { page_title: string; page_url: string | null; started_at: string; explanation: string | null }

export interface WatchItem { item_id: number; type: "page" | "keyword" | "category"; wiki: string; value: string; created_at: string }

export interface Preferences {
  email_alerts: boolean;
  push_alerts: boolean;
  sensitivity: "big" | "notable";
  max_alerts_per_hour: number;
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  digest_enabled: boolean;
  digest_time: string;
  time_zone: string;
}

export interface ApiKeyInfo { key_id: number; name: string; prefix: string; rate_limit_per_minute: number; created_at: string; last_used_at: string | null }

export interface Me { id: number; name: string | null; email: string | null; watchlist_items: number; api_keys: number }
