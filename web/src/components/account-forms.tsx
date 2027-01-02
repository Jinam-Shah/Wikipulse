"use client";

import { useActionState, useState } from "react";

import {
  addWatchAction, createKeyAction, deleteAccountAction, savePreferencesAction, type FormState,
} from "@/app/actions";
import { Button } from "@/components/ui/button";
import { FieldError, Input, Label, Select } from "@/components/ui/input";
import type { Preferences } from "@/lib/types";

const initial: FormState = {};

export function AddWatchForm() {
  const [state, action, pending] = useActionState(addWatchAction, initial);
  const [type, setType] = useState(state.values?.type ?? "page");
  const hint = { page: "Exact page title, e.g. Taylor Swift", keyword: "Matched against page titles, e.g. election", category: "Wikipedia category, e.g. 2027 in Iran" }[type];
  return (
    <form action={action} className="flex flex-wrap items-end gap-2">
      <div className="space-y-1">
        <Label htmlFor="type">Follow a</Label>
        <Select id="type" name="type" value={type} onChange={(e) => setType(e.target.value)} className="w-36">
          <option value="page">Page</option>
          <option value="keyword">Keyword</option>
          <option value="category">Category</option>
        </Select>
      </div>
      <div className="min-w-64 flex-1 space-y-1">
        <Label htmlFor="value">{hint}</Label>
        <Input key={state.values?.value ?? "empty"} id="value" name="value" maxLength={255} required
          aria-describedby="watch-msg" defaultValue={state.ok ? "" : state.values?.value} />
      </div>
      <Button type="submit" disabled={pending}>{pending ? "Adding…" : "Add"}</Button>
      <div id="watch-msg" className="basis-full" aria-live="polite">
        <FieldError message={state.errors?.value} />
        {state.ok && <p className="text-xs text-emerald-700">{state.message}</p>}
      </div>
    </form>
  );
}

const hhmm = (t: string | null) => (t ?? "").slice(0, 5);

/** `zones` comes from the server so server and browser render the same list. */
export function PreferencesForm({ prefs, zones }: { prefs: Preferences; zones: string[] }) {
  const [state, action, pending] = useActionState(savePreferencesAction, initial);
  const [quiet, setQuiet] = useState(Boolean(prefs.quiet_hours_start));
  return (
    <form action={action} className="space-y-4">
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Alert channels</legend>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="email_alerts" defaultChecked={prefs.email_alerts} /> Email</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="push_alerts" defaultChecked={prefs.push_alerts} /> Browser push notifications</label>
        <p className="text-xs text-slate-500">Alerts start arriving in the next release (Phase 12); your choices are saved now.</p>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="sensitivity">Alert me about</Label>
          <Select id="sensitivity" name="sensitivity" defaultValue={prefs.sensitivity}>
            <option value="big">Only big spikes</option>
            <option value="notable">Any notable activity</option>
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="max">At most this many alerts per hour</Label>
          <Input id="max" name="max_alerts_per_hour" type="number" min={1} max={60} defaultValue={prefs.max_alerts_per_hour} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="tz">Time zone</Label>
          <Select id="tz" name="time_zone" defaultValue={prefs.time_zone}>
            {zones.map((z) => <option key={z} value={z}>{z}</option>)}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="digest_time">Daily Pulse email at</Label>
          <div className="flex items-center gap-2">
            <input type="checkbox" name="digest_enabled" aria-label="Send the Daily Pulse" defaultChecked={prefs.digest_enabled} />
            <Input id="digest_time" name="digest_time" type="time" defaultValue={hhmm(prefs.digest_time)} />
          </div>
        </div>
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Quiet hours</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="quiet_enabled" defaultChecked={quiet} onChange={(e) => setQuiet(e.target.checked)} /> No alerts between
        </label>
        {/* Always enabled (disabled inputs aren't submitted); the checkbox decides. */}
        <div className={`flex items-center gap-2 ${quiet ? "" : "opacity-50"}`}>
          <Input aria-label="Quiet hours start" name="quiet_hours_start" type="time" defaultValue={hhmm(prefs.quiet_hours_start) || "22:00"} className="w-32" />
          <span className="text-sm">and</span>
          <Input aria-label="Quiet hours end" name="quiet_hours_end" type="time" defaultValue={hhmm(prefs.quiet_hours_end) || "07:00"} className="w-32" />
        </div>
      </fieldset>
      <div className="flex items-center gap-3" aria-live="polite">
        <Button type="submit" disabled={pending}>{pending ? "Saving…" : "Save preferences"}</Button>
        {state.ok && <span className="text-sm text-emerald-700">{state.message}</span>}
        <FieldError message={state.ok ? undefined : state.message} />
      </div>
    </form>
  );
}

export function CreateKeyForm() {
  const [state, action, pending] = useActionState(createKeyAction, initial);
  return (
    <div className="space-y-2">
      <form action={action} className="flex flex-wrap items-end gap-2">
        <div className="min-w-56 flex-1 space-y-1">
          <Label htmlFor="key-name">New key name</Label>
          <Input id="key-name" name="name" maxLength={100} placeholder="e.g. my-blog widget" />
        </div>
        <Button type="submit" disabled={pending}>Create API key</Button>
      </form>
      <FieldError message={state.errors?.name} />
      {state.key && (
        <div role="status" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm">
          <p className="font-medium">Copy your key now. It won&apos;t be shown again.</p>
          <code className="mt-1 block break-all rounded bg-white p-2 font-mono text-xs">{state.key}</code>
          <p className="mt-1 text-xs text-slate-600">Send it as the <code>X-API-Key</code> header.</p>
        </div>
      )}
    </div>
  );
}

export function DeleteAccountForm() {
  const [state, action, pending] = useActionState(deleteAccountAction, initial);
  return (
    <form action={action} className="space-y-2">
      <Label htmlFor="confirm">Type <strong>delete my account</strong> to confirm</Label>
      <div className="flex flex-wrap gap-2">
        <Input id="confirm" name="confirm" className="max-w-xs" autoComplete="off" />
        <Button variant="danger" type="submit" disabled={pending}>Delete account and data</Button>
      </div>
      <FieldError message={state.message} />
    </form>
  );
}
