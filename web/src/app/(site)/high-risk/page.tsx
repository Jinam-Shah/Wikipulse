import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { RISK_NOTE, RiskBadge } from "@/components/risk";
import { Empty } from "@/components/states";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { RiskyEditList } from "@/lib/types";
import { formatBytes, formatDateTime, pageHref } from "@/lib/utils";

export const metadata = { title: "High-risk edits" };

export default async function HighRiskPage() {
  const data = await api.get<RiskyEditList>("/v1/edits/high-risk?hours=24&limit=100", 10);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">High-risk edits</h1>
          <p className="max-w-3xl text-sm text-slate-500">
            {RISK_NOTE} Shown: edits from the last 24 hours at or above the model&apos;s threshold
            {data.threshold !== null && ` (${Math.round(data.threshold * 100)}%)`}. Usernames are deliberately not shown.
          </p>
        </div>
        <AutoRefresh seconds={30} />
      </div>
      <Card>
        <CardContent>
          {data.edits.length ? (
            <table className="w-full text-sm">
              <caption className="sr-only">High-risk edits</caption>
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="py-2">Page</th><th>Estimate</th><th>Change</th><th>Time</th><th></th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.edits.map((e) => (
                  <tr key={e.revision_id}>
                    <td className="py-2"><Link href={pageHref(e.wiki, e.page_title)} className="font-medium hover:underline">{e.page_title}</Link></td>
                    <td><RiskBadge score={e.risk_score} threshold={data.threshold} /></td>
                    <td className="tabular-nums">{formatBytes(e.bytes_delta)}</td>
                    <td className="text-slate-500">{formatDateTime(e.ts)}</td>
                    <td>{e.diff_url && <a href={e.diff_url} target="_blank" rel="noreferrer" className="text-sky-700 hover:underline">diff ↗</a>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty>No high-risk edits in the last 24 hours, or no model has been trained yet.</Empty>}
        </CardContent>
      </Card>
    </div>
  );
}
