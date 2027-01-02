// Slows down password guessing: at most `max` failed sign-ins per key per window.
// In memory (one server process), like the API's rate limiter.

const failures = new Map<string, number[]>();

export function tooManyFailures(key: string, max = 10, windowMs = 15 * 60_000, now = Date.now()) {
  const recent = (failures.get(key) ?? []).filter((t) => now - t < windowMs);
  failures.set(key, recent);
  return recent.length >= max;
}

export function recordFailure(key: string, now = Date.now()) {
  failures.set(key, [...(failures.get(key) ?? []), now]);
}

export function clearFailures(key: string) {
  failures.delete(key);
}
