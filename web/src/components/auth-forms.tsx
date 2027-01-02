"use client";

import Link from "next/link";
import { useActionState } from "react";

import { signInAction, signUpAction } from "@/app/actions";
import { Button } from "@/components/ui/button";
import { FieldError, Input, Label } from "@/components/ui/input";

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signInAction, {});
  return (
    <form action={action} className="space-y-3">
      <input type="hidden" name="next" value={next} />
      <div className="space-y-1">
        <Label htmlFor="email">Email</Label>
        <Input key={state.values?.email} id="email" name="email" type="email" autoComplete="email"
          defaultValue={state.values?.email} required />
      </div>
      <div className="space-y-1">
        <Label htmlFor="password">Password</Label>
        <Input id="password" name="password" type="password" autoComplete="current-password" required />
      </div>
      <FieldError message={state.message} />
      <Button type="submit" className="w-full" disabled={pending}>{pending ? "Signing in…" : "Sign in"}</Button>
      <p className="text-center text-sm text-slate-500">
        New here? <Link href="/signup" className="text-sky-700 hover:underline">Create an account</Link>
      </p>
    </form>
  );
}

export function SignUpForm() {
  const [state, action, pending] = useActionState(signUpAction, {});
  const e = state.errors ?? {};
  return (
    <form action={action} className="space-y-3" noValidate>
      {[
        { id: "name", label: "Name", type: "text", auto: "name" },
        { id: "email", label: "Email", type: "email", auto: "email" },
        { id: "password", label: "Password (at least 10 characters)", type: "password", auto: "new-password" },
        { id: "confirm", label: "Repeat the password", type: "password", auto: "new-password" },
      ].map((f) => (
        <div key={f.id} className="space-y-1">
          <Label htmlFor={f.id}>{f.label}</Label>
          <Input key={`${f.id}-${state.values?.[f.id] ?? ""}-${Object.keys(e).join()}`} id={f.id} name={f.id}
            type={f.type} autoComplete={f.auto} aria-invalid={Boolean(e[f.id])}
            defaultValue={f.type === "password" ? undefined : state.values?.[f.id]}
            aria-describedby={e[f.id] ? `${f.id}-error` : undefined} required />
          <span id={`${f.id}-error`}><FieldError message={e[f.id]} /></span>
        </div>
      ))}
      <Button type="submit" className="w-full" disabled={pending}>{pending ? "Creating…" : "Create account"}</Button>
      <p className="text-center text-sm text-slate-500">
        Already have an account? <Link href="/signin" className="text-sky-700 hover:underline">Sign in</Link>
      </p>
    </form>
  );
}
