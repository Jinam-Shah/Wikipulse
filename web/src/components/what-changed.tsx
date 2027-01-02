"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { WhatChanged as WhatChangedData } from "@/lib/types";

/** Loads a What Changed summary on demand (it fetches the real diff, so it can be slow). */
export function WhatChanged({ wiki, title }: { wiki: string; title: string }) {
  const [hours, setHours] = useState(24);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const [data, setData] = useState<WhatChangedData | null>(null);
  const [error, setError] = useState("");

  async function load() {
    setState("loading");
    setError("");
    try {
      const qs = new URLSearchParams({ wiki, title, hours: String(hours) });
      const res = await fetch(`/api/what-changed?${qs}`);
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail ?? "Could not load the summary");
      setData(body);
      setState("idle");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the summary");
      setState("error");
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm text-slate-600" htmlFor="wc-hours">Summarize the last</label>
        <select
          id="wc-hours"
          value={hours}
          onChange={(e) => setHours(Number(e.target.value))}
          className="h-8 rounded-md border border-slate-300 px-2 text-sm"
        >
          {[1, 6, 24, 72].map((h) => <option key={h} value={h}>{h === 1 ? "hour" : `${h} hours`}</option>)}
        </select>
        <Button size="sm" onClick={load} disabled={state === "loading"}>
          {state === "loading" ? "Reading the diff…" : "What changed?"}
        </Button>
      </div>
      {state === "error" && <p role="alert" className="text-sm text-red-600">{error}</p>}
      {data && (
        <div className="space-y-2 rounded-md bg-slate-50 p-3 text-sm">
          <p className="font-medium text-slate-800">{data.summary}</p>
          {data.key_changes.length > 0 && (
            <ul className="list-disc space-y-1 pl-5 text-slate-700">
              {data.key_changes.slice(0, 5).map((k, i) => (
                <li key={i}>
                  {k.kind === "reworded"
                    ? <>Reworded: “{k.before}” → “{k.after}”</>
                    : <>{k.kind === "added" ? "Added" : "Removed"}: “{k.text}”</>}
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-slate-500">
            {data.links.diff && <a className="text-sky-700 hover:underline" href={data.links.diff} target="_blank" rel="noreferrer">Full diff</a>}
            {" · "}{data.attribution}
          </p>
        </div>
      )}
    </div>
  );
}
