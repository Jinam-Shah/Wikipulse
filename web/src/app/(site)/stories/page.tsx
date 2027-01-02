import Link from "next/link";

import { Empty } from "@/components/states";
import { StoryCard } from "@/components/story-card";
import { api } from "@/lib/api";
import type { Story } from "@/lib/types";

export const metadata = { title: "Stories" };

export default async function StoriesPage({ searchParams }: { searchParams: Promise<{ past?: string }> }) {
  const past = (await searchParams).past === "1";
  const { stories } = await api.get<{ stories: Story[] }>(`/v1/stories?status=${past ? "all" : "active"}&limit=50`);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Stories</h1>
          <p className="text-sm text-slate-500">
            Trending pages grouped by meaning (local sentence embeddings), titled by AI. Pages join a story
            only when they are clearly about the same thing.
          </p>
        </div>
        <Link href={past ? "/stories" : "/stories?past=1"} className="text-sm text-sky-700 hover:underline">
          {past ? "Current stories only" : "Include past stories"}
        </Link>
      </div>
      {stories.length ? (
        <div className="grid gap-4 md:grid-cols-2">{stories.map((s) => <StoryCard key={s.cluster_id} story={s} />)}</div>
      ) : <Empty>No stories right now. A story needs at least two trending pages about the same thing.</Empty>}
    </div>
  );
}
