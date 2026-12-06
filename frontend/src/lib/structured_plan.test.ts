import { describe, expect, it } from "vitest";
import { changedParts, draftsOf, hasPlan, linesOf, LIMITS, textOf, ticked, tooLong, type Structure } from "./structured_plan";

const empty = (): Structure => ({ goal: "", constraints: [], budgets: [], deliverables: [], criteria: [], steps: [], current_step: "", progress: { steps: { done: 0, total: 0 }, criteria: { done: 0, total: 0 }, deliverables: { done: 0, total: 0 } }, all_checked: false });
const some = (): Structure => ({
  ...empty(),
  goal: "Ship the page",
  constraints: ["No network"],
  steps: [
    { index: 1, text: "Read", state: "done" },
    { index: 2, text: "Write", state: "todo" },
  ],
});

describe("hasPlan", () => {
  it("draws nothing for a sheet without a plan", () => {
    expect(hasPlan(empty())).toBe(false);
    expect(hasPlan(null)).toBe(false);
  });
  it("draws as soon as one part has a line", () => {
    expect(hasPlan(some())).toBe(true);
    expect(hasPlan({ ...empty(), budgets: ["3 h"] })).toBe(true);
  });
});

describe("drafts", () => {
  it("shows the lines of a part one per line, and the goal as it is", () => {
    const structure = some();
    expect(textOf(structure, "steps")).toBe("Read\nWrite");
    expect(draftsOf(structure).goal).toBe("Ship the page");
  });
  it("sends only the parts that changed", () => {
    const structure = some();
    const drafts = draftsOf(structure);
    expect(changedParts(structure, drafts)).toEqual({});
    drafts.steps = "1. Read\n2. Write\n3. Check";
    expect(changedParts(structure, drafts)).toEqual({ steps: ["Read", "Write", "Check"] });
  });
  it("sends an emptied part as an empty list", () => {
    const structure = some();
    const drafts = { ...draftsOf(structure), constraints: " \n" };
    expect(changedParts(structure, drafts)).toEqual({ constraints: [] });
  });
  it("names the part that has more lines than the sheet keeps", () => {
    const drafts = draftsOf(empty());
    expect(tooLong(drafts)).toBeNull();
    drafts.budgets = Array.from({ length: LIMITS.budgets + 1 }, (_, i) => "b" + i).join("\n");
    expect(tooLong(drafts)).toBe("budgets");
    expect(linesOf(drafts.budgets)).toHaveLength(LIMITS.budgets + 1);
  });
});

describe("ticked", () => {
  it("moves a line to done, and a done line back to todo", () => {
    expect(ticked("todo")).toBe("done");
    expect(ticked("doing")).toBe("done");
    expect(ticked("dropped")).toBe("done");
    expect(ticked("done")).toBe("todo");
  });
});
