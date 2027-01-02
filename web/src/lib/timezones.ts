// Time zones for the settings form. Node's ICU still returns some old IANA names
// ("Asia/Calcutta"); show the current names instead, and always include the saved value
// so a preference never silently falls back to the first option.

const MODERN: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Europe/Kiev": "Europe/Kyiv",
  "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
  "Atlantic/Faeroe": "Atlantic/Faroe",
  "Pacific/Truk": "Pacific/Chuuk",
  "Pacific/Ponape": "Pacific/Pohnpei",
  "Pacific/Enderbury": "Pacific/Kanton",
};

export function timeZones(saved?: string, source: () => string[] = () => Intl.supportedValuesOf("timeZone")): string[] {
  const zones = new Set(source().map((z) => MODERN[z] ?? z));
  zones.delete("UTC");
  if (saved && saved !== "UTC") zones.add(saved);
  return ["UTC", ...[...zones].sort()];
}
