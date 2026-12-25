import { describe, expect, it } from "vitest";
import { foundWords } from "./found_words";

const drawn = (extract: string, asked: string): string => foundWords(extract, asked).map((piece) => (piece.found ? "[" + piece.text + "]" : piece.text)).join("");

describe("the words found in a conversation", () => {
  it("are highlighted without the marks of the server", () => {
    expect(drawn("…la «haie» fleurit en «Été» et la «haies»…", "haie ete")).toBe("…la [haie] fleurit en [Été] et la [haies]…");
  });

  it("are not confused with the quotes of the text", () => {
    expect(drawn("il a dit « haie » puis «haie»", "haie")).toBe("il a dit « haie » puis [haie]");
    expect(drawn("le mode «strict» de la «haie»", "haie")).toBe("le mode «strict» de la [haie]");
  });

  it("leave an extract without any as it is", () => {
    expect(foundWords("nothing here", "hedge")).toEqual([{ text: "nothing here", found: false }]);
    expect(foundWords("", "hedge")).toEqual([]);
  });
});
