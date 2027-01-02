"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

/** Re-renders the page's server data every `seconds` while the tab is visible. */
export function AutoRefresh({ seconds = 30 }: { seconds?: number }) {
  const router = useRouter();
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (paused) return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, seconds * 1000);
    return () => clearInterval(id);
  }, [paused, router, seconds]);

  return (
    <button
      type="button"
      onClick={() => setPaused((p) => !p)}
      className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-800"
      aria-pressed={paused}
    >
      <span className={`h-2 w-2 rounded-full ${paused ? "bg-slate-400" : "animate-pulse bg-emerald-500"}`} />
      {paused ? "Paused: click to resume live updates" : `Live: updates every ${seconds} s`}
    </button>
  );
}
