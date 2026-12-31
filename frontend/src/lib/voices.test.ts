import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keepChoice, localVoices, readChoice, voiceFor, type Voice } from "./voices";

const voice = (name: string, lang: string, localService = true, preferred = false): Voice => ({ name, lang, voiceURI: "uri:" + name, localService, default: preferred });
const NONE = { rate: 1, voices: {} };

describe("the voices offered", () => {
  it("are those of the device, never one that sends the text out", () => {
    const all = [voice("Google français", "fr-FR", false), voice("Zoé", "fr-FR"), voice("Anna", "en-US")];
    expect(localVoices(all).map((one) => one.name)).toEqual(["Anna", "Zoé"]);
    expect(voiceFor([voice("Google français", "fr-FR", false, true)], "fr", NONE)).toBeUndefined();
  });

  it("follow the choice, then the preferred one, then the first, in the language asked", () => {
    const all = [voice("A", "fr-FR"), voice("B", "fr_CA", true, true), voice("C", "en-GB")];
    expect(voiceFor(all, "fr", { rate: 1, voices: { fr: "uri:A" } })?.name).toBe("A");
    expect(voiceFor(all, "fr", { rate: 1, voices: { fr: "uri:gone" } })?.name).toBe("B");
    expect(voiceFor(all, "en", NONE)?.name).toBe("C");
    expect(voiceFor(all, "de", NONE)).toBeUndefined();
  });
});

describe("the choice kept in this browser", () => {
  const stored = new Map<string, string>();
  beforeEach(() => vi.stubGlobal("localStorage", { getItem: (key: string) => stored.get(key) ?? null, setItem: (key: string, value: string) => stored.set(key, value) }));
  afterEach(() => {
    stored.clear();
    vi.unstubAllGlobals();
  });

  it("comes back as it was", () => {
    keepChoice({ rate: 1.5, voices: { fr: "uri:A" } });
    expect(readChoice()).toEqual({ rate: 1.5, voices: { fr: "uri:A" } });
  });

  it("is ignored when it makes no sense", () => {
    for (const wrong of ["not json", '{"rate": 40, "voices": {"fr": 3}}', "null"]) {
      stored.set("lutin.voice", wrong);
      expect(readChoice()).toEqual(NONE);
    }
  });
});
