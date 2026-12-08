import { describe, expect, it } from "vitest";
import { attemptsOf, counts, eventLine, nest, titleOf, treeDelay, type TreeEvent, type TreeNode } from "./task_tree";

const node = (id: string, parent = "", state = "pending", extra: Partial<TreeNode> = {}): TreeNode => ({
  id,
  kind: "task",
  title: "Task " + id,
  goal: "",
  criteria: "",
  parent,
  depends: [],
  waiting_for: [],
  children: [],
  progress: { done: 0, total: 0 },
  state,
  reason: "",
  budget: {},
  attempts: 0,
  result: "",
  created: "",
  ...extra,
});

describe("nest", () => {
  it("puts each node under its parent, in the order given", () => {
    const roots = nest([node("a"), node("b", "a"), node("c", "a"), node("d", "b"), node("e")]);
    expect(roots.map((branch) => branch.node.id)).toEqual(["a", "e"]);
    expect(roots[0].children.map((branch) => branch.node.id)).toEqual(["b", "c"]);
    expect(roots[0].children[0].children.map((branch) => branch.node.id)).toEqual(["d"]);
  });
  it("makes a root of a node whose parent is not in the list", () => {
    expect(nest([node("a", "mission-1")]).map((branch) => branch.node.id)).toEqual(["a"]);
  });
  it("never loses a node of a loop, nor loops", () => {
    const roots = nest([node("a", "b"), node("b", "a")]);
    expect(roots.length).toBeGreaterThan(0);
    const seen: string[] = [];
    const walk = (branches: ReturnType<typeof nest>): void => branches.forEach((branch) => (seen.push(branch.node.id), walk(branch.children)));
    walk(roots);
    expect(seen.sort()).toEqual(["a", "b"]);
  });
});

describe("words", () => {
  it("names a node by its title, else its goal, else its id", () => {
    const nodes = [node("a"), node("b", "", "pending", { title: "", goal: "Do b" })];
    expect(titleOf("a", nodes)).toBe("Task a");
    expect(titleOf("b", nodes)).toBe("Do b");
    expect(titleOf("mission-9", nodes)).toBe("mission-9");
  });
  it("tells the attempts against the budget, or alone", () => {
    expect(attemptsOf(node("a", "", "running", { attempts: 1, budget: { attempts: 3 } }))).toEqual({ made: 1, of: 3 });
    expect(attemptsOf(node("a", "", "running", { attempts: 2, budget: {} }))).toEqual({ made: 2, of: null });
  });
  it("counts what is at work and reads sooner then", () => {
    const nodes = [node("a", "", "running"), node("b", "", "retrying"), node("c", "", "completed")];
    expect(counts(nodes)).toEqual({ total: 3, working: 2 });
    expect(treeDelay(nodes)).toBe(3000);
    expect(treeDelay([node("c", "", "completed")])).toBe(15000);
  });
});

describe("eventLine", () => {
  const event = (type: string, extra: Partial<TreeEvent> = {}): TreeEvent => ({ id: 1, time: "", type, from_state: "", to_state: "", detail: {}, ...extra });
  it("says a move of state with both states", () => {
    expect(eventLine(event("state", { from_state: "pending", to_state: "running" }))).toEqual({ key: "state", values: ["pending", "running"] });
  });
  it("says an attempt, started or failed with its error", () => {
    expect(eventLine(event("attempt", { detail: { attempt: 1, of: 3, event: "started" } }))).toEqual({ key: "attempt_started", values: ["1", "3"] });
    expect(eventLine(event("attempt", { detail: { attempt: 2, of: 3, event: "failed", error: "boom" } }))).toEqual({ key: "attempt_failed", values: ["2", "3", "boom"] });
  });
  it("says an edit with the fields, and keeps the name of an event it does not know", () => {
    expect(eventLine(event("edited", { detail: { fields: ["budget", "title"] } }))).toEqual({ key: "edited", values: ["budget, title"] });
    expect(eventLine(event("verdict"))).toEqual({ key: "other", values: ["verdict"] });
  });
});
