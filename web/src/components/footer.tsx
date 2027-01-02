import Link from "next/link";

export function Footer() {
  return (
    <footer className="mt-12 border-t border-slate-200 bg-white">
      <div className="mx-auto max-w-6xl space-y-2 px-4 py-6 text-xs text-slate-500">
        <p>
          Data from <a className="underline" href="https://www.wikipedia.org/">Wikipedia</a> and the{" "}
          <a className="underline" href="https://wikimediafoundation.org/">Wikimedia Foundation</a>.
          Wikipedia text is available under{" "}
          <a className="underline" href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>;
          every page we mention links back to the article.
        </p>
        <p>
          Risk scores are automated estimates, not accusations. Edit war views describe edit patterns
          on pages, not people. AI explanations are generated from the linked sources and can be wrong.
        </p>
        <p>
          WikiPulse is an independent project, not affiliated with the Wikimedia Foundation.{" "}
          <Link className="underline" href="/developers">API and widget</Link> ·{" "}
          <a className="underline" href="https://github.com/jinam-shah/wikipulse">Source code</a>
        </p>
      </div>
    </footer>
  );
}
