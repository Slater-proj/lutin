// What Lutin is downloading or installing, from GET /in-progress: the bar at the top of every screen follows it, so that a download is seen wherever the person is
// (an engine installing, a model coming down by Ollama or by the engine in use, the model that searches by meaning).

import { formatBytes } from "./format";
import { translate, type Language } from "./messages";

export interface ActivityItem {
  id: string;
  kind: "engine" | "model" | "comfyui" | "copy" | "conversation" | "program" | "connector" | "skill" | "lutin";
  name: string;
  action: string; // install, reinstall, update, uninstall, start, download, prepare, copy, remove
  state: "running" | "done" | "failed";
  text: string; // the last line of progress, or the result, or the error
  done: number;
  total: number;
  finished_at: number; // seconds since 1970 for what ended, 0 while it runs
  target: string; // the model as it was asked for (`owner/model@file`, `qwen3:8b`): its card shows the progress; "" when it is not a model
  stop: string; // the address a DELETE is sent to in order to stop it, "" when it cannot be stopped
}

/** What had been read at a moment: two of them give the speed. */
export interface Sample {
  at: number; // milliseconds
  done: number;
}

const SPEED_OVER_MS = 12_000;

/** The readings kept to know the speed: the last twelve seconds. A download that starts again from less forgets the ones of before. */
export function sampled(kept: readonly Sample[], at: number, done: number): Sample[] {
  const last = kept.at(-1);
  return [...(last && done < last.done ? [] : kept).filter((one) => at - one.at <= SPEED_OVER_MS), { at, done }];
}

/** Bytes per second over the readings kept, 0 while it is not known. */
export function speedOf(kept: readonly Sample[]): number {
  const first = kept[0];
  const last = kept.at(-1);
  return first && last && last.at - first.at >= 1000 ? ((last.done - first.done) * 1000) / (last.at - first.at) : 0;
}

/** « encore 8 min », or an empty text when nobody can tell. */
export function timeLeft(item: Pick<ActivityItem, "done" | "total">, speed: number, lang: Language): string {
  if (!(item.total > 0) || speed <= 0) return "";
  const minutes = (item.total - item.done) / speed / 60;
  if (minutes < 1) return translate(lang, "activity.left_soon");
  if (minutes < 60) return translate(lang, "activity.left_minutes", Math.ceil(minutes));
  return minutes < 48 * 60 ? translate(lang, "activity.left_hours", Math.floor(minutes / 60), Math.round(minutes % 60)) : "";
}

/** The line under the title: « 3,2 Go sur 14,8 Go · 45 Mo/s · encore 4 min », the same whatever the engine. A program that writes its own speed is
 * believed; what has no size says what it is doing. */
export function figures(item: ActivityItem, speed: number, lang: Language): string {
  if (!(item.total > 1_000_000) || item.text.includes("/s")) return item.text;
  const parts = [translate(lang, "activity.of", formatBytes(item.done, lang), formatBytes(item.total, lang))];
  if (speed > 0) parts.push(translate(lang, "activity.speed", formatBytes(speed, lang).replace(/^(\d{2,})[.,]\d+/, "$1")));
  parts.push(timeLeft(item, speed, lang));
  return parts.filter(Boolean).join(" · ");
}

/** Where what is being made will be found. */
export function placeOf(item: Pick<ActivityItem, "kind" | "action" | "target">): string {
  if (item.kind === "engine" && !item.target) return "#/models/engines";
  const places: Record<ActivityItem["kind"], string> = {
    engine: "#/models/installed",
    model: "#/models/installed",
    comfyui: "#/extensions/addons",
    copy: "#/settings/data",
    conversation: "#/chat",
    program: "#/settings/tools",
    connector: "#/extensions/connectors",
    skill: "#/extensions/skills",
    lutin: "#/settings/general/version",
  };
  return places[item.kind];
}

/** What is coming down for this model, whichever of its precisions was chosen: `owner/model` finds `owner/model@Q4.gguf`, `qwen3:8b` finds `qwen3:8b-q8_0`. */
export function comingFor(items: readonly ActivityItem[], ...names: string[]): ActivityItem | null {
  const wanted = names.filter(Boolean);
  return (
    items.find((item) => {
      if (item.state !== "running" || !item.target) return false;
      const repository = item.target.split("@")[0]!;
      return wanted.some((name) => item.target === name || repository === name || (name.includes(":") && item.target.startsWith(name + "-")));
    }) ?? null
  );
}

/** How far a task is, from 0 to 1; null when it does not know its size (the bar then only moves, it does not claim a figure). */
export function fraction(item: Pick<ActivityItem, "done" | "total">): number | null {
  if (!(item.total > 0)) return null;
  return Math.min(1, Math.max(0, item.done / item.total));
}

/** « 21 % », or an empty text when the size is not known. */
export function percent(item: Pick<ActivityItem, "done" | "total">, lang: Language): string {
  const part = fraction(item);
  return part === null ? "" : translate(lang, "percent", Math.round(part * 100));
}

/** The tasks to show: the ones that run, then what ended and was not closed by the person (an error stays until it is closed, a success goes by itself on the server). */
export function visible(items: ActivityItem[], closed: ReadonlySet<string>): ActivityItem[] {
  const key = (item: ActivityItem): string => item.id + "@" + item.finished_at;
  return items.filter((item) => item.state === "running" || !closed.has(key(item))).sort((first, second) => Number(second.state === "running") - Number(first.state === "running"));
}

export function closeKey(item: ActivityItem): string {
  return item.id + "@" + item.finished_at;
}

/** How soon to ask again: quickly while something runs, slowly otherwise (the answer is cheap, but nothing needs a second-by-second watch when nothing happens). */
export function nextDelay(items: ActivityItem[]): number {
  return items.some((item) => item.state === "running") ? 1500 : items.length ? 4000 : 3000;
}
