import Link from "next/link";

import { ExplanationInline } from "@/components/explanation";
import { Badge } from "@/components/ui/badge";
import type { Trend } from "@/lib/types";
import { formatNumber, pageHref, timeAgo } from "@/lib/utils";

export function TrendRow({ trend, now }: { trend: Trend; now?: Date }) {
  return (
    <li className="space-y-1 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={`/trends/${trend.trend_id}`} className="font-medium text-slate-900 hover:underline">
          {trend.page_title}
        </Link>
        {trend.status === "open" ? <Badge variant="live">Trending</Badge> : <Badge>Ended</Badge>}
        {trend.views_status === "confirmed" && <Badge variant="info">Page views confirmed</Badge>}
        {trend.story && (
          <Link href={`/stories/${trend.story.cluster_id}`}><Badge variant="ai">Story: {trend.story.title}</Badge></Link>
        )}
      </div>
      <p className="text-xs text-slate-500">
        {formatNumber(trend.total_edits)} edits · up to {trend.distinct_editors} editors per 5 min · spike{" "}
        {trend.peak_zscore.toFixed(1)}σ · started {timeAgo(trend.started_at, now)} ·{" "}
        <Link className="text-sky-700 hover:underline" href={pageHref(trend.wiki, trend.page_title)}>page activity</Link>
      </p>
      <ExplanationInline explanation={trend.explanation} />
    </li>
  );
}
