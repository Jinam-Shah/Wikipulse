import { redirect } from "next/navigation";

import { googleSignIn } from "@/app/actions";
import { auth, googleEnabled } from "@/auth";
import { SignInForm } from "@/components/auth-forms";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata = { title: "Sign in" };

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const next = (await searchParams).next ?? "/watchlist";
  if ((await auth())?.user) redirect(next);
  return (
    <div className="mx-auto max-w-sm">
      <Card>
        <CardHeader><CardTitle>Sign in to WikiPulse</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          {googleEnabled && (
            <>
              <form action={googleSignIn}><Button variant="outline" className="w-full" type="submit">Continue with Google</Button></form>
              <p className="text-center text-xs text-slate-400">or</p>
            </>
          )}
          <SignInForm next={next} />
        </CardContent>
      </Card>
    </div>
  );
}
