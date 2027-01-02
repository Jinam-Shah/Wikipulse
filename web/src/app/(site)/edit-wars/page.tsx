import Link from "next/link";

import { Empty } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { EditWar } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

export const metadata = { title: "Edit wars" };

export default async function EditWarsPage({ searchParams }: { searchParams: Promise<{ all?: string }> }) {
  const all = (await searchParams).all === "1";
  const { wars } = await api.get<{ wars: EditWar[] }>(`/v1/edit-wars?status=${all ? "all" : "active"}&limit=100`);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Edit wars</h1>
          <p className="text-sm text-slate-500">
            Pages where editors revert each other back and forth. Score 0-100 rises with the number of reverts,
            people involved and mutual reverting. This describes edit patterns on pages, not people.
          </p>
        </div>
        <Link href={all ? "/edit-wars" : "/edit-wars?all=1"} className="text-sm text-sky-700 hover:underline">
          {all ? "Active only" : "Include ended wars"}
        </Link>
      </div>
      <Card>
        <CardContent>
          {wars.length ? (
            <table className="w-full text-sm">
              <caption className="sr-only">Edit wars</caption>
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="py-2">Page</th><th>Score</th><th>Reverts</th><th>Editors</th><th>Last revert</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {wars.map((w) => (
                  <tr key={w.war_id}>
                    <td className="py-2"><Link href={`/edit-wars/${w.war_id}`} className="font-medium hover:underline">{w.page_title}</Link>
                      {w.status === "ended" && <Badge className="ml-2">ended</Badge>}</td>
                    <td><Badge variant={w.score >= 80 ? "danger" : "warn"}>{w.score.toFixed(0)}</Badge></td>
                    <td className="tabular-nums">{w.revert_count}</td>
                    <td className="tabular-nums">{w.editors_involved}</td>
                    <td className="text-slate-500">{timeAgo(w.last_revert_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Empty>No edit wars.</Empty>}
        </CardContent>
      </Card>
    </div>
  );
}
