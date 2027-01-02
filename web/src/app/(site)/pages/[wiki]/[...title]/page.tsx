import Link from "next/link";
import { notFound } from "next/navigation";

import { PageActivityChart } from "@/components/charts";
import { RiskBadge } from "@/components/risk";
import { AsOf, Empty } from "@/components/states";
import { TrendRow } from "@/components/trend-row";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { WhatChanged } from "@/components/what-changed";
import { api } from "@/lib/api";
import type { PageView } from "@/lib/types";
import { formatBytes, formatDateTime, formatNumber } from "@/lib/utils";

export default async function PagePage({ params }: { params: Promise<{ wiki: string; title: string[] }> }) {
  const { wiki, title } = await params;
  if (!/^[a-z][a-z0-9_]*wiki$/.test(wiki)) notFound();
  const name = title.map(decodeURIComponent).join("/");
  const p = await api.find<PageView>(`/v1/pages/${wiki}/${encodeURIComponent(name)}`);
  if (!p) notFound();

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold tracking-tight">{p.page_title}</h1>
        {p.description && <p className="text-slate-600">{p.description}</p>}
        <div className="flex flex-wrap gap-3 text-sm">
          {p.page_url && <a href={p.page_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">Read on Wikipedia ↗</a>}
          <AsOf iso={p.as_of} />
        </div>
      </div>

      {p.extract && (
        <Card><CardContent className="pt-4 text-sm text-slate-700">
          <p>{p.extract}</p>
          <p className="mt-2 text-xs text-slate-500">From Wikipedia, CC BY-SA 4.0.</p>
        </CardContent></Card>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        {[["Edits, last 24 h", p.edits_24h], ["Editors, last 24 h", p.editors_24h], ["Reverts, last 24 h", p.reverts_24h]].map(([k, v]) => (
          <Card key={k}><CardContent className="pt-4"><p className="text-xs text-slate-500">{k}</p><p className="text-xl font-semibold tabular-nums">{formatNumber(Number(v))}</p></CardContent></Card>
        ))}
      </div>

      <Card>
        <CardHeader><CardTitle>Activity (5-minute windows)</CardTitle></CardHeader>
        <CardContent>{p.activity.length ? <PageActivityChart points={p.activity} /> : <Empty>No edits in the last 24 hours.</Empty>}</CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>What changed</CardTitle></CardHeader>
        <CardContent><WhatChanged wiki={p.wiki} title={p.page_title} /></CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Recent edits</CardTitle></CardHeader>
          <CardContent>
            <ul className="divide-y divide-slate-100 text-sm">
              {p.recent_edits.map((e) => (
                <li key={e.revision_id} className="flex flex-wrap items-center gap-2 py-2">
                  <span className="text-slate-500">{formatDateTime(e.ts)}</span>
                  <span className="tabular-nums">{formatBytes(e.bytes_delta)}</span>
                  {e.is_revert && <Badge variant="warn">revert</Badge>}
                  <RiskBadge score={e.risk_score} />
                  {e.diff_url && <a href={e.diff_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">diff</a>}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Trends and edit wars</CardTitle></CardHeader>
          <CardContent>
            {p.trends.length === 0 && p.edit_wars.length === 0 && <Empty>None in the last 7 days.</Empty>}
            <ul className="divide-y divide-slate-100">{p.trends.map((t) => <TrendRow key={t.trend_id} trend={t} />)}</ul>
            <ul className="text-sm">
              {p.edit_wars.map((w) => (
                <li key={w.war_id} className="py-1">
                  <Link href={`/edit-wars/${w.war_id}`} className="hover:underline">Edit war, score {w.score.toFixed(0)}</Link>{" "}
                  <span className="text-slate-500">({w.revert_count} reverts, {w.status})</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
      <p className="text-xs text-slate-500">{p.attribution}</p>
    </div>
  );
}
