import { describe, expect, it } from "vitest";
import { beatCounts, cronLooksRight, filledValues, scheduleBody, scheduleCounts, sendable, startValues, timingBody, timingForm, timingSendable, type Form, type Parameter } from "./automation";
import type { ScheduledTask } from "./tasks";

const form = (extra: Partial<Form> = {}): Form => ({ name: " Digest ", request: " Summarise the news ", trigger: "interval", interval: 60, cron: "30 8 * * 1-5", missed: "skip", retries: 0, project: "", notify: "", recipe: "", values: {}, autonomous: false, ...extra });
const parameters: Parameter[] = [
  { name: "module", type: "string", description: "", required: true },
  { name: "strict", type: "boolean", description: "", required: false, default: true },
  { name: "mode", type: "choice", description: "", required: false, choices: ["fast", "slow"] },
  { name: "count", type: "integer", description: "", required: false, default: 3 },
];

describe("cronLooksRight", () => {
  it("wants five fields", () => {
    expect(cronLooksRight("30 8 * * 1-5")).toBe(true);
    expect(cronLooksRight("  */10   *  * * * ")).toBe(true);
    expect(cronLooksRight("30 8 * *")).toBe(false);
    expect(cronLooksRight("")).toBe(false);
  });
});

describe("sendable", () => {
  it("needs a name, a moment in range and a request", () => {
    expect(sendable(form())).toBe(true);
    expect(sendable(form({ name: " " }))).toBe(false);
    expect(sendable(form({ request: "" }))).toBe(false);
    expect(sendable(form({ interval: 4 }))).toBe(false);
    expect(sendable(form({ interval: 44641 }))).toBe(false);
    expect(sendable(form({ trigger: "cron", cron: "1 2 3" }))).toBe(false);
    expect(sendable(form({ trigger: "cron" }))).toBe(true);
    expect(sendable(form({ retries: 6 }))).toBe(false);
  });
  it("lets a recipe go without a request but not without a work folder", () => {
    expect(sendable(form({ request: "", recipe: "fix-tests" }))).toBe(false);
    expect(sendable(form({ request: "", recipe: "fix-tests", project: "p1" }))).toBe(true);
  });
});

describe("scheduleBody", () => {
  it("sends the interval without time nor days", () => {
    expect(scheduleBody(form(), [], false)).toEqual({ name: "Digest", trigger: "interval", interval_minutes: 60, missed: "skip", request: "Summarise the news" });
  });
  it("sends the cron rule, the retries, the folder and the channel", () => {
    expect(scheduleBody(form({ trigger: "cron", retries: 2, missed: "once", project: "p1", notify: "tg" }), [], false)).toEqual({ name: "Digest", trigger: "cron", cron: "30 8 * * 1-5", missed: "once", retries: 2, request: "Summarise the news", project: "p1", notify: "tg" });
  });
  it("sends a recipe with its values and the approval of its checks only when given", () => {
    const body = scheduleBody(form({ request: "", recipe: "fix-tests", project: "p1", values: { module: "api", strict: true, mode: "", count: "5" }, autonomous: true }), parameters, true);
    expect(body.recipe).toEqual({ name: "fix-tests", values: { module: "api", strict: true, count: "5" }, autonomous: true, approve_checks: true });
    expect(body).not.toHaveProperty("request");
    expect((scheduleBody(form({ recipe: "r", project: "p1" }), [], false).recipe as { approve_checks: boolean }).approve_checks).toBe(false);
  });
});

describe("recipe values", () => {
  it("starts from the defaults, the first choice and false", () => {
    expect(startValues(parameters)).toEqual({ module: "", strict: true, mode: "fast", count: "3" });
  });
  it("leaves an empty field out, and keeps a boolean as a boolean", () => {
    expect(filledValues(parameters, { module: "", strict: false, mode: "slow", count: "" })).toEqual({ strict: false, mode: "slow" });
  });
});

describe("counts", () => {
  it("counts the scheduled tasks that are on, automatic and run a recipe", () => {
    const tasks = [
      { trigger: "weekly" as const, active: true, recipe: null },
      { trigger: "cron" as const, active: false, recipe: null },
      { trigger: "interval" as const, active: true, recipe: { name: "r", version: 1, autonomous: false } },
    ];
    expect(scheduleCounts(tasks)).toEqual({ total: 3, active: 2, automatic: 2, recipes: 1 });
  });
  it("counts the heartbeats that are on", () => {
    expect(beatCounts([{ enabled: true }, { enabled: false }])).toEqual({ total: 2, on: 1 });
  });
});

const stored = (extra: Partial<ScheduledTask> = {}): ScheduledTask => ({ id: "t1", name: "Digest", request: "Summarise", time: "", days: [], date: "", notify: "", trigger: "cron", cron: "30 8 * * 1-5", interval_minutes: 0, missed: "once", retries: 2, retry_at: "", recipe: null, mission: "", project: "", active: true, next_run: "", running: false, last_run_at: "", last_state: "never", last_error: "", conversation: "", history: [], ...extra });

describe("editing the timing of a task", () => {
  it("starts from what the task has, with the start interval when it had none", () => {
    expect(timingForm(stored())).toMatchObject({ trigger: "cron", cron: "30 8 * * 1-5", interval: 60, missed: "once", retries: 2, request: "Summarise" });
    expect(timingForm(stored({ trigger: "interval", cron: "", interval_minutes: 90 }))).toMatchObject({ trigger: "interval", interval: 90, cron: "" });
  });

  it("sends only the moment of the chosen trigger, the policy, the retries (zero too) and the request", () => {
    expect(timingBody(timingForm(stored({ retries: 0 })))).toEqual({ name: "Digest", trigger: "cron", cron: "30 8 * * 1-5", missed: "once", retries: 0, request: "Summarise" });
    expect(timingBody({ ...timingForm(stored()), trigger: "interval", interval: 15 })).toEqual({ name: "Digest", trigger: "interval", interval_minutes: 15, missed: "once", retries: 2, request: "Summarise" });
  });

  it("never sends the recipe: it is changed by creating the task again", () => {
    const body = timingBody(timingForm(stored({ recipe: { name: "notes", version: 1, autonomous: true } })));
    expect(body).not.toHaveProperty("recipe");
    expect(body).not.toHaveProperty("project");
  });

  it("is sendable with the same bounds as the creation; a recipe task may have no request", () => {
    expect(timingSendable(timingForm(stored()), false)).toBe(true);
    expect(timingSendable({ ...timingForm(stored()), cron: "1 2" }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), trigger: "interval", interval: 4 }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), trigger: "interval", interval: 44641 }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), trigger: "interval", interval: 44640 }, false)).toBe(true);
    expect(timingSendable({ ...timingForm(stored()), retries: 6 }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), name: " " }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), request: "" }, false)).toBe(false);
    expect(timingSendable({ ...timingForm(stored()), request: "" }, true)).toBe(true);
  });
});
