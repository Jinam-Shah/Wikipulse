export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="py-6 text-center text-sm text-slate-500">{children}</p>;
}

/** "as of" note: times are relative to the newest edit we have, which may lag the clock. */
export function AsOf({ iso }: { iso: string | null | undefined }) {
  if (!iso) return null;
  return (
    <p className="text-xs text-slate-500">
      Newest edit received:{" "}
      <time dateTime={iso}>
        {new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" })} UTC
      </time>
    </p>
  );
}
