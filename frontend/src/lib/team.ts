// Team mode as the routes give it (V2 UI-004, ADR 0028): a run, its phase, its workers, its budgets and what waits for the person. Pure functions
// (tested in team.test.ts); a phase and a state are the words the server gave, never one guessed here.

export interface TeamWorker {
  id: string;
  title: string;
  brief: string;
  profile: string;
  profile_name: string;
  model: string;
  /** the program of another maker that does the work, "" for an agent of Lutin */
  program: string;
  /** dollars that program spent online */
  spent: number;
  /** the agent it helps, "" for an agent of the plan */
  helps: string;
  paused: boolean;
  waits_for_helpers: boolean;
  /** its work waits for the person to read it */
  to_review: { files: string[]; held: string[] } | null;
  report: string;
  doing: string;
  log: string[];
  conversation: string;
  workspace: string;
  seconds: number;
  tokens_written: number;
  context_tokens: number;
  tools: Record<string, number>;
  write_set: string[];
  depends_on: string[];
  state: string;
  attempts: number;
  steps: number;
  machine: string;
  merged: string[];
  held: Record<string, string>;
  error: string;
}

export interface TeamRun {
  id: string;
  title: string;
  goal: string;
  state: string;
  reason: string;
  phase: string;
  question: string;
  /** a worker waits for the person's reply; the question is `reason` */
  asks: boolean;
  /** something of the result already reached the project */
  project_changed: boolean;
  limits: { hours?: number; steps?: number; machines?: number; agents?: number; helpers?: number };
  usage: { steps: number; hours: number };
  plan: TeamPlan;
  /** the person paused the whole team */
  on_hold: boolean;
  /** why the agents that could start wait, "" when nothing holds them */
  waiting_for_room: string;
  plan_card: { name: string; command: string; verdict: string }[];
  workers: TeamWorker[];
  checks: { name: string; ok: boolean; detail?: string }[];
  result: { diff?: { added: string[]; changed: string[]; deleted: string[]; conflicts: string[] } } | null;
  notices: string[];
  /** the workspace that holds the result of the team */
  integration: string;
}

export interface PlanWorker {
  id: string;
  title: string;
  brief: string;
  profile: string;
  write_set: string[];
  depends_on: string[];
  [other: string]: unknown;
}

export interface TeamPlan {
  goal?: string;
  workers?: PlanWorker[];
  [other: string]: unknown;
}

export interface Profile {
  id: string;
  name: string;
  instructions: string;
  model: string;
  tools: string[];
  steps: number;
  criteria: string;
  /** a coding program of another maker does the work (`external_agents`), "" for an agent of Lutin */
  program: string;
  /** dollars one run of that program may spend online */
  budget: number;
  builtin: boolean;
  changed: boolean;
}

/** A coding program of another maker (GET /agent-programs), installed by the person or not. */
export interface AgentProgram {
  id: string;
  name: string;
  page: string;
  installed: boolean;
  version: string;
  key: boolean; // the key of a provider it can use is there
  provider: string; // "" when it can use several
  local: boolean; // it may use a model of this machine
  models: string[];
}

/** What stands between a program and its first agent: nothing, the program itself, or the key it needs. */
export function missing(program: AgentProgram): "" | "program" | "key" {
  if (!program.installed) return "program";
  return program.key || program.local ? "" : "key";
}

/** Does this agent send the copy of the project to a provider? */
export const goesOnline = (profile: Pick<Profile, "program" | "model">): boolean => profile.program !== "" && (profile.program !== "aider" || profile.model !== "");

/** The plan of one agent that does the whole work, without a planner. */
export function planOfOne(goal: string, title: string, profile: string, checks: { name: string }[]): TeamPlan {
  return { goal, checks, workers: [{ id: "w1", title, brief: goal, profile, write_set: ["."], depends_on: [], checks: checks.map((check) => check.name) }] };
}

/** How many agents this machine holds at once, and why (GET /team-room). Sizes in bytes. */
export interface TeamRoom {
  agents: number;
  wanted: number;
  why: "asked" | "elsewhere" | "engine" | "memory" | "unknown";
  text: string;
  model: string;
  context: number;
  one_more: number;
  alone: { vram: number; ram: number } | null;
  holds: number;
}

/** The phases at which the person is asked for something: the plan to approve, the result to merge, a question, a budget that blocked the run. */
export function needsPerson(run: Pick<TeamRun, "phase" | "state" | "question">): boolean {
  return run.phase === "waiting_plan" || run.phase === "waiting_merge" || run.question !== "" || run.state === "blocked";
}

/** Whether the run is moving by itself (the page then reads it again soon). */
export function atWork(run: Pick<TeamRun, "phase" | "state">): boolean {
  return run.state === "running" && ["planning", "working", "judging", "merging"].includes(run.phase);
}

/** How soon to read the runs again: every 3 s while one is at work, every 30 s otherwise. */
export function teamDelay(runs: Pick<TeamRun, "phase" | "state">[]): number {
  return runs.some(atWork) ? 3000 : 30000;
}

/** Part of a budget already used, from 0 to 100 (a limit of 0 or none is « no limit »: 0). */
export function share(used: number, limit: number | undefined): number {
  if (!limit || limit <= 0) return 0;
  return Math.min(100, Math.round((used / limit) * 100));
}

/** The files of the result that wait for the merge, with how each one changes: added, changed or deleted. */
export function mergeLines(run: Pick<TeamRun, "result">): { path: string; how: "added" | "changed" | "deleted" }[] {
  const diff = run.result?.diff;
  if (!diff) return [];
  return [
    ...diff.added.map((path) => ({ path, how: "added" as const })),
    ...diff.changed.map((path) => ({ path, how: "changed" as const })),
    ...diff.deleted.map((path) => ({ path, how: "deleted" as const })),
  ];
}

/** The files a worker produced that were held back (outside its scope, protected), as « path: why ». */
export function heldLines(worker: Pick<TeamWorker, "held">): string[] {
  return Object.entries(worker.held).map(([path, why]) => `${path}: ${why}`);
}

/** A worker that a person may try again or drop: the one that failed. */
export function canRetry(worker: Pick<TeamWorker, "state">): boolean {
  return worker.state === "failed";
}

/** The check a person typed as « name: command » (one per line), for the start form; a line without a colon or an empty side is ignored. */
export function parseChecks(text: string): { name: string; command: string }[] {
  return text
    .split("\n")
    .map((line) => {
      const cut = line.indexOf(":");
      return cut < 1 ? null : { name: line.slice(0, cut).trim(), command: line.slice(cut + 1).trim() };
    })
    .filter((check): check is { name: string; command: string } => check !== null && check.name !== "" && check.command !== "");
}

/** The agents of the plan by step: those that wait for nobody, then those that wait for them, and so on. Agents of a same step may work together. */
export function steps<T extends { id: string; depends_on: string[] }>(workers: readonly T[]): T[][] {
  const placed = new Set<string>();
  const out: T[][] = [];
  let left = [...workers];
  while (left.length > 0) {
    const ready = left.filter((worker) => worker.depends_on.every((id) => placed.has(id) || !workers.some((other) => other.id === id)));
    const step = ready.length > 0 ? ready : left; // a loop never comes from the server; if it did, everything is shown
    out.push(step);
    for (const worker of step) placed.add(worker.id);
    left = left.filter((worker) => !step.includes(worker));
  }
  return out;
}

/** Where a stage of the run stands: over, at work, or still to come. */
export type Stage = "done" | "on" | "next" | "stuck";

export function workerStage(worker: Pick<TeamWorker, "state">): Stage {
  if (worker.state === "completed") return "done";
  if (worker.state === "failed" || worker.state === "cancelled" || worker.state === "blocked") return "stuck";
  return worker.state === "running" || worker.state === "retrying" ? "on" : "next";
}

export function phaseStage(run: Pick<TeamRun, "phase" | "state">, stage: "plan" | "checks" | "you"): Stage {
  const order = ["planning", "waiting_plan", "working", "judging", "waiting_merge", "merging", "done"];
  const at = order.indexOf(run.phase);
  const stopped = run.state === "cancelled" || run.state === "failed";
  if (stage === "plan") return at > 1 ? "done" : stopped ? "stuck" : "on";
  if (stage === "checks") return at > 3 ? "done" : run.phase === "judging" ? (run.state === "blocked" ? "stuck" : "on") : "next";
  return run.phase === "done" ? "done" : at >= 4 && !stopped ? "on" : "next";
}

/** The parts of the bar of a team, in shares of what the machine can give (0 to 1): the model once, a conversation per agent, what is left. */
export function roomShares(room: Pick<TeamRoom, "alone" | "one_more" | "holds" | "agents">): { model: number; agents: number[]; free: number } | null {
  if (!room.alone || room.holds <= 0) return null;
  const model = Math.max(0, room.alone.vram + room.alone.ram - room.one_more);
  const used = model + room.one_more * room.agents;
  const whole = Math.max(room.holds, used);
  return { model: model / whole, agents: Array.from({ length: room.agents }, () => room.one_more / whole), free: (whole - used) / whole };
}

/** « 2 min », « 1 h 05 »: how long an agent worked. */
export function workTime(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}
