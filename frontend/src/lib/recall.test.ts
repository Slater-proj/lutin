import { describe, expect, it } from "vitest";
import { leavesRecall, sentHistory, takesArrow } from "./recall";

const user = (content: string) => ({ role: "user" as const, content });
const answer = (content: string) => ({ role: "assistant" as const, content });

describe("sentHistory", () => {
  it("lists what the conversation stores, oldest first, then what only the page knows", () => {
    expect(sentHistory([user("un"), answer("a"), user(" deux "), answer("b")], ["/web off"])).toEqual(["un", "deux", "/web off"]);
  });

  it("does not repeat a text the conversation already holds, nor the same text twice in a row", () => {
    expect(sentHistory([user("un"), user("un"), user("deux")], ["deux", "trois"])).toEqual(["un", "deux", "trois"]);
  });

  it("skips empty messages and keeps the last fifty", () => {
    const many = Array.from({ length: 60 }, (_, index) => user("m" + index));
    const kept = sentHistory([user("  "), ...many], []);
    expect(kept).toHaveLength(50);
    expect(kept[49]).toBe("m59");
  });

  it("is empty for a new conversation", () => {
    expect(sentHistory([], [])).toEqual([]);
  });
});

describe("takesArrow", () => {
  const empty = { value: "", start: 0, end: 0 };

  it("takes ↑ in an empty box and nothing else there", () => {
    expect(takesArrow("ArrowUp", false, empty, false, 2)).toBe(true);
    expect(takesArrow("ArrowDown", false, empty, false, 2)).toBe(false);
    expect(takesArrow("ArrowUp", false, empty, false, 0)).toBe(false);
  });

  it("leaves a selection (a modified arrow) to the field", () => {
    expect(takesArrow("ArrowUp", true, empty, false, 2)).toBe(false);
  });

  it("leaves a box with the person's own text alone, several lines or not", () => {
    expect(takesArrow("ArrowUp", false, { value: "a\nb", start: 0, end: 0 }, false, 2)).toBe(false);
    expect(takesArrow("ArrowDown", false, { value: "abc", start: 3, end: 3 }, false, 2)).toBe(false);
  });

  it("goes through a recalled message of several lines only from its first line up and its last line down", () => {
    const text = "un\ndeux";
    expect(takesArrow("ArrowUp", false, { value: text, start: text.length, end: text.length }, true, 2)).toBe(false);
    expect(takesArrow("ArrowUp", false, { value: text, start: 1, end: 1 }, true, 2)).toBe(true);
    expect(takesArrow("ArrowDown", false, { value: text, start: 1, end: 1 }, true, 2)).toBe(false);
    expect(takesArrow("ArrowDown", false, { value: text, start: text.length, end: text.length }, true, 2)).toBe(true);
    expect(takesArrow("ArrowUp", false, { value: text, start: 0, end: 3 }, true, 2)).toBe(false);
  });
});

describe("leavesRecall", () => {
  it("keeps the recall for the keys that only move, ends it for the keys that edit", () => {
    for (const key of ["ArrowLeft", "ArrowUp", "Home", "Shift"]) expect(leavesRecall(key)).toBe(false);
    for (const key of ["a", "Backspace", "Enter", "Delete"]) expect(leavesRecall(key)).toBe(true);
  });
});
