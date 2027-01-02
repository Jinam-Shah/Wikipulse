import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ExplanationCard, ExplanationInline } from "@/components/explanation";
import { RiskBadge } from "@/components/risk";
import { TrendRow } from "@/components/trend-row";
import { WhatChanged } from "@/components/what-changed";
import type { Explanation, Trend } from "@/lib/types";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

const explanation: Explanation = {
  text: "Editors are updating the article as the strikes are reported.",
  verdict: "explained",
  label: "AI-generated from Wikipedia sources",
  model: "gemini-test",
  created_at: "2027-01-02T04:34:45Z",
  sources: [
    { id: "S1", kind: "page_summary", title: "Wikipedia summary", url: "https://en.wikipedia.org/wiki/X", excerpt: "" },
    { id: "S3", kind: "diff", title: "What the edits changed", url: null, excerpt: "" },
  ],
};

const trend: Trend = {
  trend_id: 7, wiki: "enwiki", page_id: 1, page_title: "Storm Zed", page_url: "https://en.wikipedia.org/wiki/Storm_Zed",
  status: "open", started_at: "2027-01-02T10:00:00Z", peak_at: "2027-01-02T10:05:00Z", ended_at: null,
  peak_zscore: 9.46, total_edits: 1234, distinct_editors: 8, views_status: "confirmed", views_ratio: 5.2,
  story: { cluster_id: 3, title: "Storm Zed hits the coast" },
  explanation: { text: "It made landfall.", verdict: "unclear", label: "AI-generated from Wikipedia sources" },
};

describe("explanations", () => {
  it("shows the AI label, the text and linked sources", () => {
    render(<ExplanationCard explanation={explanation} />);
    expect(screen.getByText("AI-generated from Wikipedia sources")).toBeInTheDocument();
    expect(screen.getByText(/strikes are reported/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Wikipedia summary" })).toHaveAttribute("href", "https://en.wikipedia.org/wiki/X");
    expect(screen.getByText("What the edits changed").tagName).toBe("SPAN"); // no URL, no link
    expect(screen.queryByText("Unclear from the edits")).not.toBeInTheDocument();
  });

  it("says when there is no explanation yet, and flags 'unclear'", () => {
    const { rerender } = render(<ExplanationCard explanation={null} />);
    expect(screen.getByText(/No AI explanation yet/)).toBeInTheDocument();
    rerender(<ExplanationInline explanation={trend.explanation} />);
    expect(screen.getByText("Unclear from the edits")).toBeInTheDocument();
  });
});

describe("risk badge", () => {
  it("is a labelled estimate, red only at or above the threshold", () => {
    const { rerender } = render(<RiskBadge score={0.34} threshold={0.22} />);
    const badge = screen.getByText("34% revert risk");
    expect(badge).toHaveAttribute("title", expect.stringMatching(/Automated estimate/));
    expect(badge.className).toMatch(/red/);
    rerender(<RiskBadge score={0.1} threshold={0.22} />);
    expect(screen.getByText("10% revert risk").className).not.toMatch(/red/);
    rerender(<RiskBadge score={null} />);
    expect(screen.getByText("not scored")).toBeInTheDocument();
  });
});

describe("trend row", () => {
  it("links the trend, its story and page activity", () => {
    render(<ul><TrendRow trend={trend} now={new Date("2027-01-02T12:00:00Z")} /></ul>);
    expect(screen.getByRole("link", { name: "Storm Zed" })).toHaveAttribute("href", "/trends/7");
    expect(screen.getByRole("link", { name: /Story: Storm Zed hits the coast/ })).toHaveAttribute("href", "/stories/3");
    expect(screen.getByRole("link", { name: "page activity" })).toHaveAttribute("href", "/pages/enwiki/Storm_Zed");
    expect(screen.getByText(/1,234 edits/)).toHaveTextContent("started 2 h ago");
    expect(screen.getByText("Page views confirmed")).toBeInTheDocument();
  });
});

describe("What Changed", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("loads the summary on demand through the app's own route", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        page_title: "Storm Zed", edits: 3, editors: 2, summary: "3 edits by 2 editors added 40 words.",
        cached: false, key_changes: [{ kind: "added", text: "It made landfall." }],
        links: { diff: "https://en.wikipedia.org/w/index.php?diff=2" }, attribution: "Text from Wikipedia",
      }),
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<WhatChanged wiki="enwiki" title="Storm Zed" />);
    fireEvent.change(screen.getByLabelText("Summarize the last"), { target: { value: "6" } });
    fireEvent.click(screen.getByRole("button", { name: "What changed?" }));
    expect(await screen.findByText("3 edits by 2 editors added 40 words.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/what-changed?wiki=enwiki&title=Storm+Zed&hours=6");
    expect(screen.getByText(/It made landfall/)).toBeInTheDocument();
  });

  it("shows the API's message when it fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, json: async () => ({ detail: "Wikipedia's API is busy" }) }));
    render(<WhatChanged wiki="enwiki" title="Storm Zed" />);
    fireEvent.click(screen.getByRole("button", { name: "What changed?" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wikipedia's API is busy");
  });
});

describe("auto refresh", () => {
  it("refreshes on a timer and can be paused", async () => {
    vi.useFakeTimers();
    const { AutoRefresh } = await import("@/components/auto-refresh");
    render(<AutoRefresh seconds={30} />);
    act(() => { vi.advanceTimersByTime(30_000); });
    expect(refresh).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button")).toHaveAttribute("aria-pressed", "true");
    act(() => { vi.advanceTimersByTime(90_000); });
    expect(refresh).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});

describe("embed script", () => {
  it("replaces marked elements with a sandboxed iframe and clamps the limit", async () => {
    document.body.innerHTML = '<div data-wikipulse-trending data-limit="50"></div>';
    const src = (await import("node:fs")).readFileSync("public/widget.js", "utf8");
    Object.defineProperty(document, "currentScript", { value: { src: "https://wikipulse.example/widget.js" }, configurable: true });
    new Function(src)();
    const frame = document.querySelector("iframe")!;
    expect(frame.src).toBe("https://wikipulse.example/embed/trending?limit=10");
    expect(frame.getAttribute("sandbox")).toBe("allow-popups allow-popups-to-escape-sandbox");
    new Function(src)(); // running twice doesn't add a second frame
    await waitFor(() => expect(document.querySelectorAll("iframe")).toHaveLength(1));
  });
});
