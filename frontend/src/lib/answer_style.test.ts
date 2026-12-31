import { describe, expect, it } from "vitest";
import { changed, NUMBERS, numberIn, same, starters, stops, tidy } from "./answer_style";
import { en } from "./messages.en";
import { fr } from "./messages.fr";

describe("the style of a conversation", () => {
  it("keeps only what it says", () => {
    expect(tidy({ name: "Short", instruction: "  ", model: "", sampling: { top_p: undefined, stop: [] } })).toEqual({});
    expect(tidy({ name: "Short", instruction: " Be brief. ", sampling: { temperature: 0 } })).toEqual({ name: "Short", instruction: "Be brief.", sampling: { temperature: 0 } });
  });

  it("loses its name when it is changed by hand", () => {
    expect(changed({ name: "Short", instruction: "Be brief." }, { effort: "high" })).toEqual({ instruction: "Be brief.", effort: "high" });
    expect(changed({ instruction: "Be brief." }, { instruction: "" })).toEqual({});
  });

  it("is the same whatever the order of its fields", () => {
    expect(same({ instruction: "a", sampling: { top_p: 0.5, seed: 1 } }, { sampling: { seed: 1, top_p: 0.5 }, instruction: "a " })).toBe(true);
    expect(same({ name: "A", effort: "low" }, { name: "B", effort: "low" })).toBe(false);
  });

  it("reads a number with a comma, within its bounds", () => {
    const temperature = NUMBERS[0];
    expect([numberIn("0,7", temperature), numberIn("9", temperature), numberIn("", temperature), numberIn("warm", temperature)]).toEqual([0.7, 2, undefined, undefined]);
    expect(numberIn("40.6", NUMBERS[2])).toBe(41);
  });

  it("reads the texts that end an answer, one per line", () => {
    expect(stops(" END \n\n###\n1\n2\n3")).toEqual(["END", "###", "1", "2"]);
  });

  it("offers styles that say something in both languages", () => {
    for (const words of [fr, en]) for (const style of starters((key) => words[key])) expect(style.name && style.instruction).toBeTruthy();
  });
});
