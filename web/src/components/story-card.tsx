import Link from "next/link";

import { ExplanationInline } from "@/components/explanation";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Story } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

export function StoryCard({ story, explanations = false }: { story: Story; explanations?: boolean }) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle><Link href={`/stories/${story.cluster_id}`} className="hover:underline">{story.title}</Link></CardTitle>
          {story.title_source === "AI-generated" ? <Badge variant="ai">AI-written title</Badge> : <Badge>Automatic title</Badge>}
          {story.status === "retired" && <Badge>Past story</Badge>}
        </div>
        <p className="text-xs text-slate-500">{story.pages.length} pages · updated {timeAgo(story.updated_at)}</p>
      </CardHeader>
      <CardContent>
        <ul className="space-y-2">
          {story.pages.map((p) => (
            <li key={p.trend_id}>
              <Link href={`/trends/${p.trend_id}`} className="text-sm font-medium hover:underline">{p.page_title}</Link>
              {explanations && <ExplanationInline explanation={p.explanation} />}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
