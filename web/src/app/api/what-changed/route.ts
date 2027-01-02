import { NextResponse, type NextRequest } from "next/server";

import { api, ApiError } from "@/lib/api";
import type { WhatChanged } from "@/lib/types";

// Browser -> this route -> API (the service token stays on the server).
export async function GET(req: NextRequest) {
  const p = req.nextUrl.searchParams;
  const wiki = p.get("wiki") ?? "";
  const title = p.get("title") ?? "";
  const hours = Math.min(Math.max(Number(p.get("hours") ?? 24) || 24, 1), 168);
  if (!/^[a-z][a-z0-9_]*wiki$/.test(wiki) || !title) {
    return NextResponse.json({ detail: "wiki and title are required" }, { status: 400 });
  }
  try {
    const path = `/v1/pages/${wiki}/${encodeURIComponent(title.replaceAll(" ", "_"))}/what-changed?hours=${hours}`;
    return NextResponse.json(await api.get<WhatChanged>(path, 300));
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = e instanceof ApiError ? e.message : "The WikiPulse API is unreachable";
    return NextResponse.json({ detail }, { status });
  }
}
