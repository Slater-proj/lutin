// How the parts of the screens that have a menu on the left (Settings, Agents, Models) are grouped under a heading. The groups are the source of the
// order of the menu and of the parts: a part named here exists, and each one is in exactly one group (menu_groups.test.ts). The heading of a group
// is the message `<screen>.group.<id>`. The first part of the first group is the one a wide screen opens.

export type MenuGroup<T extends string = string> = { readonly id: string; readonly ids: readonly T[] };

/** Settings: what a person changes every day first, what only an expert touches last. */
export const SETTINGS_GROUPS = [
  { id: "daily", ids: ["general", "knowledge", "tools"] },
  { id: "safety", ids: ["safety", "devices"] },
  { id: "machine", ids: ["machine", "health", "data"] },
  { id: "expert", ids: ["api", "diagnostics", "advanced"] },
] as const satisfies readonly MenuGroup[];

/** Agents: what is going on, then the work given to Lutin, then what extends it. */
export const AGENTS_GROUPS = [
  { id: "overview", ids: ["overview", "automation"] },
  { id: "work", ids: ["tasks", "goals", "missions", "team", "jobs"] },
  { id: "abilities", ids: ["addons", "connectors"] },
] as const satisfies readonly MenuGroup[];

/** Models: the models themselves, then what they run on. */
export const MODELS_GROUPS = [
  { id: "mine", ids: ["installed", "recommended", "search"] },
  { id: "hardware", ids: ["measures", "engines", "machines"] },
] as const satisfies readonly MenuGroup[];

export type SettingsSection = (typeof SETTINGS_GROUPS)[number]["ids"][number];
export type AgentsTab = (typeof AGENTS_GROUPS)[number]["ids"][number];
export type ModelsTab = (typeof MODELS_GROUPS)[number]["ids"][number];

/** Every part of the groups, in the order of the menu. */
export function flatten<T extends string>(groups: readonly MenuGroup<T>[]): T[] {
  return groups.flatMap((group) => [...group.ids]);
}
