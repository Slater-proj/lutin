// The goals page (V2 RUNTIME-014): persistent goals judged at every cycle, as GET /goals gives them. Pure functions (tested in goals.test.ts);
// a state and a verdict are the words the server gave, never ones guessed here. The actions offered follow the transition table of the server
// (the server still refuses what the table does not allow, and says so).
import { firstCharacters } from "./format";
import { editedSteps } from "./plan";

export type Verdict = "" | "DONE" | "CONTINUE" | "BLOCKED" | "WAIT" | "NEEDS_REVIEW" | "ACCEPTED";
export type JournalEntry = { cycle: number; verdict: Verdict; reason: string; time: string; claimed?: string };
export type Goal = {
  id: string;
  title: string;
  goal: string;
  criteria: string[];
  state: string;
  reason: string;
  budget: { hours?: number; cycles?: number };
  autonomous: boolean;
  cycles: number;
  hours_worked: number;
  verdict: Verdict;
  question: string;
  hint: string;
  wait_until: string;
  journal: JournalEntry[];
  evidence: number;
  conversation: string;
  parent: string;
};
export type GoalAction = "pause" | "continue" | "accept" | "cancel" | "delete";

/** The limits of the server (goals.py): criteria, their length, the hours and the cycles. */
export const CRITERIA_MAX = 10;
export const CRITERION_MAX = 300;
export const HOURS_RANGE = { min: 1, max: 72, start: 8 } as const;
export const CYCLES_RANGE = { min: 1, max: 200, start: 30 } as const;

const WORKING = ["pending", "planning", "running", "waiting_dependency", "retrying"];

/** The actions that make sense in a state: pause what is at work, continue (with more budget if wanted) what stopped or waits for an
 *  approval nobody gave, accept what waits for a person, cancel anything not finished, delete what is over (with its sub-goals and history). */
export function actionsFor(state: string): GoalAction[] {
  const out: GoalAction[] = [];
  if (WORKING.includes(state)) out.push("pause");
  if (["paused", "blocked", "failed", "waiting_approval"].includes(state)) out.push("continue");
  if (["paused", "blocked", "waiting_approval"].includes(state)) out.push("accept");
  if (!["completed", "cancelled"].includes(state)) out.push("cancel");
  if (["completed", "cancelled", "failed"].includes(state)) out.push("delete");
  return out;
}

/** What asks for a person: the judge wants a review, or the goal is blocked or asks a question. */
export function needsPerson(goal: Pick<Goal, "state" | "verdict" | "question">): boolean {
  return goal.state === "blocked" || goal.verdict === "NEEDS_REVIEW" || (goal.question !== "" && goal.state !== "completed" && goal.state !== "cancelled");
}

/** The criteria a person typed, one per line, as the server takes them (numbering dropped, each cut at the length the server allows). */
export function criteriaOf(text: string): string[] {
  return editedSteps(text).map((line) => firstCharacters(line, CRITERION_MAX));
}

/** Whether a value is a whole number in the range (the inputs give numbers or strings). */
export function inRange(value: unknown, range: { min: number; max: number }): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= range.min && value <= range.max;
}

type Form = { title: string; goal: string; criteria: string; project: string; hours: number; cycles: number; autonomous: boolean };

/** The body of the creation: the fields the form holds, the project and the budget as the server reads them. */
export function creationBody(form: Form): Record<string, unknown> {
  return { title: form.title.trim(), goal: form.goal.trim(), criteria: criteriaOf(form.criteria), project: form.project, hours: form.hours, cycles: form.cycles, autonomous: form.autonomous };
}

/** Whether the form can be sent: an objective, 1 to 10 criteria, a folder, a budget in range. A goal without criteria could never be proved done. */
export function creatable(form: Form): boolean {
  const criteria = criteriaOf(form.criteria);
  return form.goal.trim() !== "" && criteria.length >= 1 && criteria.length <= CRITERIA_MAX && form.project !== "" && inRange(form.hours, HOURS_RANGE) && inRange(form.cycles, CYCLES_RANGE);
}

/** The body of « continue »: the note and the extra budget, only what was filled (an empty field is not sent). */
export function continueBody(form: { note: string; hours: number | null; cycles: number | null }): Record<string, unknown> {
  const body: Record<string, unknown> = { action: "continue" };
  if (form.note.trim()) body.note = form.note.trim();
  if (form.hours) body.add_hours = form.hours;
  if (form.cycles) body.add_cycles = form.cycles;
  return body;
}

/** How soon to read the goals again: every 3 s while one is at work, every 15 s otherwise. */
export function goalsDelay(goals: Pick<Goal, "state">[]): number {
  return goals.some((goal) => goal.state === "running" || goal.state === "planning") ? 3000 : 15000;
}
