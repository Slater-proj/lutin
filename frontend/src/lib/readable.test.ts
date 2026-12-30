import { describe, expect, it } from "vitest";
import { argumentLines, askedForm, withoutRawCalls } from "./readable";

describe("the raw text of a call", () => {
  it("is never shown", () => {
    expect(withoutRawCalls('[TOOL_CALLS]lister{"chemin": "a/"}[TOOL_CALLS]lister**{"chemin": "b/"}')).toBe("");
    expect(withoutRawCalls('Je commence.\n[TOOL_CALLS]ecrire[ARGS]{"chemin": "a"}')).toBe("Je commence.");
    expect(withoutRawCalls('Voici : <tool_call>{"name": "lire"}</tool_call>')).toBe("Voici :");
    expect(withoutRawCalls("<function=lire>\n<parameter=chemin>a</parameter>")).toBe("");
  });

  it("stays when it is an example, or only a word", () => {
    for (const text of ["Mistral écrit [TOOL_CALLS] avant un appel.", '```\n[TOOL_CALLS]lire{"a": 1}\n```', 'La forme est `[TOOL_CALLS]lire{"a": 1}`.', "Une phrase."]) expect(withoutRawCalls(text)).toBe(text);
  });
});

describe("the arguments of a tool", () => {
  it("are lines, not JSON", () => {
    expect(argumentLines({ chemin: "docs/a.md", suffixes: [".md", ".txt"], lignes_max: 20, vide: "" })).toEqual([
      { name: "chemin", value: "docs/a.md", language: "", long: false },
      { name: "suffixes", value: ".md, .txt", language: "", long: false },
      { name: "lignes max", value: "20", language: "", long: false },
    ]);
    expect(argumentLines({ contenu: "a\nb" })[0].long).toBe(true);
    expect(argumentLines({ chemin: "jeu/page.HTML", contenu: "<p>\n</p>" })[1]).toEqual({ name: "contenu", value: "<p>\n</p>", language: "html", long: true });
    expect(argumentLines("dir")).toEqual([{ name: "", value: "dir", language: "", long: false }]);
    expect(argumentLines(null)).toEqual([]);
    expect(argumentLines({})).toEqual([]);
  });
});

describe("a form of the past", () => {
  it("is read as its questions", () => {
    const form = askedForm("demander", { titre: "Jeu", intro: "Avant de coder :", questions: [{ question: "2D ou 3D ?", type: "choix", options: ["2D", "3D"] }, { question: "Son nom ?" }, 3] });
    expect(form).toEqual({ title: "Jeu", intro: "Avant de coder :", questions: [{ text: "2D ou 3D ?", options: ["2D", "3D"] }, { text: "Son nom ?", options: [] }] });
    expect(askedForm("lire", { questions: ["a"] })).toBeNull();
    expect(askedForm("demander", { titre: "x" })).toBeNull();
  });
});
