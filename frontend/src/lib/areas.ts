// The areas of Lutin (ADR 0052): the one list the rail, the bar of a phone and the palette read. An area is declared here with its address, its icon and
// its place; its screen is in App.svelte. Every address of 2.2 still leads to its place: MOVED says where a part went, and `canonical` rewrites it.
import type { IconName } from "../components/Icon.svelte";
import { fromLegacy } from "./address";

export interface Area {
  readonly id: string;
  readonly icon: IconName;
  /** The part of the rail: what one works in, what Lutin does by itself, what it runs on. A line separates them. */
  readonly group: "work" | "alone" | "machine";
  /** Always shown: what one comes for every day. The others are behind « More », on a phone as in the rail of a computer (there, Settings stays at the foot). */
  readonly primary: boolean;
}

export const AREAS = [
  { id: "chat", icon: "chat", group: "work", primary: true },
  { id: "projects", icon: "projects", group: "work", primary: true },
  { id: "creations", icon: "write", group: "work", primary: true },
  { id: "models", icon: "models", group: "machine", primary: true },
  { id: "map", icon: "map", group: "work", primary: false },
  { id: "memory", icon: "memory", group: "work", primary: false },
  { id: "agents", icon: "agents", group: "alone", primary: false },
  { id: "automations", icon: "automations", group: "alone", primary: false },
  { id: "machines", icon: "machines", group: "machine", primary: false },
  { id: "extensions", icon: "extensions", group: "machine", primary: false },
  { id: "journal", icon: "journal", group: "machine", primary: false },
  { id: "settings", icon: "settings", group: "machine", primary: false },
] as const satisfies readonly Area[];

export type AreaId = (typeof AREAS)[number]["id"];

const segments = (hash: string): string[] => hash.replace(/^#\/?/, "").split("/");

/** The area an address opens: `#/settings/safety` is Settings, what follows is for the screen. An unknown one opens the chat. */
export function areaOf(hash: string): AreaId {
  const name = segments(hash)[0];
  return AREAS.find((area) => area.id === name)?.id ?? "chat";
}

/** What names the page an address shows: another one starts at its top, the same one (a card of it named further in the address) stays where it is. */
export function pageOf(hash: string): string {
  const [area, part = "", which = ""] = segments(hash);
  return [area, part, ...(area === "projects" ? [which] : [])].join("/");
}

/** Where the parts of 2.2 are now. The rest of an address (`…/connectors/github`, `…/map/<project>`) is kept. */
const MOVED: Record<string, string> = {
  "projects/map": "map",
  "agents/tasks": "automations/tasks",
  "agents/automation": "automations/automation",
  "agents/store": "extensions/store",
  "agents/addons": "extensions/addons",
  "agents/connectors": "extensions/connectors",
  "models/machines": "machines/paired",
  // 3.0: what rules the machine and who reaches it left Settings for Machines
  "settings/health": "machines/health",
  "settings/machine": "machines/limits",
  "settings/devices": "machines/devices",
  "settings/api": "machines/api",
};

/** The present address of a part that moved, or null when the address is already the right one. */
export function canonical(hash: string): string | null {
  const [area, part, ...rest] = segments(hash);
  const target = Object.hasOwn(MOVED, area + "/" + part) ? MOVED[area + "/" + part] : null;
  return target === null ? null : "#/" + [target, ...rest].join("/");
}

/** Keeps the address canonical. To be called before anything else listens to it: the listeners of a target run in the order they were added, so every
 *  screen reads the rewritten address. */
export function keepCanonical(): void {
  const rewrite = (): void => {
    const target = canonical(location.hash);
    if (target) history.replaceState(history.state, "", target);
  };
  const legacy = fromLegacy(location.hash); // a bookmark of the page of before 1.0 (`/#conv=…`, `/#modeles`)
  if (legacy) history.replaceState(history.state, "", legacy);
  rewrite();
  addEventListener("hashchange", rewrite);
}
