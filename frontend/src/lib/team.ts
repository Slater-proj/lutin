// Team mode as the routes give it (V2 UI-004, ADR 0028): a run, its phase, its workers, its budgets and what waits for the person. Pure functions
// (tested in team.test.ts); a phase and a state are the words the server gave, never one guessed here.

export interface TeamWorker {
  id: string;
  title: string;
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
  limits: { hours?: number; steps?: number; machines?: number };
  usage: { steps: number; hours: number };
  plan_card: { name: string; command: string; verdict: string }[];
  workers: TeamWorker[];
  checks: { name: string; ok: boolean; detail?: string }[];
  result: { diff?: { added: string[]; changed: string[]; deleted: string[]; conflicts: string[] } } | null;
  notices: string[];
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
