import { describe, expect, it } from "vitest";
import { authenticationOf, daysLeft, deviceCounts, exampleCommand, parseDays, tokenState, whenText } from "./api_centre";
import { catalogue } from "./messages.all";

const DAY = 86400;

describe("API centre", () => {
  it("says how a caller proves who it is, for each level and for one it does not know", () => {
    expect(["local", "network", "proxy", "other"].map(authenticationOf)).toEqual(["local", "network", "proxy", "unknown"]);
  });

  it("counts the paired devices by what they may do", () => {
    const device = (write: boolean) => ({ id: String(write) + Math.random(), name: "x", write, seen_at: 0 });
    expect(deviceCounts([])).toEqual({ total: 0, writing: 0, reading: 0 });
    expect(deviceCounts([device(true), device(false), device(false)])).toEqual({ total: 3, writing: 1, reading: 2 });
  });

  it("counts whole days left, never below zero, and marks the last days and the past", () => {
    const now = 1_000_000;
    expect(daysLeft({ expires: now + 10 * DAY }, now)).toBe(10);
    expect(daysLeft({ expires: now + 10 * DAY - 1 }, now)).toBe(10);
    expect(daysLeft({ expires: now - 5 }, now)).toBe(0);
    expect(tokenState({ expires: now + 30 * DAY, expired: false }, now)).toBe("active");
    expect(tokenState({ expires: now + 3 * DAY, expired: false }, now)).toBe("soon");
    expect(tokenState({ expires: now + 4 * DAY, expired: false }, now)).toBe("active");
    expect(tokenState({ expires: now - 1, expired: false }, now)).toBe("expired");
    expect(tokenState({ expires: now + 30 * DAY, expired: true }, now)).toBe("expired");
  });

  it("reads a number of days only when it is a whole number from 1 to 365", () => {
    expect(["1", " 30 ", "365"].map(parseDays)).toEqual([1, 30, 365]);
    expect(["", "0", "366", "-1", "1.5", "7 days", "1e2", "00000"].map(parseDays)).toEqual([null, null, null, null, null, null, null, null]);
  });

  it("gives a command to try the models without any secret in it", () => {
    expect(exampleCommand("http://192.168.1.5:8777/v1")).toBe('curl http://192.168.1.5:8777/v1/models -H "Authorization: Bearer <token>"');
  });

  it("writes a date, and nothing for no date", () => {
    expect(whenText(null, "en")).toBe("");
    expect(whenText(1_700_000_000, "en")).toMatch(/2023/);
  });

  it("has every text of the page in French and in English", () => {
    const keys = Object.keys(catalogue.en).filter((key) => key.startsWith("apic."));
    expect(keys.length).toBeGreaterThan(30);
    const french = catalogue.fr as Record<string, string | undefined>;
    for (const key of keys) expect(french[key], key).toBeTruthy();
  });
});
