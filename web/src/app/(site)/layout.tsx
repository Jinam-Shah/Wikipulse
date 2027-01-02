import type { ReactNode } from "react";

import { Footer } from "@/components/footer";
import { Nav } from "@/components/nav";

export default function SiteLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:p-2">Skip to content</a>
      <Nav />
      <main id="main" className="mx-auto max-w-6xl px-4 py-6">{children}</main>
      <Footer />
    </>
  );
}
