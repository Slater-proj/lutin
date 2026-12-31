import { describe, expect, it } from "vitest";
import { firstChoice, forModel, sent, strengthOf, usable, weight, type Found, type FoundFile } from "./model_files";

const file = (path: string, more: Partial<FoundFile> = {}): FoundFile => ({ path, name: path, size_bytes: 100, quantization: "Q4_K_M", architecture: "llama", parts: 1, projector: "", fit: null, problem: "", listed_as: "", ...more });
const found = (files: FoundFile[], folder = false): Found => ({ folder, more: false, network: false, files });

describe("the files of this PC", () => {
  it("takes only a whole model that is not in the list", () => {
    expect([file("a"), file("b", { problem: "cut" }), file("c", { listed_as: "c" })].map(usable)).toEqual([true, false, false]);
  });

  it("ticks the one file asked for, and nothing in a folder", () => {
    expect(firstChoice(found([file("a")]))).toEqual(["a"]);
    expect(firstChoice(found([file("a", { problem: "cut" })]))).toEqual([]);
    expect(firstChoice(found([file("a"), file("b")], true))).toEqual([]);
  });

  it("counts what a copy takes", () => {
    expect(weight(found([file("a"), file("b", { size_bytes: 50 }), file("c", { size_bytes: null })]), ["b", "c"])).toBe(50);
  });
});

describe("the adapters", () => {
  it("sends a path and a strength, nothing else", () => {
    expect(sent([{ path: "p", name: "n", strength: 0.5, missing: true }])).toEqual([{ path: "p", strength: 0.5 }]);
  });

  it("keeps a strength in its bounds", () => {
    expect([0, 0.333, 9, "", "x", "0.8"].map(strengthOf)).toEqual([0.05, 0.33, 2, 1, 1, 0.8]);
  });

  it("asks for a model by its name, whatever it holds", () => {
    expect(forModel("/x", "a/b:c d")).toBe("/x?model=a%2Fb%3Ac%20d");
  });
});
