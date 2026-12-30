import { describe, expect, it } from "vitest";
import { baseLanguage, chooseTranslation, chunks, deviceAvailability, deviceTranslate, sameLanguage, type Scope } from "./translate";

describe("sameLanguage", () => {
  it("compares the main part of the tags and nothing else", () => {
    expect(sameLanguage("fr-CA", "fr")).toBe(true);
    expect(sameLanguage("EN_us", "en")).toBe(true);
    expect(sameLanguage("en", "fr")).toBe(false);
    expect(sameLanguage("", "")).toBe(false);
    expect(baseLanguage(" zh-Hant ")).toBe("zh");
  });
});

describe("chooseTranslation", () => {
  it("offers nothing when the text is already in the language of the person, whatever the browser can do", () => {
    expect(chooseTranslation("fr", "fr", "available")).toEqual({ kind: "none" });
    expect(chooseTranslation("en-GB", "en", null)).toEqual({ kind: "none" });
  });
  it("prefers the device when the browser can translate, and says when a pack is fetched first", () => {
    expect(chooseTranslation("en", "fr", "available")).toEqual({ kind: "device", download: false });
    expect(chooseTranslation("en", "fr", "downloadable")).toEqual({ kind: "device", download: true });
    expect(chooseTranslation("en", "fr", "downloading")).toEqual({ kind: "device", download: true });
  });
  it("falls back to the model when the browser has no translator, refuses the pair or does not answer", () => {
    expect(chooseTranslation("en", "fr", null)).toEqual({ kind: "model" });
    expect(chooseTranslation("en", "fr", "unavailable")).toEqual({ kind: "model" });
  });
});

describe("chunks", () => {
  it("keeps a short text whole and drops empty paragraphs", () => {
    expect(chunks("One.\n\n\n\nTwo.\n\n  \n")).toEqual(["One.", "Two."]);
  });
  it("cuts a long paragraph between sentences, never above the limit", () => {
    const sentence = "This is a sentence of about forty characters.";
    const pieces = chunks(Array(10).fill(sentence).join(" "), 120);
    expect(pieces.length).toBeGreaterThan(1);
    for (const piece of pieces) {
      expect(piece.length).toBeLessThanOrEqual(120);
      expect(piece.endsWith(".")).toBe(true);
    }
    expect(pieces.join(" ")).toBe(Array(10).fill(sentence).join(" "));
  });
  it("cuts a sentence that is longer than the limit by itself, so that nothing is lost", () => {
    const pieces = chunks("x".repeat(250), 100);
    expect(pieces.map((piece) => piece.length)).toEqual([100, 100, 50]);
  });
});

function scope(over: Partial<Scope>): Scope {
  return { isSecureContext: true, ...over };
}

describe("deviceAvailability", () => {
  it("is null without a translator, on a page that is not secure, or when the browser throws", async () => {
    expect(await deviceAvailability("en", "fr", scope({}))).toBeNull();
    expect(await deviceAvailability("en", "fr", scope({ isSecureContext: false, Translator: { availability: async () => "available", create: async () => ({ translate: async (x: string) => x }) } }))).toBeNull();
    expect(await deviceAvailability("en", "fr", scope({ Translator: { availability: async () => { throw new Error("no"); }, create: async () => ({ translate: async (x: string) => x }) } }))).toBeNull();
  });
  it("asks the browser about the base languages and returns what it answers", async () => {
    const asked: unknown[] = [];
    let times = 0;
    const without = scope({ Translator: { availability: async () => (times++, "unavailable"), create: async () => ({ translate: async (x: string) => x }) } });
    expect(await Promise.all([1, 2, 3].map(() => deviceAvailability("en", "br", without)))).toEqual(["unavailable", "unavailable", "unavailable"]);
    expect(times).toBe(1); // forty cards, one question
    const answer = await deviceAvailability("en-US", "fr-CA", scope({ Translator: { availability: async (options) => (asked.push(options), "downloadable"), create: async () => ({ translate: async (x: string) => x }) } }));
    expect(answer).toBe("downloadable");
    expect(asked).toEqual([{ sourceLanguage: "en", targetLanguage: "fr" }]);
  });
});

describe("deviceTranslate", () => {
  it("creates one translator per pair, translates the pieces in order and joins them", async () => {
    let created = 0;
    const calls: string[] = [];
    const translator = scope({
      Translator: {
        availability: async () => "available",
        create: async () => (created++, { translate: async (text: string) => (calls.push(text), "T(" + text + ")") }),
      },
    });
    expect(await deviceTranslate("One.\n\nTwo.", "en", "fr", translator)).toBe("T(One.)\n\nT(Two.)");
    expect(await deviceTranslate("Three.", "en", "fr", translator)).toBe("T(Three.)");
    expect(created).toBe(1);
    expect(calls).toEqual(["One.", "Two.", "Three."]);
  });
  it("tries again to create a translator that failed", async () => {
    let attempts = 0;
    const translator = scope({
      Translator: {
        availability: async () => "available",
        create: async () => {
          attempts++;
          if (attempts === 1) throw new Error("not allowed");
          return { translate: async (text: string) => text.toUpperCase() };
        },
      },
    });
    await expect(deviceTranslate("a", "de", "es", translator)).rejects.toThrow("not allowed");
    expect(await deviceTranslate("a", "de", "es", translator)).toBe("A");
  });
  it("refuses when the browser has no translator", async () => {
    await expect(deviceTranslate("a", "en", "fr", scope({}))).rejects.toThrow();
  });
});
