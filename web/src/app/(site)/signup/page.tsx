import { redirect } from "next/navigation";

import { googleSignIn } from "@/app/actions";
import { auth, googleEnabled } from "@/auth";
import { SignUpForm } from "@/components/auth-forms";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata = { title: "Create account" };

export default async function SignUpPage() {
  if ((await auth())?.user) redirect("/watchlist");
  return (
    <div className="mx-auto max-w-sm">
      <Card>
        <CardHeader>
          <CardTitle>Create your account</CardTitle>
          <CardDescription>Follow pages and topics, and get alerts when they start moving.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {googleEnabled && (
            <>
              <form action={googleSignIn}><Button variant="outline" className="w-full" type="submit">Continue with Google</Button></form>
              <p className="text-center text-xs text-slate-400">or</p>
            </>
          )}
          <SignUpForm />
        </CardContent>
      </Card>
    </div>
  );
}
