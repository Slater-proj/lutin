// The one reading of GET /activity, shared by the banner at the top (ActivityBar.svelte) and the card of each model (ModelCard.svelte): both say the same
// thing at the same time. It reads slowly while nothing runs, quickly while something does, and at once after any action of the person: a download is
// seen the moment it starts (maintainer, 2026-12-25).
import { closeKey, nextDelay, sampled, speedOf, type ActivityItem, type Sample } from "./activity";
import { api } from "./api";

const SOON_MS = 300;
const LATER_MS = [1200, 2500]; // a download the server prepares for a moment before it starts it

/** `ended` counts what stopped running: a list of models reads itself again when it changes. */
export const activity = $state<{ items: ActivityItem[]; speeds: Record<string, number>; stopping: string[]; ended: number }>({ items: [], speeds: {}, stopping: [], ended: 0 });

let timer: ReturnType<typeof setTimeout> | undefined;
let watching = false;
let reading = false;
let again = false;
let samples: Record<string, Sample[]> = {};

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
      const answer = await api<{ items: ActivityItem[] }>("GET", "/activity");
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
    }
  }
  reading = false;
  if (watching) timer = setTimeout(() => void read(), again ? SOON_MS : nextDelay(activity.items));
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
