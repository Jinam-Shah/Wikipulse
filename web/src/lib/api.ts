import "server-only";

import { apiDetail } from "@/lib/errors";

// Server-side client for the WikiPulse API. Every call carries the service token, so the
// web app has one identity (and rate limit) at the API, and /v1/me calls can act for the
// signed-in user. The token never reaches the browser.

const BASE = process.env.WIKIPULSE_API_URL ?? "http://localhost:8000";
const TOKEN = process.env.WIKIPULSE_API_SERVICE_TOKEN ?? "";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Opts = { userId?: string | number; revalidate?: number; method?: string; body?: unknown };

async function call<T>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (TOKEN) headers.Authorization = `Bearer ${TOKEN}`;
  if (opts.userId !== undefined) headers["X-User-Id"] = String(opts.userId);
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${BASE}${path}`, {
    method: opts.method ?? "GET",
    headers,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    // Public data: short cache (the stream moves every few seconds). User data: never.
    ...(opts.userId === undefined && (opts.method ?? "GET") === "GET"
      ? { next: { revalidate: opts.revalidate ?? 15 } }
      : { cache: "no-store" as const }),
  });
  if (res.status === 204) return undefined as T;
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = apiDetail(body.detail);
    } catch {}
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string, revalidate?: number) => call<T>(path, { revalidate }),
  /** GET that returns null on 404 (for detail pages). */
  find: async <T>(path: string): Promise<T | null> => {
    try {
      return await call<T>(path);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },
  me: <T>(userId: string | number, path = "", method = "GET", body?: unknown) =>
    call<T>(`/v1/me${path}`, { userId, method, body }),
};
