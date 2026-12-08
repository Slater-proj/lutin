import { describe, expect, it } from "vitest";
import { isLatest, turnTime } from "./changes";

describe("turnTime", () => {
  const now = new Date(2026, 11, 4, 18, 0, 0);

  it("gives the clock alone for a request of today", () => {
    const at = new Date(2026, 11, 4, 14, 32, 0).getTime() / 1000;
    expect(turnTime(at, now, "fr")).toBe("14:32");
  });

  it("adds the day for an older request", () => {
    const at = new Date(2026, 11, 3, 9, 5, 0).getTime() / 1000;
    const label = turnTime(at, now, "fr");
    expect(label).toContain("09:05");
    expect(label).toContain("3");
    expect(label).not.toBe("09:05");
  });

  it("says nothing when the time is unknown", () => {
    expect(turnTime(0, now, "en")).toBe("");
  });
});

describe("isLatest", () => {
  const turns = [
    { id: "b", at: 2, files: 1, commands: [] },
    { id: "a", at: 1, files: 1, commands: [] },
  ];

  it("is the newest one, or none chosen", () => {
    expect(isLatest(turns, "b")).toBe(true);
    expect(isLatest(turns, null)).toBe(true);
    expect(isLatest(turns, "a")).toBe(false);
    expect(isLatest([], "a")).toBe(true);
  });
});
