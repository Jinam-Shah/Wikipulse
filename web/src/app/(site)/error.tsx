"use client";

import { Button } from "@/components/ui/button";

export default function SiteError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="mx-auto max-w-md space-y-3 py-12 text-center">
      <h1 className="text-xl font-semibold">WikiPulse can&apos;t reach its data right now</h1>
      <p className="text-sm text-slate-500">The API may be starting up or restarting. This usually fixes itself within a minute.</p>
      <Button onClick={reset}>Try again</Button>
    </div>
  );
}
