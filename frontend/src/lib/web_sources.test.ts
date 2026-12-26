import { describe, expect, it } from "vitest";
import type { Block } from "./turn";
import { citation, closest, sentenceBefore, siteOf, unreadFigures, webCited, webSources } from "./web_sources";

const tool = (name: string, result: string): Block => ({ kind: "tool", name, arguments: {}, result, produced: { media: [], files: [] } });
const SEARCH = [
  "[WARNING]",
  "Results for « bridge »:",
  "",
  "[1] The town",
  "   https://www.town.example/",
  "   A small town.",
  "   Date: 2026-10-30",
  "",
  "[2] The bridge",
  "   https://bridge.example/history",
  "   About the bridge.",
  "   » The bridge opened in 1931. It is blue. […] Lorries were banned in 2004.",
  "",
  "Engine: bing",
].join("\n");
const PAGE = ["[WARNING]", "[2] https://bridge.example/history", "Title: The bridge of the Orle", "characters 0 to 60 of 60", "", "The bridge opened in 1931.", "It was built by the town."].join("\n");

describe("the figures no page holds", () => {
  const said = (text: string, asked = ""): string[] => unreadFigures([tool("web_chercher", SEARCH), { kind: "text", text }], () => asked);
  it("names the ones the model made up, with the word after them", () => {
    expect(said("It opened on 25 October 1931 and is **48 metres** long, about 12.5 % more.")).toEqual(["25 October", "48 metres", "12.5 %"]);
  });
  it("leaves the ones a page or the person wrote", () => {
    expect(said("It opened in 1931 [2], lorries left in 2004. You asked for 30 metres.", "a bridge of 30 metres?")).toEqual([]);
  });
  it("leaves one digit, lists, citations, code and addresses", () => {
    expect(said("12. The bridge has 3 arches [17].\n\n`x = 77`\n```\n1999\n```\nhttps://a.example/5555")).toEqual([]);
  });
  it("knows a figure written in another way", () => {
    const blocks = (page: string, text: string): Block[] => [tool("web_lire", PAGE.replace("The bridge opened in 1931.", page)), { kind: "text", text }];
    for (const [page, text] of [["1,240 hives", "1240 hives"], ["1240 hives", "1 240 hives"], ["version 3.15.3", "version 3.15"], ["12.5 %", "12,5 %"], ["2026-10-25", "25 October 2026"], ["3 mars 2024", "2024-03-03"], ["12,5 %", "12,50 %"], ["1.240,50 €", "1 240,50 €"], ["1 240,50 €", "1240.5 €"]])
      expect(unreadFigures(blocks(page, text), () => ""), page + " / " + text).toEqual([]);
  });
  it("does not freeze on a page of numbers", () => {
    const page = Array.from({ length: 20_000 }, (_, n) => n).join(",");
    const from = performance.now();
    expect(unreadFigures([tool("web_lire", PAGE + "\n" + page), { kind: "text", text: "In 1777 and 99999." }], () => "")).toEqual(["99999"]);
    expect(performance.now() - from).toBeLessThan(500);
  });
  it("says nothing without a page read", () => {
    expect(unreadFigures([{ kind: "text", text: "In 1789." }], () => "")).toEqual([]);
  });
});

describe("the pages of a turn", () => {
  it("reads the numbered results, their summary and the exact passages", () => {
    const found = webSources([tool("web_chercher", SEARCH)]);
    expect([...found.keys()]).toEqual([1, 2]);
    expect(found.get(1)).toEqual({ n: 1, url: "https://www.town.example/", title: "The town", passages: [], summary: ["A small town.", "Date: 2026-10-30"] });
    expect(found.get(2)?.passages).toEqual(["The bridge opened in 1931. It is blue.", "Lorries were banned in 2004."]);
  });

  it("adds the page read after the search to the same number", () => {
    const found = webSources([tool("web_chercher", SEARCH), tool("web_lire", PAGE)]).get(2);
    expect(found?.title).toBe("The bridge");
    expect(found?.passages).toContain("It was built by the town.");
    expect(webSources([tool("web_lire", PAGE)]).get(2)?.title).toBe("The bridge of the Orle");
  });

  it("ignores the results of before the numbers, other tools and a call without a result", () => {
    expect(webSources([tool("web_chercher", SEARCH.replace(/\[(\d)\]/g, "$1.")), tool("lire", SEARCH), { ...tool("web_lire", PAGE), result: null } as Block]).size).toBe(0);
  });
});

describe("the citations of an answer", () => {
  it("reads the forms models write, and nothing else", () => {
    expect(citation("[1] and")).toEqual({ numbers: [1], length: 3 });
    expect(citation("[1, 3]")).toEqual({ numbers: [1, 3], length: 6 });
    expect(citation("【2†source】")?.numbers).toEqual([2]);
    expect(citation("[^2]")?.numbers).toEqual([2]);
    for (const other of ["[1](https://a.example)", "[x]", "[12:30]", "[2026]", "a[1]", "[1]: https://a.example"]) expect(citation(other), other).toBeNull();
  });

  it("orders the cited pages by their place in the answer, and keeps the others apart", () => {
    const blocks: Block[] = [tool("web_chercher", SEARCH), { kind: "text", text: "Opened in 1931 [2], in a town [1]. Unknown [9]." }];
    expect(webCited(blocks).cited.map((one) => one.n)).toEqual([2, 1]);
    expect(webCited([blocks[0], { kind: "text", text: "No citation." }]).others.map((one) => one.n)).toEqual([2]);
  });

  it("names the site", () => {
    expect(siteOf("https://www.town.example/a?b")).toBe("town.example");
    expect(siteOf("nonsense")).toBe("nonsense");
  });
});

describe("the passage that is close to a sentence", () => {
  it("takes the sentence before the citation", () => {
    expect(sentenceBefore("The town is small. The bridge opened in 1931 [1] [2]")).toBe("The bridge opened in 1931");
  });

  it("finds it by its words and its numbers", () => {
    const passages = ["The town is old. It has shops.", "The bridge was opened in 1931. It is blue."];
    const found = closest("Le bridge opened in 1931", passages);
    expect(found && passages[found.passage].slice(found.from, found.to)).toBe("The bridge was opened in 1931.");
  });

  it("says nothing when nothing is close", () => {
    expect(closest("Elephants live in Africa and Asia", ["The bridge was opened in 1931."])).toBeNull();
    expect(closest("Yes", ["Yes."])).toBeNull();
  });
});
