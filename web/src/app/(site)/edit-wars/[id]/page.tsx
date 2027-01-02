import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { WhatChanged } from "@/components/what-changed";
import { api } from "@/lib/api";
import type { EditWarDetail } from "@/lib/types";
import { formatDateTime, formatNumber, pageHref } from "@/lib/utils";

export default async function EditWarPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const w = await api.find<EditWarDetail>(`/v1/edit-wars/${id}`);
  if (!w) notFound();
  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <p className="text-sm text-slate-500"><Link href="/edit-wars" className="hover:underline">Edit wars</Link> /</p>
        <h1 className="text-2xl font-bold tracking-tight">{w.page_title}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant={w.score >= 80 ? "danger" : "warn"}>Score {w.score.toFixed(0)} / 100</Badge>
          <Badge variant={w.status === "active" ? "live" : "default"}>{w.status}</Badge>
          <span className="text-slate-500">{w.revert_count} reverts · {w.editors_involved} editors · {w.mutual_pairs} back-and-forth pairs</span>
          {w.page_url && <a href={w.page_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">Read on Wikipedia ↗</a>}
          <Link href={pageHref(w.wiki, w.page_title)} className="text-sky-700 hover:underline">Page activity</Link>
        </div>
        <p className="text-xs text-slate-500">{w.note}</p>
      </div>
      <Card>
        <CardHeader><CardTitle>Revert timeline</CardTitle></CardHeader>
        <CardContent>
          <ol className="relative space-y-3 border-l border-slate-200 pl-4">
            {w.timeline.map((e) => (
              <li key={e.revision_id} className="text-sm">
                <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full bg-orange-400" aria-hidden />
                <p>
                  <span className="text-slate-500">{formatDateTime(e.ts)}:</span>{" "}
                  <span className="font-medium">{e.reverter ?? "A hidden user"}</span> reverted{" "}
                  {e.reverted.length ? e.reverted.join(", ") : "an earlier edit"} ({formatNumber(e.reverted_bytes)} bytes)
                  {e.diff_url && <> · <a href={e.diff_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">diff</a></>}
                </p>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>What changed on the page</CardTitle></CardHeader>
        <CardContent><WhatChanged wiki={w.wiki} title={w.page_title} /></CardContent>
      </Card>
      <p className="text-xs text-slate-500">{w.attribution}</p>
    </div>
  );
}
