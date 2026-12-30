// The one reading of GET /in-progress, shared by the banner at the top (ActivityBar.svelte) and the card of each model (ModelCard.svelte): both say the same
// thing at the same time. It reads slowly while nothing runs, quickly while something does, and at once after any action of the person: a download is
// seen the moment it starts (maintainer, 2026-12-25). It never goes quiet: a reading without an answer is given up, and when something in the browser
// keeps cutting it while Lutin answers elsewhere (a blocker), `cut` makes the banner say so.
import { closeKey, nextDelay, sampled, speedOf, type ActivityItem, type Sample } from "./activity";
import { api } from "./api";

const SOON_MS = 300;
const ANSWER_MS = 10_000; // longer than any honest answer: without it, one that never comes would end the watch
const CUT_AFTER = 3;
const REST_MS = 60_000; // the longest wait between two readings that fail: each one is a red line in the console of the browser
const LATER_MS = [1200, 2500]; // a download the server prepares for a moment before it starts it

/** `ended` counts what stopped running: a list of models reads itself again when it changes. */
export const activity = $state<{ items: ActivityItem[]; speeds: Record<string, number>; stopping: string[]; ended: number; cut: boolean }>({ items: [], speeds: {}, stopping: [], ended: 0, cut: false });

let timer: ReturnType<typeof setTimeout> | undefined;
let watching = false;
let reading = false;
let again = false;
let missed = 0;
let samples: Record<string, Sample[]> = {};

function answered<T>(asked: Promise<T>): Promise<T> {
  let limit: ReturnType<typeof setTimeout>;
  return Promise.race([asked, new Promise<never>((_, refuse) => (limit = setTimeout(() => refuse(new Error("no answer")), ANSWER_MS)))]).finally(() => clearTimeout(limit));
}

/** Several readings in a row failed: Lutin is stopped, or something cuts this one address. The state of Lutin itself tells which. */
async function missing(): Promise<void> {
  missed += 1;
  if (missed < CUT_AFTER) return;
  activity.cut = await answered(api("GET", "/status")).then(() => true, () => false);
}

async function read(): Promise<void> {
  clearTimeout(timer);
  if (reading) {
    again = true;
    return;
  }
  reading = true;
  again = false;
  if (!document.hidden) {
    try {
      const answer = await answered(api<{ items: ActivityItem[] }>("GET", "/in-progress"));
      missed = 0;
      activity.cut = false;
      const at = Date.now();
      const running = answer.items.filter((item) => item.state === "running");
      const before = activity.items.filter((item) => item.state === "running").map((item) => item.id);
      const over = activity.items.filter((item) => item.state !== "running").map(closeKey);
      samples = Object.fromEntries(running.map((item) => [item.id, sampled(samples[item.id] ?? [], at, item.done)]));
      activity.speeds = Object.fromEntries(running.map((item) => [item.id, speedOf(samples[item.id] ?? [])]));
      activity.stopping = activity.stopping.filter((id) => running.some((item) => item.id === id));
      activity.items = answer.items;
      // What ran a moment ago and does not any more, or was over before it was ever seen running: the models and the engines have changed, the rest of
      // the page reads them again.
      if (before.some((id) => !running.some((item) => item.id === id)) || answer.items.some((item) => item.state !== "running" && !over.includes(closeKey(item)))) {
        activity.ended += 1;
        dispatchEvent(new Event("lutin-status"));
      }
    } catch {
      // The server does not answer for an instant (a restart): what was shown is kept, and it is asked again.
      await missing();
    }
  }
  reading = false;
  if (watching) timer = setTimeout(() => void read(), again ? SOON_MS : missed > CUT_AFTER ? Math.min(REST_MS, nextDelay(activity.items) * 2 ** (missed - CUT_AFTER)) : nextDelay(activity.items));
}

let later: ReturnType<typeof setTimeout>[] = [];

function soon(): void {
  clearTimeout(timer);
  timer = setTimeout(() => void read(), SOON_MS);
  later.forEach(clearTimeout);
  later = LATER_MS.map((wait) => setTimeout(() => void read(), wait));
}

/** Follows the activity as long as the shell is there. Returns what ends it. */
export function watchActivity(): () => void {
  watching = true;
  addEventListener("lutin-acted", soon);
  document.addEventListener("visibilitychange", soon);
  void read();
  return () => {
    watching = false;
    clearTimeout(timer);
    later.forEach(clearTimeout);
    removeEventListener("lutin-acted", soon);
    document.removeEventListener("visibilitychange", soon);
  };
}

/** Stops a download or an installation: what is already there is kept by the server. */
export async function stopActivity(item: ActivityItem): Promise<void> {
  if (!item.stop || activity.stopping.includes(item.id)) return;
  activity.stopping = [...activity.stopping, item.id];
  try {
    await api("DELETE", item.stop);
  } catch {
    activity.stopping = activity.stopping.filter((id) => id !== item.id); // it had just ended, or the server refused: the next reading says which
  }
}
