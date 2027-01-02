import { formatBytes, formatNumber, formatPercent, pageHref, timeAgo } from "@/lib/utils";

describe("formatting", () => {
  it("formats numbers, shares and byte changes", () => {
    expect(formatNumber(1234567)).toBe("1,234,567");
    expect(formatNumber(89.24, 1)).toBe("89.2");
    expect(formatNumber(null)).toBe("–");
    expect(formatPercent(0.3843)).toBe("38%");
    expect(formatBytes(519)).toBe("+519");
    expect(formatBytes(-6)).toBe("-6");
    expect(formatBytes(0)).toBe("0");
  });

  it("says how long ago, relative to a given clock", () => {
    const now = new Date("2027-01-02T12:00:00Z");
    expect(timeAgo("2027-01-02T11:59:30Z", now)).toBe("30 s ago");
    expect(timeAgo("2027-01-02T11:15:00Z", now)).toBe("45 min ago");
    expect(timeAgo("2027-01-02T07:00:00Z", now)).toBe("5 h ago");
    expect(timeAgo("2026-12-28T12:00:00Z", now)).toBe("5 days ago");
    expect(timeAgo("2027-01-02T12:00:05Z", now)).toBe("just now");
    expect(timeAgo(null, now)).toBe("–");
  });

  it("builds page links with underscores and escaping", () => {
    expect(pageHref("enwiki", "2026 United States attack on Cuba")).toBe(
      "/pages/enwiki/2026_United_States_attack_on_Cuba",
    );
    expect(pageHref("enwiki", "AC/DC")).toBe("/pages/enwiki/AC%2FDC");
  });
});
