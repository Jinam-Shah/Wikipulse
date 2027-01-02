import { notFound } from "next/navigation";

import { StoryCard } from "@/components/story-card";
import { api } from "@/lib/api";
import type { Story } from "@/lib/types";

export default async function StoryPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  const story = await api.find<Story & { attribution: string }>(`/v1/stories/${id}`);
  if (!story) notFound();
  return (
    <div className="space-y-4">
      <StoryCard story={story} explanations />
      <p className="text-xs text-slate-500">
        Cohesion {story.cohesion.toFixed(2)} (mean similarity between the pages). {story.attribution}
      </p>
    </div>
  );
}
