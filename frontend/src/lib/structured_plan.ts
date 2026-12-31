// The structured plan of the progress sheet (V2 RUNTIME-006): goal, constraints, deliverables, criteria, budgets and steps with their marks, as
// GET /conversations/{id}/plan gives them (`structure`). Pure functions (tested in structured_plan.test.ts); a state is the word the server
// gave, and « everything ticked » is what a person or the model ticked, never a verdict.
import { editedSteps } from "./plan";

export type ItemState = "todo" | "doing" | "done" | "dropped";
export type Item = { index: number; text: string; state: ItemState };
export type Count = { done: number; total: number };
export type Structure = {
  goal: string;
  constraints: string[];
  budgets: string[];
  deliverables: Item[];
  criteria: Item[];
  steps: Item[];
  current_step: string;
  progress: { steps: Count; criteria: Count; deliverables: Count };
  all_checked: boolean;
};

/** The lines each part keeps at most (progress_sheet.MAX_LINES): the server refuses more, the form says so before. */
export const LIMITS = { goal: 3, constraints: 10, deliverables: 10, criteria: 10, budgets: 6, steps: 20 } as const;
export type Part = keyof typeof LIMITS;
export const PARTS = ["goal", "constraints", "steps", "criteria", "deliverables", "budgets"] as const satisfies readonly Part[];
export type Drafts = Record<Part, string>;

/** Whether there is anything to show: a sheet with no plan draws nothing (no empty card for a plain conversation). */
export function hasPlan(structure: Structure | null | undefined): structure is Structure {
  return !!structure && (!!structure.goal || structure.constraints.length + structure.budgets.length + structure.steps.length + structure.criteria.length + structure.deliverables.length > 0);
}

/** The lines of a part as a person edits them, one per line. */
export function textOf(structure: Structure, part: Part): string {
  if (part === "goal") return structure.goal;
  const value = structure[part];
  return (value as (string | Item)[]).map((line) => (typeof line === "string" ? line : line.text)).join("\n");
}

export function draftsOf(structure: Structure): Drafts {
  return Object.fromEntries(PARTS.map((part) => [part, textOf(structure, part)])) as Drafts;
}

/** The lines a draft holds, without their numbering. The goal is one text: its lines are joined back by the server. */
export function linesOf(text: string): string[] {
  return editedSteps(text);
}

/** The parts that were really changed, in the body the server takes (nothing for a part left as it was). */
export function changedParts(structure: Structure, drafts: Drafts): Partial<Record<Part, string[]>> {
  const changed: Partial<Record<Part, string[]>> = {};
  for (const part of PARTS) {
    const lines = linesOf(drafts[part]);
    if (lines.join("\n") !== linesOf(textOf(structure, part)).join("\n")) changed[part] = lines;
  }
  return changed;
}

/** The part that holds more lines than the sheet keeps, or null. */
export function tooLong(drafts: Drafts): Part | null {
  return PARTS.find((part) => linesOf(drafts[part]).length > LIMITS[part]) ?? null;
}

/** The state a tick moves a line to: done, or back to « todo » when it was done. */
export function ticked(state: ItemState): ItemState {
  return state === "done" ? "todo" : "done";
}

/** The sections of the plan that can be ticked, with their route name. */
export const CHECKABLE = ["steps", "criteria", "deliverables"] as const;
export type Checkable = (typeof CHECKABLE)[number];

/** The step the work is at: its place among those that were not dropped. Null when there is no step, or once all are done: nothing is left to follow. */
export function stepNow(structure: Structure): { at: number; of: number; done: number; text: string } | null {
  const steps = structure.steps.filter((step) => step.state !== "dropped");
  const done = steps.filter((step) => step.state === "done").length;
  const left = steps.filter((step) => step.state !== "done");
  const now = left.find((step) => step.state === "doing") ?? left.find((step) => step.text === structure.current_step) ?? left[0];
  return now ? { at: steps.indexOf(now) + 1, of: steps.length, done, text: now.text } : null;
}
