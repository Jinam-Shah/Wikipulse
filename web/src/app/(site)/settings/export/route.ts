import { NextResponse } from "next/server";

import { currentUserId } from "@/auth";
import { api } from "@/lib/api";

export async function GET() {
  const uid = await currentUserId();
  if (!uid) return NextResponse.redirect(new URL("/signin", process.env.AUTH_URL ?? "http://localhost:3000"));
  const data = await api.me(uid, "/export");
  return new NextResponse(JSON.stringify(data, null, 2), {
    headers: {
      "Content-Type": "application/json",
      "Content-Disposition": 'attachment; filename="wikipulse-my-data.json"',
      "Cache-Control": "no-store",
    },
  });
}
