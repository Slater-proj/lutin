import { describe, expect, it } from "vitest";
import { atWork, canRetry, goesOnline, heldLines, mergeLines, missing, needsPerson, parseChecks, phaseStage, planOfOne, roomShares, share, steps, teamDelay, workerStage, workTime, type TeamRun } from "./team";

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
  plan: {},
  on_hold: false,
  waiting_for_room: "",
  plan_card: [],
  workers: [],
  checks: [],
  result: null,
  notices: [],
  integration: "",
  ...more,
});

describe("programs of other makers", () => {
  const program = { id: "codex", name: "Codex", page: "", installed: true, version: "1", key: true, provider: "openai", local: false, models: [] };

  it("says what a program lacks before its first agent: itself, then a key, unless a model of this machine can serve it", () => {
    expect(missing({ ...program, installed: false, key: false })).toBe("program");
    expect(missing({ ...program, key: false })).toBe("key");
    expect(missing({ ...program, key: false, local: true })).toBe("");
    expect(missing(program)).toBe("");
  });

  it("knows which agents send the project away", () => {
    expect(goesOnline({ program: "", model: "" })).toBe(false);
    expect(goesOnline({ program: "aider", model: "" })).toBe(false);
    expect(goesOnline({ program: "aider", model: "openai:x" })).toBe(true);
    expect(goesOnline({ program: "claude", model: "" })).toBe(true);
  });

  it("gives the whole work and every check to one agent", () => {
    const plan = planOfOne("do it", "Codex", "codex", [{ name: "tests" }]);
    expect(plan.workers).toEqual([{ id: "w1", title: "Codex", brief: "do it", profile: "codex", write_set: ["."], depends_on: [], checks: ["tests"] }]);
  });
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

  it("puts the agents in steps: those that may work together, then those that wait for them", () => {
    const agent = (id: string, ...depends_on: string[]) => ({ id, depends_on });
    expect(steps([agent("a"), agent("b", "a"), agent("c"), agent("d", "b", "c")]).map((step) => step.map((one) => one.id))).toEqual([["a", "c"], ["b"], ["d"]]);
    expect(steps([agent("a", "gone")])).toHaveLength(1); // an agent taken out of the plan holds nobody back
    expect(steps([agent("a", "b"), agent("b", "a")])).toHaveLength(1);
    expect(steps([])).toEqual([]);
  });

  it("says where each stage of a run stands", () => {
    const at = (phase: string, state = "running") => (["plan", "checks", "you"] as const).map((stage) => phaseStage({ phase, state }, stage));
    expect(at("planning")).toEqual(["on", "next", "next"]);
    expect(at("working")).toEqual(["done", "next", "next"]);
    expect(at("judging")).toEqual(["done", "on", "next"]);
    expect(at("judging", "blocked")).toEqual(["done", "stuck", "next"]);
    expect(at("waiting_merge", "waiting_approval")).toEqual(["done", "done", "on"]);
    expect(at("done", "completed")).toEqual(["done", "done", "done"]);
    expect(at("waiting_plan", "cancelled")).toEqual(["stuck", "next", "next"]);
    expect(["completed", "running", "retrying", "failed", "pending"].map((state) => workerStage({ state }))).toEqual(["done", "on", "on", "stuck", "next"]);
  });

  it("draws the model once and a conversation per agent, never more than the whole bar", () => {
    const shares = roomShares({ alone: { vram: 5, ram: 0 }, one_more: 1, holds: 10, agents: 2 });
    expect(shares).toEqual({ model: 0.4, agents: [0.1, 0.1], free: 0.4 });
    const full = roomShares({ alone: { vram: 12, ram: 0 }, one_more: 2, holds: 10, agents: 1 });
    expect(full && full.model + full.agents[0]! + full.free).toBeCloseTo(1);
    expect(roomShares({ alone: null, one_more: 0, holds: 0, agents: 1 })).toBeNull();
  });

  it("writes how long an agent worked", () => {
    expect([12, 60, 150, 3900].map(workTime)).toEqual(["12 s", "1 min", "3 min", "1 h 05"]);
  });
});
