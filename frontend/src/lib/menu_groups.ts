// How the parts of the screens that have a menu on the left (Settings, Agents, Models) are grouped under a heading. The groups are the source of the
// order of the menu and of the parts: a part named here exists, and each one is in exactly one group (menu_groups.test.ts). The heading of a group
// is the message `<screen>.group.<id>`. The first part of the first group is the one a wide screen opens.

/** The id of the group only experts need (Settings): hidden while advanced mode is off. */
export const EXPERT = "expert";

export type MenuGroup<T extends string = string> = { readonly id: string; readonly ids: readonly T[] };

/** Settings: what a person changes every day first, what only an expert touches last. */
export const SETTINGS_GROUPS = [
  { id: "daily", ids: ["general", "knowledge", "tools"] },
  { id: "safety", ids: ["safety", "data"] },
  { id: "expert", ids: ["diagnostics", "advanced"] },
] as const satisfies readonly MenuGroup[];

/** Memory: what is kept and what waits to be, what is always read, what it is drawn from, and its upkeep. */
export const MEMORY_GROUPS = [{ id: "all", ids: ["memories", "waiting", "context", "documents", "checkup", "learning"] }] as const satisfies readonly MenuGroup[];

/** Machines: this one, the others, and who may reach it. */
export const MACHINES_GROUPS = [
  { id: "here", ids: ["health", "limits"] },
  { id: "others", ids: ["paired", "lending"] },
  { id: "reach", ids: ["devices", "api"] },
] as const satisfies readonly MenuGroup[];

/** Agents: what is going on, then the work given to Lutin. */
export const AGENTS_GROUPS = [
  { id: "overview", ids: ["overview"] },
  { id: "work", ids: ["goals", "missions", "team", "jobs"] },
] as const satisfies readonly MenuGroup[];

/** Automations: what starts by itself, seen together, the scheduled tasks, the recipes they can run, and whom they tell. */
export const AUTOMATIONS_GROUPS = [{ id: "all", ids: ["automation", "tasks", "recipes", "notifications"] }] as const satisfies readonly MenuGroup[];

/** Extensions: what gives Lutin new abilities, the store first. */
export const EXTENSIONS_GROUPS = [{ id: "all", ids: ["store", "skills", "connectors", "addons", "prompts"] }] as const satisfies readonly MenuGroup[];

/** Log: what left this machine, what may leave, then what it costs. */
export const JOURNAL_GROUPS = [{ id: "all", ids: ["timeline", "sends", "permissions", "budget"] }] as const satisfies readonly MenuGroup[];

/** Models: those of this machine, what they run on, then those of a provider: this machine always comes first. */
export const MODELS_GROUPS = [
  { id: "mine", ids: ["installed", "recommended", "search"] },
  { id: "hardware", ids: ["measures", "engines"] },
  { id: "online", ids: ["online"] },
] as const satisfies readonly MenuGroup[];

export type SettingsSection = (typeof SETTINGS_GROUPS)[number]["ids"][number];
export type MemoryTab = (typeof MEMORY_GROUPS)[number]["ids"][number];
export type MachinesTab = (typeof MACHINES_GROUPS)[number]["ids"][number];
export type AgentsTab = (typeof AGENTS_GROUPS)[number]["ids"][number];
export type AutomationsTab = (typeof AUTOMATIONS_GROUPS)[number]["ids"][number];
export type ExtensionsTab = (typeof EXTENSIONS_GROUPS)[number]["ids"][number];
export type ModelsTab = (typeof MODELS_GROUPS)[number]["ids"][number];

/** The groups to show in a menu: the group of experts is left out while advanced mode is off, unless the part being read is in it (an address, a
 *  link from another screen: nobody is shut out of a page they are on). */
export function visibleGroups<T extends string>(groups: readonly MenuGroup<T>[], advanced: boolean, current: string | null): readonly MenuGroup<T>[] {
  return groups.filter((group) => group.id !== EXPERT || advanced || (current !== null && (group.ids as readonly string[]).includes(current)));
}

/** Every part of the groups, in the order of the menu. */
export function flatten<T extends string>(groups: readonly MenuGroup<T>[]): T[] {
  return groups.flatMap((group) => [...group.ids]);
}
