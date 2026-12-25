// The Ctrl+K palette (2.2 step 6.4, plan §3.8 point 4): one box to reach a screen, a conversation, a project, a model or an
// action. What is typed is matched without accents or case, every word needed; what starts the label comes first. Pure
// functions (tested in palette.test.ts); components/Palette.svelte reads the lists and does what an entry says.
import type { IconName } from "../components/Icon.svelte";
import { AREAS, areaOf } from "./areas";

/** The icon of an entry: that of its area for a screen and all its parts, that of the thing for the others. */
export function iconOf(entry: Pick<PaletteEntry, "kind" | "target" | "icon">): IconName {
  if (entry.icon) return entry.icon;
  if (entry.kind === "area" || entry.kind === "section") return AREAS.find((area) => area.id === areaOf(entry.target))!.icon;
  if (entry.kind === "conversation") return "chat";
  if (entry.kind === "project") return "projects";
  if (entry.kind === "model") return "models";
  const [action, value] = entry.target.split(":");
  if (action === "theme") return value as "light" | "dark" | "system";
  return action === "queue" ? "waiting" : action === "motion" ? (value === "none" ? "pause" : "play") : "plus";
}

export type EntryKind = "action" | "area" | "section" | "conversation" | "project" | "model";

export interface PaletteEntry {
  kind: EntryKind;
  label: string;
  group: string;
  /** Where the entry leads (`#/…`), or the action it runs (`ask:style`, `theme:dark`, `motion:none`, `project:<id>`, `model:<name>`, `new`). */
  target: string;
  /** Searched too, never shown: the id of a conversation, the folder of a project, the other words for a feature. */
  hidden?: string;
  /** The icon of an entry that has its own. */
  icon?: IconName;
}

/** The most entries shown at once. */
export const SHOWN = 12;
/** The most entries of one list (conversations, projects, models): enough to find one, never the whole store. */
export const PER_LIST = 200;

export const fold = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** How well an entry answers what is typed: 0 the label starts with it, 1 a word of the label does, 2 the label holds it, 3 only
 * the group or the hidden text, null not at all (every word typed must be found somewhere). */
export function score(entry: PaletteEntry, typed: string): number | null {
  const words = fold(typed).split(/\s+/).filter(Boolean);
  if (words.length === 0) return 0;
  const label = fold(entry.label);
  const all = label + " " + fold(entry.group) + " " + fold(entry.hidden ?? "");
  if (!words.every((word) => all.includes(word))) return null;
  const phrase = words.join(" ");
  if (label.startsWith(phrase)) return 0;
  if (label.split(/[\s\-_/.:«»"'()]+/).some((part) => part.startsWith(words[0]))) return 1;
  if (label.includes(words[0])) return 2;
  return 3;
}

/** The entries to show for what is typed: the best first, in their given order within one rank, at most `limit`. */
export function rank(entries: PaletteEntry[], typed: string, limit = SHOWN): PaletteEntry[] {
  return entries
    .map((entry, order) => ({ entry, order, rank: score(entry, typed) }))
    .filter((item): item is { entry: PaletteEntry; order: number; rank: number } => item.rank !== null)
    .sort((a, b) => a.rank - b.rank || a.order - b.order)
    .slice(0, limit)
    .map((item) => item.entry);
}

export interface Lists {
  conversations: { id: string; title: string }[];
  projects: { id: string; name: string; usable: boolean }[];
  models: { name: string }[];
  currentProject: string;
  currentModel: string;
}

export interface Groups {
  conversations: string;
  projects: string;
  models: string;
  untitled: string;
  useProject: (name: string) => string;
  useModel: (name: string) => string;
}

/** The entries read from Lutin: its conversations (most recent first), the usable projects but the one in use, the models but
 * the one in use. Each list is bounded. */
export function listEntries(lists: Lists, groups: Groups): PaletteEntry[] {
  const conversations = lists.conversations.slice(0, PER_LIST).map(
    (item): PaletteEntry => ({ kind: "conversation", label: item.title.trim() || groups.untitled, group: groups.conversations, target: "#/chat/" + item.id, hidden: item.id }),
  );
  const projects = lists.projects
    .filter((item) => item.usable && item.id !== lists.currentProject)
    .slice(0, PER_LIST)
    .map((item): PaletteEntry => ({ kind: "project", label: groups.useProject(item.name), group: groups.projects, target: "project:" + item.id, hidden: item.name }));
  const models = lists.models
    .filter((item) => item.name !== lists.currentModel)
    .slice(0, PER_LIST)
    .map((item): PaletteEntry => ({ kind: "model", label: groups.useModel(item.name), group: groups.models, target: "model:" + item.name, hidden: item.name }));
  return [...conversations, ...projects, ...models];
}

/** One entry per setting, leading to the part that shows it: « Creativity » is found as well as « General ». `places` is lib/settings GROUP_PLACES (the
 * address of each group), `fields` lib/settings FIELDS; `placeLabel` names an address, as « Settings › General ». */
export function settingEntries<G extends string>(
  places: Readonly<Record<G, string>>,
  fields: readonly { name: string; group: G }[],
  label: (field: string) => string,
  placeLabel: (address: string) => string,
): PaletteEntry[] {
  return (Object.keys(places) as G[]).flatMap((group) =>
    fields
      .filter((field) => field.group === group)
      .map((field): PaletteEntry => ({ kind: "section", label: label(field.name), group: placeLabel(places[group]), target: places[group], hidden: field.name })),
  );
}
