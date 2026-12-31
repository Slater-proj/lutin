import { describe, expect, it } from "vitest";
import { parseInline } from "./markdown";
import { cutAtFiles, fileOfLink, filesOf, isNamed } from "./named_files";
import { sourceIds } from "./sources";
import type { Block } from "./turn";

const tool = (path: string, result = "Écrit", files: { id: string; name: string; size: number; path: string }[] = []): Block => ({ kind: "tool", name: "ecrire", arguments: { chemin: path }, result, produced: { media: [], files } });

describe("the files an answer names", () => {
  it("tells a file from a page of the web", () => {
    for (const file of ["file:///share/game/index.html", "game/index.html", "./notes.md", "C:\\work\\index.html", "index.html#top"]) expect(fileOfLink(file), file).toBe(file);
    for (const other of ["https://example.org/a.html", "javascript:alert(1)", "data:text/html,hi", "/api/v1/status", "#top", "//example.org/a.html", "example.com"]) expect(fileOfLink(other), other).toBe("");
  });

  it("makes them a node of their own, never a link the browser follows", () => {
    expect(parseInline("[page](file:///share/index.html)")).toEqual([{ kind: "file", path: "file:///share/index.html", children: [{ kind: "text", text: "page" }] }]);
    expect(parseInline("[`index.html`](game/index.html)")).toEqual([{ kind: "file", path: "game/index.html", children: [{ kind: "code", text: "index.html" }] }]);
    expect(parseInline("[x](javascript:alert(1))").some((node) => node.kind === "file" || node.kind === "link")).toBe(false);
  });

  it("knows those the tools read or wrote", () => {
    const files = filesOf([tool("game/index.html"), tool("lost.js", "Erreur : introuvable"), tool("", "ok", [{ id: "1", name: "report.pdf", size: 1, path: "C:\\work\\report.pdf" }])]);
    expect(["game/index.html", "index.html", "./game/index.html", "game\\index.html", "report.pdf"].every((one) => isNamed(one, files))).toBe(true);
    expect(["lost.js", "other.html", "npm run build"].some((one) => isNamed(one, files))).toBe(false);
  });

  it("finds them in a sentence without any mark", () => {
    const files = filesOf([tool("game/index.html")]);
    expect(cutAtFiles("Open game/index.html, then index.html.", files)).toEqual([
      { text: "Open ", file: false },
      { text: "game/index.html", file: true },
      { text: ", then ", file: false },
      { text: "index.html", file: true },
      { text: ".", file: false },
    ]);
    for (const other of ["See other.html and version 1.2.", ""]) expect(cutAtFiles(other, files)).toEqual([{ text: other, file: false }]);
    expect(cutAtFiles("index.html", undefined)).toEqual([{ text: "index.html", file: false }]);
  });

  it("does not take a file:// address for a source of the answer", () => {
    expect(sourceIds("see [page](file:///share/index.html) and file:notes.md")).toEqual(["file:notes.md"]);
  });
});
