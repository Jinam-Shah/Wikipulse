import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md space-y-3 py-12 text-center">
      <h1 className="text-xl font-semibold">Not found</h1>
      <p className="text-sm text-slate-500">
        We have no record of that. Pages appear here once someone edits them while WikiPulse is listening.
      </p>
      <Link href="/" className="text-sky-700 hover:underline">Back to the dashboard</Link>
    </div>
  );
}
