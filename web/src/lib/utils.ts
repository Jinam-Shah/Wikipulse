import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const nf = new Intl.NumberFormat("en-US");

export function formatNumber(n: number | null | undefined, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return digits ? n.toFixed(digits) : nf.format(Math.round(n));
}

export function formatPercent(share: number | null | undefined, digits = 0): string {
  if (share === null || share === undefined) return "–";
  return `${(share * 100).toFixed(digits)}%`;
}

/** "5 min ago", "3 h ago", "2 days ago" relative to `now` (defaults to the real clock). */
export function timeAgo(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "–";
  const secs = Math.round((now.getTime() - new Date(iso).getTime()) / 1000);
  if (secs < 0) return "just now";
  if (secs < 60) return `${secs} s ago`;
  const mins = Math.round(secs / 60);
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }) + " UTC";
}

export function formatBytes(delta: number | null | undefined): string {
  if (delta === null || delta === undefined) return "–";
  return `${delta > 0 ? "+" : ""}${nf.format(delta)}`;
}

/** Path of our page view for a Wikipedia page. */
export function pageHref(wiki: string, title: string): string {
  return `/pages/${wiki}/${encodeURIComponent(title.replaceAll(" ", "_"))}`;
}
