import { api } from "@/lib/api";
import type { WidgetItem } from "@/lib/types";

// The embeddable "Trending now" widget: a tiny page other sites show in an iframe.
// It is the only page allowed to be framed (see next.config.ts).

export const metadata = { title: "Trending on Wikipedia", robots: { index: false } };

export default async function TrendingWidget({ searchParams }: { searchParams: Promise<{ limit?: string; wiki?: string }> }) {
  const sp = await searchParams;
  const limit = Math.min(Math.max(Number(sp.limit) || 5, 1), 10);
  const wiki = /^[a-z][a-z0-9_]*wiki$/.test(sp.wiki ?? "") ? sp.wiki : "enwiki";
  let items: WidgetItem[] = [];
  try {
    items = (await api.get<{ items: WidgetItem[] }>(`/v1/widget/trending?wiki=${wiki}&limit=${limit}`, 60)).items;
  } catch {
    items = [];
  }
  const site = process.env.AUTH_URL ?? "";
  return (
    <div className="bg-white p-3 font-sans text-sm text-slate-900">
      <p className="mb-2 font-semibold">
        Trending on Wikipedia <span className="font-normal text-slate-500">· WikiPulse</span>
      </p>
      {items.length ? (
        <ol className="space-y-2">
          {items.map((i, n) => (
            <li key={i.page_title} className="flex gap-2">
              <span className="text-slate-400">{n + 1}.</span>
              <div>
                <a href={i.page_url ?? "#"} target="_blank" rel="noreferrer" className="font-medium text-sky-800 hover:underline">
                  {i.page_title}
                </a>
                {i.explanation && <p className="line-clamp-2 text-xs text-slate-600">{i.explanation}</p>}
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-slate-500">Nothing is trending right now.</p>
      )}
      <p className="mt-3 text-[10px] leading-tight text-slate-400">
        Data from Wikipedia (CC BY-SA 4.0). Explanations are AI-generated.{" "}
        <a href={site || "/"} target="_blank" rel="noreferrer" className="underline">More on WikiPulse</a>
      </p>
    </div>
  );
}
