import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { EditsPerMinuteChart } from "@/components/charts";
import { RISK_NOTE, RiskBadge } from "@/components/risk";
import { AsOf, Empty } from "@/components/states";
import { TrendRow } from "@/components/trend-row";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { EditWar, LiveStats, RiskyEditList, Story, TrendList } from "@/lib/types";
import { formatBytes, formatNumber, formatPercent, pageHref, timeAgo } from "@/lib/utils";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <CardContent className="pt-4">
        <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
        {hint && <p className="text-xs text-slate-500">{hint}</p>}
      </CardContent>
    </Card>
  );
}

export default async function Dashboard() {
  const [live, trends, stories, risky, wars] = await Promise.all([
    api.get<LiveStats>("/v1/stats/live?minutes=60", 10),
    api.get<TrendList>("/v1/trends?hours=24&sort=strength&limit=8"),
    api.get<{ stories: Story[] }>("/v1/stories?limit=6"),
    api.get<RiskyEditList>("/v1/edits/high-risk?hours=24&limit=8", 10),
    api.get<{ wars: EditWar[] }>("/v1/edit-wars?limit=5"),
  ]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">English Wikipedia, live</h1>
          <AsOf iso={live.as_of} />
        </div>
        <AutoRefresh seconds={30} />
      </div>

      <section aria-label="Live activity" className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Edits per minute" value={formatNumber(live.edits_per_minute, 1)} hint={`average of the last ${live.minutes} min`} />
        <Stat label="By bots" value={formatPercent(live.bot_share)} />
        <Stat label="Anonymous / temporary" value={formatPercent(live.anon_share)} />
        <Stat label="New pages per minute" value={formatNumber(live.new_pages_per_minute, 1)} />
      </section>

      <Card>
        <CardHeader><CardTitle>Edits per minute</CardTitle></CardHeader>
        <CardContent>
          {live.series.length ? <EditsPerMinuteChart series={live.series} /> : <Empty>No activity yet.</Empty>}
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Trending now</CardTitle>
            <CardDescription>Pages editing far above their normal rate, with several editors involved.</CardDescription>
          </CardHeader>
          <CardContent>
            {trends.trends.length ? (
              <ul className="divide-y divide-slate-100">{trends.trends.map((t) => <TrendRow key={t.trend_id} trend={t} />)}</ul>
            ) : <Empty>Nothing is trending in the last 24 hours.</Empty>}
            <Link href="/trends" className="text-sm text-sky-700 hover:underline">All trends →</Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Stories</CardTitle>
            <CardDescription>Trending pages about the same story.</CardDescription>
          </CardHeader>
          <CardContent>
            {stories.stories.length ? (
              <ul className="space-y-3">
                {stories.stories.map((s) => (
                  <li key={s.cluster_id}>
                    <Link href={`/stories/${s.cluster_id}`} className="font-medium hover:underline">{s.title}</Link>
                    {s.title_source === "AI-generated" && <Badge variant="ai" className="ml-2">AI title</Badge>}
                    <p className="text-xs text-slate-500">{s.pages.map((p) => p.page_title).join(" · ")}</p>
                  </li>
                ))}
              </ul>
            ) : <Empty>No stories right now.</Empty>}
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>High-risk edits</CardTitle>
            <CardDescription>{RISK_NOTE}</CardDescription>
          </CardHeader>
          <CardContent>
            {risky.edits.length ? (
              <ul className="divide-y divide-slate-100 text-sm">
                {risky.edits.map((e) => (
                  <li key={e.revision_id} className="flex flex-wrap items-center gap-2 py-2">
                    <Link href={pageHref(e.wiki, e.page_title)} className="font-medium hover:underline">{e.page_title}</Link>
                    <RiskBadge score={e.risk_score} threshold={risky.threshold} />
                    <span className="text-xs text-slate-500">{formatBytes(e.bytes_delta)} bytes · {timeAgo(e.ts)}</span>
                    {e.diff_url && <a href={e.diff_url} target="_blank" rel="noreferrer" className="text-xs text-sky-700 hover:underline">diff</a>}
                  </li>
                ))}
              </ul>
            ) : <Empty>No high-risk edits in the last 24 hours (or no model trained yet).</Empty>}
            <Link href="/high-risk" className="text-sm text-sky-700 hover:underline">Full feed →</Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Edit wars</CardTitle>
            <CardDescription>Pages where editors keep reverting each other.</CardDescription>
          </CardHeader>
          <CardContent>
            {wars.wars.length ? (
              <ul className="divide-y divide-slate-100 text-sm">
                {wars.wars.map((w) => (
                  <li key={w.war_id} className="flex flex-wrap items-center gap-2 py-2">
                    <Link href={`/edit-wars/${w.war_id}`} className="font-medium hover:underline">{w.page_title}</Link>
                    <Badge variant={w.score >= 80 ? "danger" : "warn"}>score {w.score.toFixed(0)}</Badge>
                    <span className="text-xs text-slate-500">{w.revert_count} reverts · {w.editors_involved} editors</span>
                  </li>
                ))}
              </ul>
            ) : <Empty>No active edit wars.</Empty>}
            <Link href="/edit-wars" className="text-sm text-sky-700 hover:underline">All edit wars →</Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
