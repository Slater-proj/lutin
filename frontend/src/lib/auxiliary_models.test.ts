import { describe, expect, it } from "vitest";
import { AUX_FUNCTIONS, entriesOf, isValidEntry, withEntry } from "./auxiliary_models";
import { catalogue } from "./messages.all";

describe("auxiliary models", () => {
  it("names the nine functions", () => {
    expect([...AUX_FUNCTIONS].sort()).toEqual(["compression", "curation", "extraction", "judge", "memory", "ranking", "search", "summaries", "vision"]);
  });

  it("sets, trims and clears an entry without touching the others", () => {
    const one = withEntry({ judge: "tiny:1b" }, "search", "  qwen3:1.7b ");
    expect(one).toEqual({ judge: "tiny:1b", search: "qwen3:1.7b" });
    expect(withEntry(one, "judge", "   ")).toEqual({ search: "qwen3:1.7b" });
  });

  it("refuses a name the server would drop", () => {
    expect(isValidEntry("")).toBe(true);
    expect(isValidEntry(" ollama:qwen3:1.7b ")).toBe(true);
    expect(isValidEntry("qwen 3")).toBe(false);
    expect(isValidEntry("x".repeat(101))).toBe(false);
  });

  it("keeps from the server only known functions with a text", () => {
    expect(entriesOf({ judge: "tiny:1b", nope: "x", search: "", vision: 3 })).toEqual({ judge: "tiny:1b" });
    expect(entriesOf(null)).toEqual({});
  });

  it("has a label and a hint in French and in English for each function", () => {
    for (const name of AUX_FUNCTIONS) {
      for (const lang of ["en", "fr"] as const) {
        const texts = catalogue[lang] as Record<string, string | undefined>;
        expect(texts[`aux.f.${name}`], `${lang} aux.f.${name}`).toBeTruthy();
        expect(texts[`aux.h.${name}`], `${lang} aux.h.${name}`).toBeTruthy();
      }
    }
  });
});
