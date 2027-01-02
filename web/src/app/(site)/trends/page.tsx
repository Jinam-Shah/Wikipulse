import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { AsOf, Empty } from "@/components/states";
import { TrendRow } from "@/components/trend-row";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { TrendList } from "@/lib/types";
import { cn } from "@/lib/utils";

export const metadata = { title: "Trends" };

const RANGES = [6, 24, 72, 168];

export default async function TrendsPage({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const sp = await searchParams;
  const hours = RANGES.includes(Number(sp.hours)) ? Number(sp.hours) : 24;
  const sort = sp.sort === "strength" ? "strength" : "recent";
  const confirmed = sp.confirmed === "1";
  const data = await api.get<TrendList>(
    `/v1/trends?hours=${hours}&sort=${sort}&confirmed_only=${confirmed}&limit=100`,
  );
  const link = (p: Record<string, string>) => `/trends?${new URLSearchParams({ hours: String(hours), sort, confirmed: confirmed ? "1" : "0", ...p })}`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Trends</h1>
          <AsOf iso={data.as_of} />
        </div>
        <AutoRefresh seconds={60} />
      </div>
      <div className="flex flex-wrap gap-2 text-sm" role="group" aria-label="Filters">
        {RANGES.map((h) => (
          <Link key={h} href={link({ hours: String(h) })}
            className={cn("rounded-full border px-3 py-1", h === hours ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300")}>
            {h < 48 ? `${h} h` : `${h / 24} days`}
          </Link>
        ))}
        <Link href={link({ sort: sort === "recent" ? "strength" : "recent" })} className="rounded-full border border-slate-300 px-3 py-1">
          Sort: {sort === "recent" ? "newest" : "strongest"}
        </Link>
        <Link href={link({ confirmed: confirmed ? "0" : "1" })}
          className={cn("rounded-full border px-3 py-1", confirmed ? "border-sky-700 bg-sky-700 text-white" : "border-slate-300")}>
          Page views confirmed only
        </Link>
      </div>
      <Card>
        <CardContent>
          {data.trends.length ? (
            <ul className="divide-y divide-slate-100">{data.trends.map((t) => <TrendRow key={t.trend_id} trend={t} />)}</ul>
          ) : <Empty>No trends match these filters.</Empty>}
        </CardContent>
      </Card>
    </div>
  );
}
