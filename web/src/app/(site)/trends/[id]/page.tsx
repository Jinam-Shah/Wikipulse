import Link from "next/link";
import { notFound } from "next/navigation";

import { TrendChart } from "@/components/charts";
import { ExplanationCard } from "@/components/explanation";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { WhatChanged } from "@/components/what-changed";
import { api } from "@/lib/api";
import type { TrendDetail } from "@/lib/types";
import { formatDateTime, formatNumber, pageHref } from "@/lib/utils";

export default async function TrendPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const t = await api.find<TrendDetail>(`/v1/trends/${id}`);
  if (!t) notFound();

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <p className="text-sm text-slate-500"><Link href="/trends" className="hover:underline">Trends</Link> /</p>
        <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {t.status === "open" ? <Badge variant="live">Trending</Badge> : <Badge>Ended {formatDateTime(t.ended_at)}</Badge>}
          {t.views_status === "confirmed" && (
            <Badge variant="info">Page views {t.views_ratio ? `${t.views_ratio.toFixed(1)}× normal` : "confirmed"}</Badge>
          )}
          {t.story && <Link href={`/stories/${t.story.cluster_id}`}><Badge variant="ai">Story: {t.story.title}</Badge></Link>}
          {t.page_url && <a href={t.page_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">Read on Wikipedia ↗</a>}
          <Link href={pageHref(t.wiki, t.page_title)} className="text-sky-700 hover:underline">Page activity</Link>
        </div>
      </div>

      <Card><CardContent className="pt-4"><ExplanationCard explanation={t.explanation} /></CardContent></Card>

      <div className="grid gap-3 sm:grid-cols-4">
        {[
          ["Started", formatDateTime(t.started_at)],
          ["Peak", formatDateTime(t.peak_at)],
          ["Edits", formatNumber(t.total_edits)],
          ["Spike strength", `${t.peak_zscore.toFixed(1)}σ`],
        ].map(([k, v]) => (
          <Card key={k}><CardContent className="pt-4"><p className="text-xs text-slate-500">{k}</p><p className="font-semibold">{v}</p></CardContent></Card>
        ))}
      </div>

      <Card>
        <CardHeader><CardTitle>Edit rate during the trend</CardTitle></CardHeader>
        <CardContent><TrendChart windows={t.windows} /></CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>What changed on the page</CardTitle></CardHeader>
        <CardContent><WhatChanged wiki={t.wiki} title={t.page_title} /></CardContent>
      </Card>

      <p className="text-xs text-slate-500">{t.attribution}</p>
    </div>
  );
}
