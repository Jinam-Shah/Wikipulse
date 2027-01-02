import { redirect } from "next/navigation";

import { revokeKeyAction } from "@/app/actions";
import { currentUserId } from "@/auth";
import { CreateKeyForm, DeleteAccountForm, PreferencesForm } from "@/components/account-forms";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { timeZones } from "@/lib/timezones";
import type { ApiKeyInfo, Me, Preferences } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

export const metadata = { title: "Settings" };

export default async function SettingsPage() {
  const uid = await currentUserId();
  if (!uid) redirect("/signin?next=/settings");
  const [me, prefs, keys] = await Promise.all([
    api.me<Me>(uid),
    api.me<Preferences>(uid, "/preferences"),
    api.me<ApiKeyInfo[]>(uid, "/api-keys"),
  ]);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500">Signed in as {me.name ?? me.email} ({me.email})</p>
      </div>
      <Card>
        <CardHeader><CardTitle>Alerts and Daily Pulse</CardTitle></CardHeader>
        <CardContent><PreferencesForm prefs={prefs} zones={timeZones(prefs.time_zone)} /></CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>API keys</CardTitle>
          <CardDescription>For the public API and widget: a key raises your limit to 600 requests per minute (up to 5 keys).</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <CreateKeyForm />
          {keys.length > 0 && (
            <ul className="divide-y divide-slate-100 text-sm">
              {keys.map((k) => (
                <li key={k.key_id} className="flex flex-wrap items-center gap-3 py-2">
                  <span className="font-medium">{k.name}</span>
                  <code className="font-mono text-xs text-slate-500">{k.prefix}…</code>
                  <span className="text-xs text-slate-500">
                    created {formatDateTime(k.created_at)} · {k.last_used_at ? `last used ${formatDateTime(k.last_used_at)}` : "never used"}
                  </span>
                  <form action={revokeKeyAction} className="ml-auto">
                    <input type="hidden" name="key_id" value={k.key_id} />
                    <Button variant="outline" size="sm" type="submit">Revoke</Button>
                  </form>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Your data</CardTitle>
          <CardDescription>Download everything we store about you, or delete your account.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <a href="/settings/export" className="text-sm text-sky-700 hover:underline">Download my data (JSON)</a>
          <DeleteAccountForm />
        </CardContent>
      </Card>
    </div>
  );
}
