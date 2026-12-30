// The addresses of the Projects screen: `#/projects` (the project in use, or the list on a phone), `#/projects/add` (bring one in),
// `#/projects/<tab>/<project>` (a part of one project; without the project, of the one in use). The part comes first, as on every screen: the id of a
// project is made from its name, so it could be « add » or « map ». Pure functions, tested in projects_page.test.ts.
export const PROJECT_TABS = ["overview", "conversations", "files", "instructions", "decisions", "tools", "permissions", "git", "folder"] as const;
export type ProjectTab = (typeof PROJECT_TABS)[number];
export type ProjectPlace = { part: ProjectTab | "add" | null; id: string };

/** What the address names: `part` is null for `#/projects` alone (and for a part that does not exist), `id` is empty for the project in use. */
export function placeOf(hash: string): ProjectPlace {
  const [area, part = "", id = ""] = hash.replace(/^#\/?/, "").split("/");
  if (area !== "projects" || (part !== "add" && !(PROJECT_TABS as readonly string[]).includes(part))) return { part: null, id: "" };
  try {
    return { part: part as ProjectTab | "add", id: decodeURIComponent(id) };
  } catch {
    return { part: part as ProjectTab | "add", id: "" }; // an address cut short: the project in use
  }
}

export function addressOf(id: string, tab: ProjectTab = "overview"): string {
  return `#/projects/${tab}/${encodeURIComponent(id)}`;
}
