import { describe, expect, it } from "vitest";
import { MAX_CHIPS, sourceIds, sourceLabel, sourcePath, sourcesOfAnswer, sourcesOfTool, toolChips } from "./sources";
import type { Block } from "./turn";

describe("the sources an answer cites", () => {
  it("finds the three forms the server reads, each once, without the punctuation of the sentence", () => {
    expect(sourceIds("Vu dans conv:0000src1, puis part:0000src1:2 et file:notes/pompe.md. Encore conv:0000src1.")).toEqual(["conv:0000src1", "part:0000src1:2", "file:notes/pompe.md"]);
    expect(sourceIds("[conv:abc] titre (part:abc:0) « file:a.txt »")).toEqual(["conv:abc", "part:abc:0", "file:a.txt"]);
    expect(sourceIds("**conv:abc** et `file:src/x.py`")).toEqual(["conv:abc", "file:src/x.py"]);
  });

  it("leaves out what the server would refuse and what is glued to a word", () => {
    expect(sourceIds("conv: vide, conv:a:b, part:abc, part:abc:x, file:, topic:p:1, project:p")).toEqual([]);
    expect(sourceIds("myconv:abc http://file:x deconv:abc")).toEqual([]);
  });

  it("reads the passage lire_source read, with its range", () => {
    expect(sourcesOfTool("lire_source", { id: "conv:abc", debut: 2, fin: "5" }, "texte")).toEqual([{ id: "conv:abc", from: 2, to: 5 }]);
    expect(sourcesOfTool("lire_source", { id: "file:a.md" }, "1\tconv:zzz")).toEqual([{ id: "file:a.md", from: undefined, to: undefined }]); // the text read is not a citation
  });

  it("takes the ids a sub-question was given and those a result names, never from another tool", () => {
    expect(sourcesOfTool("sous_question", { ids: ["conv:a", "file:b.md"], question: "?" }, "Réponse.\n\nSources utilisées : conv:a").map((ref) => ref.id)).toEqual(["conv:a", "file:b.md"]);
    expect(sourcesOfTool("carte", {}, "[topic:p:1] Pompe\n[conv:c1] Réglage\n[part:c2:0] Début").map((ref) => ref.id)).toEqual(["conv:c1", "part:c2:0"]);
    expect(sourcesOfTool("lire", { chemin: "a" }, "conv:abc")).toEqual([]);
    expect(sourcesOfTool("carte", null, null)).toEqual([]);
  });

  it("shows a bounded number of chips", () => {
    const many = Array.from({ length: 20 }, (_, n) => "conv:c" + n).join(" ");
    expect(sourcesOfTool("carte", {}, many)).toHaveLength(MAX_CHIPS);
    expect(sourcesOfAnswer([{ kind: "text", text: many }])).toHaveLength(MAX_CHIPS);
  });

  it("reads the answer's text only, not its thinking or its tools", () => {
    expect(sourcesOfAnswer([{ kind: "thinking", text: "conv:t" }, { kind: "text", text: "Selon conv:a." }, { kind: "tool", name: "carte", arguments: {}, result: "conv:r", produced: { media: [], files: [] } }])).toEqual([{ id: "conv:a" }]);
  });

  it("shows a source once in an answer: under its text when it cites it, else under the first tool that names it", () => {
    const tool = (name: string, args: unknown, result: string): Block => ({ kind: "tool", name, arguments: args, result, produced: { media: [], files: [] } });
    const blocks: Block[] = [
      tool("carte", {}, "[conv:a] Un\n[conv:b] Deux"),
      tool("lire_source", { id: "conv:b" }, "#0 texte"),
      tool("sous_question", { ids: ["conv:c"] }, "Sources utilisées : conv:c"),
      { kind: "text", text: "Selon conv:a." },
    ];
    expect(toolChips(blocks, 0).map((ref) => ref.id)).toEqual(["conv:b"]); // conv:a is under the answer
    expect(toolChips(blocks, 1)).toEqual([]); // conv:b already shown
    expect(toolChips(blocks, 2).map((ref) => ref.id)).toEqual(["conv:c"]);
    expect(toolChips(blocks, 3)).toEqual([]);
  });

  it("names a chip by its kind and a short name", () => {
    expect(sourceLabel("file:src/lutin/core.py")).toEqual({ kind: "file", name: "core.py" });
    expect(sourceLabel("conv:0123456789abcdef")).toEqual({ kind: "conversation", name: "01234567" });
    expect(sourceLabel("part:0123456789abcdef:0")).toEqual({ kind: "part", name: "01234567 · 1" });
  });

  it("asks the server for the passage, with the conversation that cites it", () => {
    expect(sourcePath({ id: "file:a b.md", from: 3, to: 9 }, "c1")).toBe("/sources?id=file%3Aa+b.md&conversation=c1&from=3&to=9");
    expect(sourcePath({ id: "conv:x" }, "")).toBe("/sources?id=conv%3Ax");
  });

  it("opens a file on the lines it is cited with, each file once", () => {
    const text = "La pompe tourne [file:src/a.py:12-40], comme dit [file:src/a.py:60-70] et file:b.md.";
    expect(sourcesOfAnswer([{ kind: "text", text }] as never)).toEqual([{ id: "file:src/a.py", from: 12, to: 40 }, { id: "file:b.md" }]);
    expect(sourcesOfTool("rappeler", {}, "1. src/a.py — lignes 12-40 [file:src/a.py:12-40]")).toEqual([{ id: "file:src/a.py", from: 12, to: 40 }]);
  });
});
