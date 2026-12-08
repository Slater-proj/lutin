// The task centre (V2 UI-001): the missions, the scheduled tasks and the followed jobs seen together, as the routes give them. Pure functions
// (tested in task_centre.test.ts); a state is the word the server gave, never one guessed here.
import type { ScheduledTask } from "./tasks";

export interface MissionSummary {
  id: string;
  name: string;
  state: "running" | "paused" | "blocked" | "done" | "stopped" | "failed";
  conversation: string;
  turns: number;
  actions: number;
  hours: number;
  started_at: number;
  ended_at: number;
  report: string;
  question: string;
  message: string;
}

/** A mission that ended, however it ended: finished (`done`), stopped by the person (`stopped`) or cut short by its budget or an error (`failed`). */
export function missionEnded(mission: Pick<MissionSummary, "state">): boolean {
  return mission.state === "done" || mission.state === "stopped" || mission.state === "failed";
}

/** How long a mission has lasted, in seconds: until its end, or until `now` while it goes on; null when it has not started or the times are
 *  not coherent (a mission never invents a length). */
export function missionSeconds(mission: Pick<MissionSummary, "state" | "started_at" | "ended_at">, now: number): number | null {
  if (!mission.started_at) return null;
  const end = missionEnded(mission) ? mission.ended_at : now;
  return end && end >= mission.started_at ? end - mission.started_at : null;
}

/** What asks for a person: a mission that waits for an answer, a task whose last run failed or was interrupted. */
export function needsAttention(entry: { state: string } | { last_state: string }): boolean {
  if ("state" in entry) return entry.state === "blocked";
  return entry.last_state === "failed" || entry.last_state === "interrupted";
}

/** The run of a task that ended last (its history is newest first), for its length; null when it never ran. */
export function lastRun(task: Pick<ScheduledTask, "history">): ScheduledTask["history"][number] | null {
  return task.history[0] ?? null;
}

/** How soon to read the centre again: every 3 s while a mission or a task is at work (or a mission waits to be answered), every 30 s
 *  otherwise (a task starts at its time, by itself). */
export function centreDelay(missions: Pick<MissionSummary, "state">[], tasks: Pick<ScheduledTask, "running">[]): number {
  return missions.some((mission) => mission.state === "running") || tasks.some((task) => task.running) ? 3000 : 30000;
}

/** The counts of the summary line: what is at work now, what waits for a person. */
export function tally(missions: MissionSummary[], tasks: ScheduledTask[]): { working: number; waiting: number } {
  return {
    working: missions.filter((mission) => mission.state === "running").length + tasks.filter((task) => task.running).length,
    waiting: missions.filter(needsAttention).length + tasks.filter(needsAttention).length,
  };
}
