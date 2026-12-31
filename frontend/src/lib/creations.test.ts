import { afterEach, describe, expect, it, vi } from "vitest";
import { kindOfCode, locate, madeBy, placed, saved, titleOf, unified, worthOpening } from "./creations";
import type { Block } from "./turn";

const call = (result: string | null, name = "creation"): Block => ({ kind: "tool", name, arguments: {}, result, produced: { media: [], files: [] } });

describe("a very long line", () => {
  it("is searched in a moment", () => {
    const line = "**word** and more ".repeat(12_000);
    const from = performance.now();
    expect(locate(line + "the end of it", "more the end of it")).not.toBeNull();
    expect(performance.now() - from).toBeLessThan(1000);
  });
});

describe("what the person wrote", () => {
  afterEach(() => vi.unstubAllGlobals());
  const answers = (...given: [number, unknown][]): string[] => {
    const asked: string[] = [];
    vi.stubGlobal("document", { querySelector: () => null });
    vi.stubGlobal("fetch", async (_path: string, init?: RequestInit) => {
      asked.push((init?.method ?? "GET") + " " + (init?.body ?? ""));
      const [status, body] = given.shift()!;
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    });
    return asked;
  };
  it("goes after the version the model wrote in the meantime", async () => {
    const asked = answers([409, { error: { code: "changed", message: "newer" } }], [200, { version: 4 }], [200, { version: 5 }]);
    expect(await saved("/creations/a", "mine", 3)).toEqual({ made: { version: 5 }, after: 4 });
    expect(asked).toEqual(['PATCH {"content":"mine","base":3}', "GET ", 'PATCH {"content":"mine","base":4}']);
  });
  it("says any other refusal", async () => {
    answers([413, { error: { code: "too_big", message: "too big" } }]);
    await expect(saved("/creations/a", "mine", 3)).rejects.toMatchObject({ code: "too_big" });
  });
});

describe("a creation in the thread", () => {
  it("is read from the answer of the tool, in both languages", () => {
    expect(madeBy(call("creation:0a1b2c3d « Le pont », version 2 : enregistrée"))).toEqual({ id: "0a1b2c3d", title: "Le pont", version: 2 });
    expect(madeBy(call("creation:0a1b2c3d “The bridge”, version 1: saved"))).toEqual({ id: "0a1b2c3d", title: "The bridge", version: 1 });
    expect(madeBy(call("creation:0a1b2c3d « Horloge », version 1 : enregistrée", "creer_document"))?.title).toBe("Horloge"); // sent there by Lutin
  });

  it("is nothing when the tool read it, failed, or is another one", () => {
    for (const result of ["creation:0a1b2c3d « Le pont » (version 2)\n\ntext", "Erreur", null]) expect(madeBy(call(result))).toBeNull();
    expect(madeBy(call("creation:0a1b2c3d « x », version 2 :", "lire"))).toBeNull();
  });
});

describe("a block opened beside", () => {
  it("has the kind of its language", () => {
    expect(kindOfCode("HTML", "")).toEqual({ kind: "page", language: "" });
    expect(kindOfCode("", "<!DOCTYPE html><p>")).toEqual({ kind: "page", language: "" });
    expect(kindOfCode("mermaid", "").kind).toBe("diagram");
    expect(kindOfCode("python", "")).toEqual({ kind: "code", language: "python" });
    expect(kindOfCode("a b", "").language).toBe("");
  });

  it("is offered for what is looked at, or long", () => {
    expect(worthOpening("html", "<p>")).toBe(true);
    expect(worthOpening("python", "x = 1")).toBe(false);
    expect(worthOpening("python", "x\n".repeat(20))).toBe(true);
  });

  it("gets a title from its text", () => {
    expect(titleOf("page", "<title> A  clock </title>", "x")).toBe("A clock");
    expect(titleOf("document", "Intro\n\n## The **plan**", "x")).toBe("The plan");
    expect(titleOf("document", "\nFirst words", "x")).toBe("First words");
    expect(titleOf("code", "def total(a):", "x")).toBe("total");
    expect(titleOf("diagram", "graph TD", "Diagram")).toBe("Diagram");
    expect(titleOf("document", "w".repeat(200), "x")).toHaveLength(70);
  });
});

describe("the difference between two versions", () => {
  it("shows the changed lines with what is around", () => {
    const before = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];
    const after = [...before];
    after[4] = "five";
    expect(unified(before.join("\n"), after.join("\n"))).toBe("@@ -2 +2 @@\n 2\n 3\n 4\n-5\n+five\n 6\n 7\n 8");
  });

  it("keeps apart two places far from each other", () => {
    const before = Array.from({ length: 30 }, (_, n) => "line " + n);
    const after = before.filter((_, n) => n !== 2 && n !== 25);
    expect(unified(before.join("\n"), after.join("\n")).match(/^@@/gm)).toHaveLength(2);
  });

  it("is empty for the same text, and whole for texts too long to compare", () => {
    expect(unified("a", "a")).toBe("");
    const long = (word: string): string => Array.from({ length: 3000 }, (_, n) => word + n).join("\n");
    expect(unified(long("a"), long("b")).split("\n")).toHaveLength(6001);
  });
});

describe("a passage selected in the drawn document", () => {
  const source = "# The plan\n\nWe **must** open the [bridge](https://a.example) in *May*.\n\n- first point\n- second point";
  const found = (selected: string): string | null => {
    const place = locate(source, selected);
    return place && source.slice(place.from, place.to);
  };

  it("is found as it is, or without its marks", () => {
    expect(found("second point")).toBe("second point");
    expect(found("We must open")).toBe("We **must** open");
    expect(found("open the bridge in May")).toBe("open the [bridge](https://a.example) in *May*");
    expect(found("The plan We must")).toBe("The plan\n\nWe **must**");
    expect(found("first point\nsecond")).toBe("first point\n- second");
  });

  it("takes both marks of a pair, or none", () => {
    const text = "It is **in a very bad state** and `x` *dangerous*.\n\n* a\n* b **c**";
    const taken = (selected: string): string | null => {
      const place = locate(text, selected);
      return place && text.slice(place.from, place.to);
    };
    expect(taken("bad state and")).toBe("**in a very bad state** and");
    expect(taken("very bad")).toBe("very bad");
    expect(taken("and x dangerous")).toBe("and `x` *dangerous*");
    expect(taken("a\nb c")).toBe("a\n* b **c**");
  });

  it("is refused when it is not there or not alone", () => {
    expect(found("point")).toBeNull();
    expect(found("elephant")).toBeNull();
    expect(found(" ")).toBeNull();
  });

  it("is replaced only when the text is still the same", () => {
    expect(placed("one two three", { from: 4, to: 7, text: "two" }, "2")).toBe("one 2 three");
    expect(placed("one too three", { from: 4, to: 7, text: "two" }, "2")).toBeNull();
  });
});
