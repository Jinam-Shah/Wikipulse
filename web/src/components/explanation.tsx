import { Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { Explanation, ExplanationShort } from "@/lib/types";

function Verdict({ verdict }: { verdict: ExplanationShort["verdict"] }) {
  return verdict === "unclear" ? <Badge variant="warn">Unclear from the edits</Badge> : null;
}

/** One-paragraph explanation for lists. */
export function ExplanationInline({ explanation }: { explanation: ExplanationShort | null }) {
  if (!explanation) return null;
  return (
    <p className="text-sm text-slate-600">
      <Sparkles aria-hidden className="mr-1 inline h-3.5 w-3.5 text-violet-600" />
      <span className="sr-only">AI-generated explanation: </span>
      {explanation.text} <Verdict verdict={explanation.verdict} />
    </p>
  );
}

/** Full explanation with the numbered sources it was written from. */
export function ExplanationCard({ explanation }: { explanation: Explanation | null }) {
  if (!explanation) {
    return (
      <p className="text-sm text-slate-500">
        No AI explanation yet. Explanations are written when page views confirm a trend.
      </p>
    );
  }
  return (
    <section aria-labelledby="why" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="why" className="text-base font-semibold">Why is it trending?</h2>
        <Badge variant="ai"><Sparkles aria-hidden className="mr-1 h-3 w-3" />{explanation.label}</Badge>
        <Verdict verdict={explanation.verdict} />
      </div>
      <p className="leading-relaxed text-slate-800">{explanation.text}</p>
      <div>
        <h3 className="text-sm font-medium text-slate-700">Sources used</h3>
        <ol className="mt-1 space-y-1 text-sm">
          {explanation.sources.map((s) => (
            <li key={s.id} className="flex gap-2">
              <span className="font-mono text-xs text-slate-500">[{s.id}]</span>
              {s.url ? (
                <a href={s.url} className="text-sky-700 hover:underline" target="_blank" rel="noreferrer">
                  {s.title}
                </a>
              ) : (
                <span>{s.title}</span>
              )}
            </li>
          ))}
        </ol>
        <p className="mt-2 text-xs text-slate-500">
          Written by {explanation.model} using only the sources above. It can still be wrong;
          check the linked edits.
        </p>
      </div>
    </section>
  );
}
