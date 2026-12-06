// The heartbeat of a conversation (V2 RUNTIME-021): a periodic check inside the conversation, only when it is idle, off until a person turns it
// on. Pure functions (tested in heartbeats.test.ts); the words for a state and an outcome are the ones the server gave.

export type Outcome = "ok" | "attention" | "yielded" | "timeout" | "error" | "conversation_missing";
export type Tick = { time: string; outcome: Outcome; missed: number; text?: string };
export type Heartbeat = {
  id: string;
  conversation: string;
  title: string;
  enabled: boolean;
  state: "paused" | "pending" | "running";
  every_minutes: number;
  idle_minutes: number;
  checklist: string;
  next_tick: string;
  last_tick: string;
  last_outcome: Outcome | "";
  runs: number;
  history: Tick[];
};

/** The limits of the server (heartbeats.py). */
export const EVERY_RANGE = { min: 5, max: 1440, start: 30 } as const;
export const IDLE_RANGE = { min: 1, max: 1440, start: 10 } as const;
export const CHECKLIST_MAX = 2000;

/** The heartbeat of a conversation (there is at most one), or null. */
export function ofConversation(beats: Heartbeat[], conversation: string): Heartbeat | null {
  return beats.find((beat) => beat.conversation === conversation) ?? null;
}

function whole(value: unknown, range: { min: number; max: number }): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= range.min && value <= range.max;
}

export type Form = { every: number; idle: number; checklist: string };

/** Whether the form can be sent: a period and an idle delay in range, a checklist not longer than the server keeps (it may be empty: the
 *  server then writes its default one). */
export function valid(form: Form): boolean {
  return whole(form.every, EVERY_RANGE) && whole(form.idle, IDLE_RANGE) && form.checklist.length <= CHECKLIST_MAX;
}

/** The body of the creation: always off, a person turns it on afterwards. An empty checklist is not sent. */
export function creationBody(conversation: string, form: Form): Record<string, unknown> {
  const body: Record<string, unknown> = { conversation, every_minutes: form.every, idle_minutes: form.idle, enabled: false };
  if (form.checklist.trim()) body.checklist = form.checklist.trim();
  return body;
}

/** The body of a change: only what differs from the heartbeat (changing the period arms the next tick a full period away: nothing is sent for
 *  nothing). An emptied checklist is left as it is. */
export function changeBody(beat: Pick<Heartbeat, "every_minutes" | "idle_minutes" | "checklist">, form: Form): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (form.every !== beat.every_minutes) body.every_minutes = form.every;
  if (form.idle !== beat.idle_minutes) body.idle_minutes = form.idle;
  if (form.checklist.trim() && form.checklist.trim() !== beat.checklist) body.checklist = form.checklist.trim();
  return body;
}

/** The form as it starts for a heartbeat. */
export function formOf(beat: Pick<Heartbeat, "every_minutes" | "idle_minutes" | "checklist">): Form {
  return { every: beat.every_minutes, idle: beat.idle_minutes, checklist: beat.checklist };
}

/** How many ticks missed while Lutin was busy or off a history line stands for (they are folded into one, never made up). */
export function missedOf(tick: Pick<Tick, "missed">): number {
  return Math.max(0, Math.trunc(tick.missed || 0));
}

/** Whether the last tick asks for a person. */
export function needsAttention(beat: Pick<Heartbeat, "last_outcome">): boolean {
  return beat.last_outcome === "attention" || beat.last_outcome === "error" || beat.last_outcome === "conversation_missing";
}
