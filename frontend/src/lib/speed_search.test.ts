import { describe, expect, it } from "vitest";
import { t } from "./messages";
import { bars, optionsName, progress, type Search, type Trial } from "./speed_search";

const trial = (changes: Partial<Trial>): Trial => ({ batch: null, guess_ahead: false, writing: 40, reading: 800, error: "", kept: false, least_free: { ram: null, vram: null }, ...changes });

describe("the search of the options", () => {
  it("names the options in words, the usual ones too", () => {
    expect(optionsName(trial({}))).toBe(t("search.usual"));
    expect(optionsName(trial({ batch: 1024 }))).toContain("1,024");
    expect(optionsName(trial({ batch: 1024, guess_ahead: true }))).toContain(" + ");
    expect(optionsName(trial({ draft: "small-model" }))).toContain("small-model");
    expect(optionsName(trial({ draft: "" }))).toBe(t("search.usual"));
    expect(optionsName(trial({ cpu_share: 0.95 }))).toContain("95");
  });

  it("draws each figure against the best of its kind, and nothing for a trial that did not start", () => {
    expect(bars([trial({}), trial({ reading: 1600, writing: 20 }), trial({ reading: null, writing: null, error: "no" })])).toEqual([
      { reading: 0.5, writing: 1 },
      { reading: 1, writing: 0.5 },
      { reading: 0, writing: 0 },
    ]);
    expect(bars([])).toEqual([]);
  });

  it("never shows a full bar before the end", () => {
    const search = { seconds: 900, budget_s: 300 } as Search;
    expect(progress(search)).toBe(0.97);
    expect(progress({ ...search, seconds: 0 })).toBe(0.03);
    expect(progress({ ...search, seconds: 150 })).toBe(0.5);
  });
});
