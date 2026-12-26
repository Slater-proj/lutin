import { describe, expect, it } from "vitest";
import { ABILITIES, abilityEntries } from "./abilities";
import { AREAS } from "./areas";
import * as groups from "./menu_groups";
import { catalogue } from "./messages.all";
import { iconOf, rank } from "./palette";

const entries = (language: "fr" | "en") => abilityEntries((key) => (catalogue[language] as Record<string, string>)[key], "");
const found = (typed: string, language: "fr" | "en" = "fr"): string[] => rank(entries(language), typed).map((entry) => entry.target);

describe("what Lutin can do, in the palette", () => {
  it("has its words in both languages", () => {
    for (const language of ["fr", "en"] as const) expect(entries(language).filter((entry) => !entry.label || !entry.hidden)).toEqual([]);
  });

  it("leads to a part that exists, or asks the chat", () => {
    const parts = Object.values(groups).filter(Array.isArray).flatMap((all) => groups.flatten(all as unknown as groups.MenuGroup[]));
    for (const { target } of ABILITIES) {
      if (target.startsWith("ask:")) continue;
      const [, area, part] = target.split("/");
      expect(AREAS.map((one) => one.id as string)).toContain(area);
      expect(parts).toContain(part);
    }
  });

  it("is found with the words of a person who knows another tool", () => {
    expect(found("temperature")).toEqual(["ask:style"]);
    expect(found("incognito")).toEqual(["ask:temporary"]);
    expect(found("openai compatible")).toEqual(["#/machines/api"]);
    expect(found("rag")).toContain("#/memory/documents");
    expect(found("system prompt", "en")).toEqual(["ask:style"]);
    expect(found("wifi")).toEqual(["#/machines/devices"]);
  });

  it("shows the icon of the thing", () => {
    expect(iconOf(entries("fr")[0])).toBe("private");
  });
});
