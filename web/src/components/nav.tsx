import Link from "next/link";

import { auth, signOut } from "@/auth";
import { Button } from "@/components/ui/button";

const links = [
  { href: "/", label: "Dashboard" },
  { href: "/trends", label: "Trends" },
  { href: "/stories", label: "Stories" },
  { href: "/edit-wars", label: "Edit wars" },
  { href: "/high-risk", label: "High-risk edits" },
];

export async function Nav() {
  const session = await auth();
  return (
    <header className="border-b border-slate-200 bg-white">
      <nav aria-label="Main" className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3">
        <Link href="/" className="text-lg font-bold tracking-tight">
          Wiki<span className="text-sky-700">Pulse</span>
        </Link>
        <ul className="flex flex-wrap gap-4 text-sm">
          {links.map((l) => (
            <li key={l.href}><Link href={l.href} className="text-slate-600 hover:text-slate-900">{l.label}</Link></li>
          ))}
        </ul>
        <div className="ml-auto flex items-center gap-3 text-sm">
          {session?.user ? (
            <>
              <Link href="/watchlist" className="text-slate-600 hover:text-slate-900">Watchlist</Link>
              <Link href="/settings" className="text-slate-600 hover:text-slate-900">Settings</Link>
              <form action={async () => { "use server"; await signOut({ redirectTo: "/" }); }}>
                <Button variant="outline" size="sm" type="submit">Sign out</Button>
              </form>
            </>
          ) : (
            <>
              <Link href="/signin" className="text-slate-600 hover:text-slate-900">Sign in</Link>
              <Link href="/signup"><Button size="sm">Create account</Button></Link>
            </>
          )}
        </div>
      </nav>
    </header>
  );
}
