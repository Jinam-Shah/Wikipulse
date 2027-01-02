import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata = { title: "API and widget" };

export default function DevelopersPage() {
  const site = process.env.AUTH_URL ?? "http://localhost:3000";
  const apiUrl = process.env.WIKIPULSE_PUBLIC_API_URL ?? "http://localhost:8000";
  const snippet = `<div data-wikipulse-trending data-limit="5"></div>\n<script src="${site}/widget.js" async></script>`;
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">API and widget</h1>
      <Card>
        <CardHeader><CardTitle>&quot;Trending now&quot; widget</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p>Paste this where the widget should appear. It shows the top trending pages with their AI explanations, in a small sandboxed iframe.</p>
          <pre className="overflow-x-auto rounded-md bg-slate-900 p-3 text-xs text-slate-100"><code>{snippet}</code></pre>
          <p>Preview:</p>
          <iframe src="/embed/trending?limit=3" title="Widget preview" className="h-64 w-full max-w-sm rounded-md border" />
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Public API</CardTitle></CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p>
            Read-only JSON for trends, stories, edit wars, high-risk edits and page activity. Interactive docs:{" "}
            <a className="text-sky-700 hover:underline" href={`${apiUrl}/docs`}>{apiUrl}/docs</a>.
          </p>
          <p>No key needed for up to 60 requests per minute. Create a key in Settings for more, and send it as the <code>X-API-Key</code> header.</p>
          <pre className="overflow-x-auto rounded-md bg-slate-900 p-3 text-xs text-slate-100"><code>{`curl -H "X-API-Key: wp_..." "${apiUrl}/v1/trends?sort=strength&limit=5"`}</code></pre>
          <p>Please show &quot;Data from Wikipedia, CC BY-SA 4.0&quot; and link to the article wherever you display the data.</p>
        </CardContent>
      </Card>
    </div>
  );
}
