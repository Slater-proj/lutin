// « Prepare Lutin for me »: what the page draws from the answer of GET /setup/prepare. Pure functions (tested in prepare.test.ts).
import type { Choice } from "./guide";

export type PrepareState = "idle" | "running" | "done" | "failed" | "stopped";
export type StepId = "engine" | "fast" | "model" | "settings";

export interface PrepareStep {
  id: StepId;
  name: string;
  state: "waiting" | "running" | "done" | "failed";
  text: string;
  done: number;
  total: number;
}

export interface Plan {
  engine: { id: string; name: string; action: "none" | "start" | "install"; reason: string };
  model: Choice | null;
  fast: Choice | null;
  free_gb: number | null;
  blocker: "engine" | "offline" | "no_model" | "no_space" | null;
}

export interface Preparation {
  state: PrepareState;
  router: boolean;
  detected: boolean;
  steps: PrepareStep[];
  plan: Plan | null;
}

/** One line of the list: a step with what it is about, before it starts, while it runs and once it is done. */
export interface Row extends PrepareStep {
  /** The message key of the line under the name. */
  said: string;
  /** What it will download, in GB (0: nothing). */
  size_gb: number;
}

const missing = (choice: Choice | null): number => (choice && !choice.model.installed ? choice.model.size_gb : 0);

/** What the models of the plan weigh, those already here left out. The engine gives its own size in its own words. */
export function downloadSize(plan: Plan, both: boolean): number {
  return Math.round((missing(plan.model) + (both ? missing(plan.fast) : 0)) * 10) / 10;
}

/** The list to draw. While it runs the steps are the server's; before, they are those of the plan, and a failure stays on its line. */
export function rows(seen: Preparation, both: boolean): Row[] {
  const plan = seen.plan;
  if (!plan) return seen.steps.map((step) => ({ ...step, said: "prepare.said." + step.id, size_gb: 0 }));
  const line = (id: StepId, name: string, here: boolean, said: string, size_gb = 0): Row => {
    const kept = seen.steps.find((step) => step.id === id);
    const failed = kept?.state === "failed";
    return { id, name, state: failed ? "failed" : here ? "done" : "waiting", text: failed ? kept.text : "", done: 0, total: 0, said, size_gb };
  };
  const out = [line("engine", plan.engine.name, plan.engine.action === "none", "prepare.engine_" + plan.engine.action)];
  if (both && plan.fast) out.push(line("fast", plan.fast.model.name, plan.fast.model.installed, "prepare.said.fast", missing(plan.fast)));
  if (plan.model) out.push(line("model", plan.model.model.name, plan.model.model.installed, "prepare.said.model", missing(plan.model)));
  out.push(line("settings", "", false, "prepare.said.settings"));
  return out;
}
