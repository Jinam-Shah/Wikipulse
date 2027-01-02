import { redirect } from "next/navigation";

import { removeWatchAction } from "@/app/actions";
import { currentUserId } from "@/auth";
import { AddWatchForm } from "@/components/account-forms";
import { Empty } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { WatchItem } from "@/lib/types";

export const metadata = { title: "Watchlist" };

export default async function WatchlistPage() {
  const uid = await currentUserId();
  if (!uid) redirect("/signin?next=/watchlist");
  const items = await api.me<WatchItem[]>(uid, "/watchlist");
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold tracking-tight">Your watchlist</h1>
      <Card>
        <CardHeader>
          <CardTitle>Follow something</CardTitle>
          <CardDescription>
            You&apos;ll be alerted when a watched page or keyword trends, gets into an edit war or receives a high-risk edit.
          </CardDescription>
        </CardHeader>
        <CardContent><AddWatchForm /></CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Following ({items.length})</CardTitle></CardHeader>
        <CardContent>
          {items.length ? (
            <ul className="divide-y divide-slate-100">
              {items.map((i) => (
                <li key={i.item_id} className="flex items-center gap-3 py-2 text-sm">
                  <Badge variant={i.type === "page" ? "info" : i.type === "keyword" ? "ai" : "default"}>{i.type}</Badge>
                  <span className="flex-1">{i.value}</span>
                  <form action={removeWatchAction}>
                    <input type="hidden" name="item_id" value={i.item_id} />
                    <Button variant="ghost" size="sm" type="submit" aria-label={`Stop following ${i.value}`}>Remove</Button>
                  </form>
                </li>
              ))}
            </ul>
          ) : <Empty>Nothing yet. Add a page, keyword or category above.</Empty>}
        </CardContent>
      </Card>
    </div>
  );
}
