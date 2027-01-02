import { clearFailures, recordFailure, tooManyFailures } from "@/lib/attempts";
import { apiDetail } from "@/lib/errors";
import { fieldErrors, signupSchema } from "@/lib/signup";
import { timeZones } from "@/lib/timezones";

describe("sign-up validation", () => {
  it("accepts a good sign-up", () => {
    const r = signupSchema.safeParse({ name: "Ada", email: "ada@example.com", password: "long-enough-1", confirm: "long-enough-1" });
    expect(r.success).toBe(true);
  });

  it("explains every problem, one message per field", () => {
    const r = signupSchema.safeParse({ name: " ", email: "nope", password: "short", confirm: "other" });
    expect(r.success).toBe(false);
    if (!r.success) {
      expect(fieldErrors(r.error)).toEqual({
        name: "Enter your name",
        email: "Enter a valid email address",
        password: "Use at least 10 characters",
        confirm: "Passwords don't match",
      });
    }
  });
});

describe("API error messages", () => {
  it("turns FastAPI validation lists into one sentence", () => {
    expect(apiDetail("already on the watchlist")).toBe("already on the watchlist");
    expect(apiDetail([{ loc: ["body", "time_zone"], msg: "Value error, unknown time zone 'Mars/Base'" }]))
      .toBe("time zone: unknown time zone 'Mars/Base'");
    expect(apiDetail(null)).toBe("The request was not accepted");
  });
});

describe("time zones", () => {
  it("uses current names and always keeps the saved zone", () => {
    const zones = timeZones("Asia/Kolkata", () => ["Asia/Calcutta", "Europe/Kiev", "UTC", "America/New_York"]);
    expect(zones).toEqual(["UTC", "America/New_York", "Asia/Kolkata", "Europe/Kyiv"]);
    expect(timeZones("Pacific/Made_Up", () => ["UTC"])).toEqual(["UTC", "Pacific/Made_Up"]);
  });
});

describe("sign-in throttling", () => {
  it("blocks after 10 failures in 15 minutes, then forgets", () => {
    const t0 = 1_000_000;
    for (let i = 0; i < 10; i++) recordFailure("a@example.com", t0 + i);
    expect(tooManyFailures("a@example.com", 10, 15 * 60_000, t0 + 100)).toBe(true);
    expect(tooManyFailures("a@example.com", 10, 15 * 60_000, t0 + 15 * 60_000 + 100)).toBe(false);
    recordFailure("b@example.com", t0);
    clearFailures("b@example.com");
    expect(tooManyFailures("b@example.com", 1, 60_000, t0)).toBe(false);
  });
});
