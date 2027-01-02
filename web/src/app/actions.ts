"use server";

import bcrypt from "bcryptjs";
import { AuthError } from "next-auth";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { currentUserId, signIn, signOut } from "@/auth";
import { api, ApiError } from "@/lib/api";
import { pool } from "@/lib/db";
import { fieldErrors, signupSchema, type SignupState } from "@/lib/signup";
import type { Preferences } from "@/lib/types";

export type FormState = {
  ok?: boolean; message?: string; errors?: Record<string, string>; key?: string;
  values?: Record<string, string>; // typed values to refill after an error (never passwords)
};

async function requireUser(): Promise<string> {
  const id = await currentUserId();
  if (!id) redirect("/signin");
  return id;
}

function apiMessage(e: unknown): string {
  return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
}

// --- accounts -------------------------------------------------------------------------

export async function signUpAction(_: SignupState, form: FormData): Promise<SignupState> {
  const parsed = signupSchema.safeParse(Object.fromEntries(form));
  const values = { name: String(form.get("name") ?? ""), email: String(form.get("email") ?? "") };
  if (!parsed.success) return { errors: fieldErrors(parsed.error), values };
  const { name, email, password } = parsed.data;
  const hash = await bcrypt.hash(password, 12);
  try {
    await pool.query("INSERT INTO users (name, email, password_hash) VALUES ($1, $2, $3)", [
      name, email.toLowerCase(), hash,
    ]);
  } catch (e) {
    if ((e as { code?: string }).code === "23505") {
      return { errors: { email: "An account with this email already exists. Sign in instead." }, values };
    }
    throw e;
  }
  await signIn("credentials", { email, password, redirectTo: "/watchlist" });
  return {};
}

export async function signInAction(_: FormState, form: FormData): Promise<FormState> {
  const next = String(form.get("next") ?? "/");
  try {
    await signIn("credentials", {
      email: form.get("email"),
      password: form.get("password"),
      redirectTo: next.startsWith("/") && !next.startsWith("//") ? next : "/",
    });
  } catch (e) {
    if (e instanceof AuthError) {
      return {
        message: "Wrong email or password (or too many attempts: wait 15 minutes).",
        values: { email: String(form.get("email") ?? "") },
      };
    }
    throw e; // the redirect after a successful sign-in
  }
  return {};
}

export async function googleSignIn() {
  await signIn("google", { redirectTo: "/watchlist" });
}

export async function deleteAccountAction(_: FormState, form: FormData): Promise<FormState> {
  const id = await requireUser();
  if (form.get("confirm") !== "delete my account") {
    return { message: 'Type "delete my account" to confirm.' };
  }
  try {
    await api.me(id, "", "DELETE");
  } catch (e) {
    return { message: apiMessage(e) };
  }
  await signOut({ redirectTo: "/?deleted=1" });
  return {};
}

// --- watchlist ------------------------------------------------------------------------

export async function addWatchAction(_: FormState, form: FormData): Promise<FormState> {
  const id = await requireUser();
  const body = { type: form.get("type"), value: String(form.get("value") ?? "").trim(), wiki: "enwiki" };
  const values = { type: String(body.type ?? "page"), value: body.value };
  if (!body.value) return { errors: { value: "Enter a page title, keyword or category" }, values };
  try {
    await api.me(id, "/watchlist", "POST", body);
  } catch (e) {
    return { errors: { value: apiMessage(e) }, values };
  }
  revalidatePath("/watchlist");
  return { ok: true, message: `Added “${body.value}”.` };
}

export async function removeWatchAction(form: FormData) {
  const id = await requireUser();
  await api.me(id, `/watchlist/${Number(form.get("item_id"))}`, "DELETE");
  revalidatePath("/watchlist");
}

// --- settings -------------------------------------------------------------------------

export async function savePreferencesAction(_: FormState, form: FormData): Promise<FormState> {
  const id = await requireUser();
  const quiet = form.get("quiet_enabled") === "on";
  const time = (name: string, fallback: string) => {
    const v = String(form.get(name) ?? "");
    return /^\d{2}:\d{2}/.test(v) ? v : fallback;
  };
  const prefs: Preferences = {
    email_alerts: form.get("email_alerts") === "on",
    push_alerts: form.get("push_alerts") === "on",
    sensitivity: form.get("sensitivity") === "notable" ? "notable" : "big",
    max_alerts_per_hour: Number(form.get("max_alerts_per_hour")),
    quiet_hours_start: quiet ? time("quiet_hours_start", "22:00") : null,
    quiet_hours_end: quiet ? time("quiet_hours_end", "07:00") : null,
    digest_enabled: form.get("digest_enabled") === "on",
    digest_time: time("digest_time", "08:00"),
    time_zone: String(form.get("time_zone") || "UTC"),
  };
  try {
    await api.me(id, "/preferences", "PUT", prefs);
  } catch (e) {
    return { message: apiMessage(e) };
  }
  revalidatePath("/settings");
  return { ok: true, message: "Saved." };
}

export async function createKeyAction(_: FormState, form: FormData): Promise<FormState> {
  const id = await requireUser();
  const name = String(form.get("name") ?? "").trim();
  if (!name) return { errors: { name: "Give the key a name, e.g. the site that will use it" } };
  try {
    const created = await api.me<{ key: string }>(id, "/api-keys", "POST", { name });
    revalidatePath("/settings");
    return { ok: true, key: created.key };
  } catch (e) {
    return { errors: { name: apiMessage(e) } };
  }
}

export async function revokeKeyAction(form: FormData) {
  const id = await requireUser();
  await api.me(id, `/api-keys/${Number(form.get("key_id"))}`, "DELETE");
  revalidatePath("/settings");
}
