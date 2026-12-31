import { describe, expect, it } from "vitest";
import { languageOf, spoken } from "./spoken_text";

const say = (text: string) => spoken(text, (what) => `<${what}>`);

describe("what is read aloud of an answer", () => {
  it("leaves the marks of Markdown out", () => {
    expect(say("# Title\n\nSome **bold** and `code`, see [the page](https://a.b/c).\n\n- one\n- two")).toEqual(["Title", "Some bold and code, see the page.", "one", "two"]);
  });

  it("names a block of code, a table and a formula instead of reading them, and once when two follow", () => {
    expect(say("Look:\n\n```py\nx = 1\n```\n\n```py\ny = 2\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nWith $x^2$ here.\n\n$$\ny\n$$")).toEqual(["Look:", "<code>", "<table>", "With <math> here.", "<math>"]);
  });

  it("cuts after each sentence, never inside a number or a name", () => {
    expect(say("It costs 3.5 euros. See lutin.dev for more! « Vraiment ? » Oui.")).toEqual(["It costs 3.5 euros.", "See lutin.dev for more!", "« Vraiment ? »", "Oui."]);
  });

  it("keeps every piece short, and loses no word", () => {
    const long = Array.from({ length: 120 }, (_, i) => `word${i}`).join(" ");
    const pieces = say(long);
    expect(Math.max(...pieces.map((piece) => piece.length))).toBeLessThanOrEqual(220);
    expect(pieces.join(" ")).toBe(long);
    expect(say("x".repeat(500)).join("")).toBe("x".repeat(500));
  });

  it("says the site of an address, and no picture", () => {
    expect(say("Done 🎉 at https://example.org/a/long/path?x=1")).toEqual(["Done at example.org"]);
    expect(say("🎉\n\n---")).toEqual([]);
  });

  it("leaves the number of a source out", () => {
    expect(say("It rains [1].")).toEqual(["It rains."]);
  });
});

describe("the language of a text", () => {
  it("is told from its common words", () => {
    expect(languageOf("Le chat est dans la maison et il ne veut pas sortir.", "en")).toBe("fr");
    expect(languageOf("The cat is in the house and it does not want to go.", "fr")).toBe("en");
    expect(languageOf("Der Hund ist nicht mit dem Kind auf der Straße.", "fr")).toBe("de");
  });

  it("is that of the page when nothing tells", () => {
    expect(languageOf("42", "fr")).toBe("fr");
    expect(languageOf("", "en")).toBe("en");
  });
});
