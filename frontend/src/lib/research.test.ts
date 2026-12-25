import { describe, expect, it } from "vitest";
import { citedPages, duration, progress, running, sites, stepOf, type Research, type ResearchPart } from "./research";

const part = (extra: Partial<ResearchPart> = {}): ResearchPart => ({ question: "Q", query: "q", searches: [], read: false, written: false, checked: false, checks: [], ...extra });
const page = (n: number, at: number, site = "a.example", cited = 0) => ({ n, part: at, url: `https://${site}/${n}`, title: "T" + n, site, date: "", cited, text: "One. […] Two." });
const research = (extra: Partial<Research> = {}): Research => ({
  id: "0a1b2c3d", conversation: "c", question: "?", title: "T", depth: "quick", limits: { parts: 3, pages: 10, minutes: 10 }, state: "searching", why: "", error: "", parts: [part(), part()], pages: [], now: "", preview: "", creation: "", seconds: 0, ...extra,
});

describe("a deep research", () => {
  it("moves forward with each page, part and check, and never back", () => {
    const steps = [
      research(),
      research({ pages: [page(1, 0)] }),
      research({ parts: [part({ read: true }), part()], pages: [page(1, 0)] }),
      research({ parts: [part({ read: true }), part()], pages: [page(1, 0), page(2, 1)] }),
      research({ parts: [part({ read: true }), part({ read: true })], state: "writing" }),
      research({ parts: [part({ read: true, written: true }), part({ read: true })], state: "writing" }),
      research({ parts: [part({ read: true, written: true }), part({ read: true, written: true })], state: "checking" }),
      research({ parts: [part({ read: true, written: true, checked: true }), part({ read: true, written: true, checked: true })], state: "writing" }),
      research({ parts: [part({ read: true })], state: "done" }),
    ].map(progress);
    expect([...steps].sort((a, b) => a - b)).toEqual(steps);
    expect(steps[0]).toBe(0);
    expect(steps.at(-1)).toBe(1);
  });

  it("says which step it is at, a pause included", () => {
    expect(stepOf(research())).toBe(0);
    expect(stepOf(research({ parts: [part({ read: true })], state: "writing" }))).toBe(1);
    expect(stepOf(research({ parts: [part({ read: true, written: true })], state: "checking" }))).toBe(2);
    expect(stepOf(research({ parts: [part({ read: true, written: true, checked: true })], state: "writing" }))).toBe(2);
    expect(running("paused")).toBe(false);
    expect(running("checking")).toBe(true);
  });

  it("counts the sites and the time", () => {
    expect(sites([page(1, 0), page(2, 0, "b.example"), page(3, 0)])).toEqual([{ site: "b.example", count: 1 }, { site: "a.example", count: 2 }]);
    expect([duration(9.6), duration(245)]).toEqual(["10 s", "4 min 05 s"]);
  });

  it("gives the pages by their number in the report", () => {
    const cited = citedPages(research({ pages: [page(4, 0, "a.example", 1), page(5, 0)] }));
    expect([...cited.keys()]).toEqual([1]);
    expect(cited.get(1)).toMatchObject({ n: 1, title: "T4", passages: ["One.", "Two."] });
  });
});
