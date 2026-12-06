import { describe, expect, it } from "vitest";
import { centreDelay, lastRun, missionEnded, missionSeconds, needsAttention, tally, type MissionSummary } from "./task_centre";
import type { ScheduledTask } from "./tasks";

const mission = (fields: Partial<MissionSummary>): MissionSummary => ({
  id: "m", name: "M", state: "running", conversation: "", turns: 0, actions: 0, hours: 8, started_at: 100, ended_at: 0, report: "", question: "", message: "", ...fields,
});
const task = (fields: Partial<ScheduledTask>): ScheduledTask => ({
  id: "t", name: "T", trigger: "weekly", cron: "", interval_minutes: 0, missed: "skip", retries: 0, retry_at: "", recipe: null, mission: "", request: "", time: "08:00", days: [], date: "", notify: "", project: "", active: true, next_run: "", running: false, last_run_at: "", last_state: "never", last_error: "", conversation: "", history: [], ...fields,
});

describe("missionSeconds", () => {
  it("counts up to now while it goes on and up to its end once done", () => {
    expect(missionSeconds(mission({}), 160)).toBe(60);
    expect(missionSeconds(mission({ state: "done", ended_at: 130 }), 999)).toBe(30);
  });
  it("a mission that ended, finished or not, stops counting at its end", () => {
    for (const state of ["done", "stopped", "failed"] as const) {
      expect(missionEnded(mission({ state }))).toBe(true);
      expect(missionSeconds(mission({ state, ended_at: 130 }), 999)).toBe(30);
    }
    for (const state of ["running", "paused", "blocked"] as const) expect(missionEnded(mission({ state }))).toBe(false);
  });
  it("never invents a length", () => {
    expect(missionSeconds(mission({ started_at: 0 }), 160)).toBeNull();
    expect(missionSeconds(mission({ state: "done", ended_at: 0 }), 160)).toBeNull();
    expect(missionSeconds(mission({ state: "done", ended_at: 50 }), 160)).toBeNull();
  });
});

describe("needsAttention", () => {
  it("is true for a mission that waits for an answer and a task that failed or was interrupted, not for the rest", () => {
    expect(needsAttention(mission({ state: "blocked" }))).toBe(true);
    expect(needsAttention(mission({ state: "paused" }))).toBe(false);
    expect(needsAttention(task({ last_state: "failed" }))).toBe(true);
    expect(needsAttention(task({ last_state: "interrupted" }))).toBe(true);
    expect(needsAttention(task({ last_state: "stopped" }))).toBe(false);
    expect(needsAttention(task({ last_state: "ok" }))).toBe(false);
  });
});

describe("lastRun", () => {
  it("is the newest run of the history, or nothing", () => {
    const newest = { at: "2026-12-05T08:00", state: "failed" as const, seconds: 12, error: "boom" };
    expect(lastRun(task({ history: [newest, { ...newest, at: "2026-12-04T08:00", state: "ok" }] }))).toEqual(newest);
    expect(lastRun(task({ history: [] }))).toBeNull();
  });
});

describe("centreDelay and tally", () => {
  it("reads often while something is at work and seldom otherwise", () => {
    expect(centreDelay([mission({})], [])).toBe(3000);
    expect(centreDelay([], [task({ running: true })])).toBe(3000);
    expect(centreDelay([mission({ state: "paused" })], [task({})])).toBe(30000);
  });
  it("counts what works and what waits", () => {
    const counted = tally([mission({}), mission({ state: "blocked" })], [task({ running: true }), task({ last_state: "failed" })]);
    expect(counted).toEqual({ working: 2, waiting: 2 });
  });
});
