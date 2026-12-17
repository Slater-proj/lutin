import { describe, expect, it } from "vitest";
import { atWork, canRetry, heldLines, mergeLines, needsPerson, parseChecks, share, teamDelay, type TeamRun } from "./team";

const run = (more: Partial<TeamRun> = {}): TeamRun => ({
  id: "team-1",
  title: "T",
  goal: "g",
  state: "running",
  reason: "",
  phase: "working",
  question: "",
  asks: false,
  project_changed: false,
  limits: { hours: 4, steps: 300 },
  usage: { steps: 0, hours: 0 },
  plan_card: [],
  workers: [],
  checks: [],
  result: null,
  notices: [],
  ...more,
});

describe("team", () => {
  it("asks for the person at the plan, at the merge, for a question and when a budget blocked the run", () => {
    expect(needsPerson(run())).toBe(false);
    expect(needsPerson(run({ phase: "waiting_plan", state: "waiting_approval" }))).toBe(true);
    expect(needsPerson(run({ phase: "waiting_merge", state: "waiting_approval" }))).toBe(true);
    expect(needsPerson(run({ question: "Which one?" }))).toBe(true);
    expect(needsPerson(run({ state: "blocked" }))).toBe(true);
  });

  it("reads again soon only while a run moves by itself", () => {
    expect(atWork(run())).toBe(true);
    expect(atWork(run({ phase: "waiting_plan", state: "waiting_approval" }))).toBe(false);
    expect(atWork(run({ phase: "done", state: "completed" }))).toBe(false);
    expect(teamDelay([run()])).toBe(3000);
    expect(teamDelay([run({ state: "blocked" })])).toBe(30000);
    expect(teamDelay([])).toBe(30000);
  });

  it("shares a budget out of 100 and never invents one", () => {
    expect(share(150, 300)).toBe(50);
    expect(share(900, 300)).toBe(100);
    expect(share(5, 0)).toBe(0);
    expect(share(5, undefined)).toBe(0);
  });

  it("lists what the merge would change and what a worker held back", () => {
    const shown = mergeLines(run({ result: { diff: { added: ["a.py"], changed: ["b.py"], deleted: ["c.py"], conflicts: [] } } }));
    expect(shown).toEqual([
      { path: "a.py", how: "added" },
      { path: "b.py", how: "changed" },
      { path: "c.py", how: "deleted" },
    ]);
    expect(mergeLines(run())).toEqual([]);
    expect(heldLines({ held: { "x.py": "outside" } })).toEqual(["x.py: outside"]);
  });

  it("offers a retry for a failed worker only", () => {
    expect(canRetry({ state: "failed" })).toBe(true);
    expect(canRetry({ state: "running" })).toBe(false);
  });

  it("reads the checks typed as name: command, one per line", () => {
    expect(parseChecks("tests: python -B t.py\n\nlint: ruff check . --select E:501\nbad\n: x\ny:")).toEqual([
      { name: "tests", command: "python -B t.py" },
      { name: "lint", command: "ruff check . --select E:501" },
    ]);
  });
});
