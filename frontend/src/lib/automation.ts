// The automation centre (V2 UI-007): the figures it puts together from the goals, the heartbeats and the scheduled tasks, and the body of a task
// repeated at an interval, by a cron rule or through a recipe (LEARNING-010). Pure functions (tested in automation.test.ts).
import type { ScheduledTask } from "./tasks";

export type Trigger = "interval" | "cron";
export type Parameter = { name: string; type: "string" | "integer" | "number" | "boolean" | "choice"; description: string; required: boolean; default?: unknown; choices?: string[] };
export type RecipeSummary = { name: string; title: string; version: number; parameters: Parameter[] };

/** The limits of the server (scheduled_tasks): minutes between two runs, retries of a failed run. */
export const INTERVAL_RANGE = { min: 5, max: 44640, start: 60 } as const;
export const RETRIES_MAX = 5;

export type Form = {
  name: string;
  request: string;
  trigger: Trigger;
  interval: number;
  cron: string;
  missed: "skip" | "once";
  retries: number;
  project: string;
  notify: string;
  recipe: string; // "" : a request is run, not a recipe
  values: Record<string, string | boolean>;
  autonomous: boolean;
};

/** Whether a cron rule has its five fields (minute, hour, day of the month, month, day of the week). The server reads the fields themselves. */
export function cronLooksRight(text: string): boolean {
  return text.trim().split(/\s+/).length === 5;
}

function whole(value: unknown, low: number, high: number): boolean {
  return typeof value === "number" && Number.isInteger(value) && value >= low && value <= high;
}

/** Whether the form can be sent: a name, the moment in range, a request or a recipe, and a work folder for a recipe (its mission runs in one). */
export function sendable(form: Form): boolean {
  const moment = form.trigger === "cron" ? cronLooksRight(form.cron) : whole(form.interval, INTERVAL_RANGE.min, INTERVAL_RANGE.max);
  const what = form.recipe ? form.project !== "" : form.request.trim() !== "";
  return form.name.trim() !== "" && moment && what && whole(form.retries, 0, RETRIES_MAX);
}

/** The values of a recipe as the server reads them: a field left empty is not sent, so that the default of the recipe applies. */
export function filledValues(parameters: Parameter[], values: Record<string, string | boolean>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const parameter of parameters) {
    const value = values[parameter.name];
    if (parameter.type === "boolean") out[parameter.name] = value === true;
    else if (typeof value === "string" && value !== "") out[parameter.name] = value;
  }
  return out;
}

/** The starting values of the fields of a recipe: its defaults, the first choice, false. */
export function startValues(parameters: Parameter[]): Record<string, string | boolean> {
  return Object.fromEntries(
    parameters.map((parameter) => [parameter.name, parameter.type === "boolean" ? parameter.default === true : parameter.default !== undefined ? String(parameter.default) : parameter.type === "choice" ? (parameter.choices?.[0] ?? "") : ""]),
  );
}

/** The body of POST /scheduled-tasks: the trigger and its moment (neither time nor days), what to do with the runs that fell while Lutin was off, the
 *  retries, and either the request or the recipe with its values. `approve` tells that the checks of the recipe were read and approved. */
export function scheduleBody(form: Form, parameters: Parameter[], approve: boolean): Record<string, unknown> {
  const body: Record<string, unknown> = { name: form.name.trim(), trigger: form.trigger };
  if (form.trigger === "cron") body.cron = form.cron.trim();
  else body.interval_minutes = form.interval;
  body.missed = form.missed;
  if (form.retries > 0) body.retries = form.retries;
  if (form.request.trim()) body.request = form.request.trim();
  if (form.project) body.project = form.project;
  if (form.notify) body.notify = form.notify;
  if (form.recipe) body.recipe = { name: form.recipe, values: filledValues(parameters, form.values), autonomous: form.autonomous, approve_checks: approve };
  return body;
}

/** The form of the timing edit (tasks tab) for a cron or interval task: what it has now; the other fields of the form are not changed there. */
export function timingForm(task: ScheduledTask): Form {
  const trigger: Trigger = task.trigger === "interval" ? "interval" : "cron";
  return {
    name: task.name, request: task.request, trigger, interval: task.interval_minutes || INTERVAL_RANGE.start, cron: task.cron,
    missed: task.missed, retries: task.retries, project: "", notify: "", recipe: "", values: {}, autonomous: false,
  };
}

/** Whether the timing edit can be sent: the same bounds as the creation. A recipe task may have no request (its mission is the work). */
export function timingSendable(form: Form, recipeTask: boolean): boolean {
  const moment = form.trigger === "cron" ? cronLooksRight(form.cron) : whole(form.interval, INTERVAL_RANGE.min, INTERVAL_RANGE.max);
  return form.name.trim() !== "" && moment && (recipeTask || form.request.trim() !== "") && whole(form.retries, 0, RETRIES_MAX);
}

/** The body of PATCH /scheduled-tasks/{id} for the timing edit: the name and request, the trigger with its moment, what to do with the missed runs and the retries
 *  (zero too, to remove them). Never the recipe (its checks were approved at creation: a recipe is changed by creating the task again) nor the work folder. */
export function timingBody(form: Form): Record<string, unknown> {
  const body: Record<string, unknown> = { name: form.name.trim(), trigger: form.trigger };
  if (form.trigger === "cron") body.cron = form.cron.trim();
  else body.interval_minutes = form.interval;
  body.missed = form.missed;
  body.retries = form.retries;
  body.request = form.request.trim();
  return body;
}

/** The scheduled tasks by what sets them off, and how many are on (not paused) or run a recipe. */
export function scheduleCounts(tasks: Pick<ScheduledTask, "trigger" | "active" | "recipe">[]): { total: number; active: number; automatic: number; recipes: number } {
  return {
    total: tasks.length,
    active: tasks.filter((task) => task.active).length,
    automatic: tasks.filter((task) => task.trigger !== "weekly").length,
    recipes: tasks.filter((task) => task.recipe !== null).length,
  };
}

/** The heartbeats that are on, out of all. */
export function beatCounts(beats: { enabled: boolean }[]): { total: number; on: number } {
  return { total: beats.length, on: beats.filter((beat) => beat.enabled).length };
}
