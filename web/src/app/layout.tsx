import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./globals.css";

// Every page shows live data from the API, so render at request time (never at build).
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: { default: "WikiPulse: what Wikipedia is talking about right now", template: "%s · WikiPulse" },
  description:
    "Real-time Wikipedia intelligence: breaking news from edit spikes, AI explanations with sources, story clusters, edit wars and What Changed summaries.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans">{children}</body>
    </html>
  );
}
