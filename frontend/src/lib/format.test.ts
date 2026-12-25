import { describe, expect, it } from "vitest";
import { firstCharacters, formatBytes, formatDay, formatMemory, formatMoment, percent, shorten } from "./format";

describe("sizes", () => {
  it("are shown in the unit and with the decimal mark of the language", () => {
    expect(formatBytes(4_700_000_000, "en")).toBe("4.7 GB");
    expect(formatBytes(4_700_000_000, "fr")).toBe("4,7 Go");
    expect(formatBytes(512, "fr")).toBe("512 o");
    expect(formatBytes(27_000_000, "en")).toBe("27.0 MB");
    expect(formatBytes(120_000_000_000, "fr")).toBe("120 Go");
  });

  it("are empty when the size is not known", () => {
    for (const unknown of [null, undefined, -1, Number.NaN, Number.POSITIVE_INFINITY]) expect(formatBytes(unknown, "en")).toBe("");
  });
});

describe("memory", () => {
  it("is counted as the machines are sold: the card of 12 GB reads 12", () => {
    expect(formatMemory(12 * 2 ** 30, "fr")).toBe("12 Go");
    expect(formatMemory(32 * 2 ** 30, "en")).toBe("32 GB");
    expect(formatMemory(5.6 * 2 ** 30, "fr")).toBe("5,6 Go");
    expect(formatMemory(300 * 2 ** 20, "fr")).toBe("300 Mo");
    expect(formatMemory(2 ** 30, "en")).toBe("1 GB");
    expect(formatMemory(0, "en")).toBe("0 MB");
  });

  it("is empty when it is not known", () => {
    for (const unknown of [null, undefined, -1, Number.NaN]) expect(formatMemory(unknown, "en")).toBe("");
  });
});

describe("progress", () => {
  it("is a share between 0 and 100, and unknown while the total is", () => {
    expect(percent(50, 100)).toBe(50);
    expect(percent(150, 100)).toBe(100);
    expect(percent(-5, 100)).toBe(0);
    expect(percent(0, 0)).toBeNull();
    expect(percent(10, 0)).toBeNull();
  });
});

describe("formatDay", () => {
  it("says the day, with the year only when it is another one", () => {
    const today = new Date(2026, 11, 23);
    expect(formatDay("2026-12-03T14:05:09", "fr", today)).toBe("3 déc.");
    expect(formatDay("2026-12-03 14:05", "en", today)).toBe("3 Dec");
    expect(formatDay("2025-02-01", "en", today)).toBe("1 Feb 2025");
  });

  it("says nothing for what is not a date", () => {
    for (const stamp of ["", "yesterday", "2026"]) expect(formatDay(stamp, "fr")).toBe("");
  });
});

describe("formatMoment", () => {
  const today = new Date(2026, 11, 23);
  it("says the day and the time, from a stamp of the server or from seconds", () => {
    expect(formatMoment("2026-12-03T14:05:09", "fr", today)).toBe("3 déc., 14:05");
    expect(formatMoment("2026-12-03 14:05", "en", today)).toBe("3 Dec, 14:05");
    expect(formatMoment(new Date(2025, 1, 1, 9, 30).getTime() / 1000, "en", today)).toBe("1 Feb 2025, 09:30");
  });

  it("keeps a day alone, and what is not a date", () => {
    expect(formatMoment("2026-12-03", "fr", today)).toBe("3 déc.");
    expect(formatMoment("the day before", "en", today)).toBe("the day before");
  });
});

describe("a text cut to a length", () => {
  it("never keeps half of an emoji", () => {
    expect(shorten("abc🎉def", 5)).toBe("abc🎉…");
    expect(shorten("abc🎉def", 4)).toBe("abc…");
    expect(firstCharacters("🎉🎉🎉", 2)).toBe("🎉🎉");
  });

  it("leaves a short one as it is, and no space before the « … »", () => {
    expect(shorten("🎉🎉🎉", 3)).toBe("🎉🎉🎉");
    expect(shorten("one two three", 5)).toBe("one…");
    expect(shorten("", 5)).toBe("");
  });
});
