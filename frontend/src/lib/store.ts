// The store of the Agents screen: what a person browses to give their model new abilities (skills and connectors). Pure functions (tested in store.test.ts).

import type { CatalogEntry, FieldType } from "./catalog";

/** A pre-made search: the words that are looked for in the name, the folder and the description of the skills of the sources (one search per word, the answers are put together). */
export interface SkillTheme {
  id: string;
  terms: readonly string[];
}

/** The themes of the skills, in the order of the chips. Their label is the message `store.theme.<id>`. */
export const SKILL_THEMES: readonly SkillTheme[] = [
  { id: "development", terms: ["code", "test", "api"] },
  { id: "documents", terms: ["pdf", "docx", "xlsx", "pptx"] },
  { id: "writing", terms: ["writing", "docs", "blog"] },
  { id: "data", terms: ["data", "sql", "analysis"] },
  { id: "research", terms: ["research", "web", "search"] },
  { id: "design", terms: ["design", "frontend", "brand"] },
  { id: "productivity", terms: ["productivity", "planning", "meeting"] },
  { id: "skills", terms: ["skill", "agent", "mcp"] },
];

/** A skill picked by hand: it is shown without any network, and only read when the person asks to look at it. Its sentence is the message `store.pick.<id>`. */
export interface SkillPick {
  id: string;
  repo: string;
  dir: string;
  themes: readonly string[];
}

/** The skills published by Anthropic, the most useful ones to start with. */
export const SKILL_PICKS: readonly SkillPick[] = [
  { id: "pdf", repo: "anthropics/skills", dir: "skills/pdf", themes: ["documents"] },
  { id: "docx", repo: "anthropics/skills", dir: "skills/docx", themes: ["documents", "writing"] },
  { id: "xlsx", repo: "anthropics/skills", dir: "skills/xlsx", themes: ["documents", "data"] },
  { id: "pptx", repo: "anthropics/skills", dir: "skills/pptx", themes: ["documents"] },
  { id: "doc-coauthoring", repo: "anthropics/skills", dir: "skills/doc-coauthoring", themes: ["writing", "productivity"] },
  { id: "internal-comms", repo: "anthropics/skills", dir: "skills/internal-comms", themes: ["writing", "productivity"] },
  { id: "frontend-design", repo: "anthropics/skills", dir: "skills/frontend-design", themes: ["design", "development"] },
  { id: "canvas-design", repo: "anthropics/skills", dir: "skills/canvas-design", themes: ["design"] },
  { id: "theme-factory", repo: "anthropics/skills", dir: "skills/theme-factory", themes: ["design"] },
  { id: "brand-guidelines", repo: "anthropics/skills", dir: "skills/brand-guidelines", themes: ["design", "writing"] },
  { id: "webapp-testing", repo: "anthropics/skills", dir: "skills/webapp-testing", themes: ["development"] },
  { id: "mcp-builder", repo: "anthropics/skills", dir: "skills/mcp-builder", themes: ["development", "skills"] },
  { id: "skill-creator", repo: "anthropics/skills", dir: "skills/skill-creator", themes: ["skills", "productivity"] },
];

/** The picks of a theme (all of them when no theme is chosen). */
export function picksFor(theme: string | null): SkillPick[] {
  return SKILL_PICKS.filter((pick) => theme === null || pick.themes.includes(theme));
}

/** What the sources answer to one search, as far as the store needs it. */
export interface Hit {
  repo: string;
  dir: string;
  name: string;
  description: string;
  files: number;
  bytes: number;
  scripts: boolean;
  license: string;
  tokens: number;
  /** How many times the directory counted an installation, when the hit comes from it. */
  installs?: number;
}

/** The answers of several searches as one list: a skill found twice is shown once, at the place where it was first found. */
export function mergeHits(lists: readonly Hit[][]): Hit[] {
  const seen = new Set<string>();
  const out: Hit[] = [];
  for (const list of lists) {
    for (const hit of list) {
      const key = hit.repo + "/" + hit.dir;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(hit);
    }
  }
  return out;
}

/** What the skills.sh directory answers to one search: a name and a repository (the files are only read from the repository, when the person opens the review). */
export interface DirectoryHit {
  repo: string;
  skill: string;
  name: string;
  installs: number;
  url: string;
  /** Whether the repository is already one of the sources: if not, it is added by a click before anything is read from it. */
  listed: boolean;
}

/** The answers of several directory searches as one list: a skill found twice is shown once, the most installed first (the order of the directory is kept among equals). */
export function mergeDirectory(lists: readonly DirectoryHit[][]): DirectoryHit[] {
  const seen = new Set<string>();
  const out: DirectoryHit[] = [];
  for (const list of lists) {
    for (const hit of list) {
      const key = (hit.repo + "/" + hit.skill).toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(hit);
    }
  }
  return out.map((hit, index) => ({ hit, index })).sort((a, b) => b.hit.installs - a.hit.installs || a.index - b.index).map((entry) => entry.hit);
}

/** The path that asks the directory. Fewer than two letters is not asked: the directory itself refuses it. */
export function directoryPath(query: string): string | null {
  const words = query.trim().replace(/\s+/g, " ");
  return words.length < 2 ? null : "/third-party-skills/directory?q=" + encodeURIComponent(words.slice(0, 100));
}

/** The words to search for a typed query or a theme: what the person typed as one search, or the words of the theme, one search each. */
export function searchTerms(query: string, theme: SkillTheme | null): string[] {
  const typed = query.trim();
  if (typed) return [typed];
  return theme ? [...theme.terms] : [];
}

/** A number of installations as a short figure: 950, 4.7k, 1.2M (« 4,7k » in French). */
export function formatInstalls(count: number, lang: "en" | "fr" = "en"): string {
  const short = (value: number, digits: number, unit: string): string => {
    const text = value.toFixed(digits).replace(/\.0$/, "");
    return (lang === "fr" ? text.replace(".", ",") : text) + unit;
  };
  if (count >= 1_000_000) return short(count / 1_000_000, 1, "M");
  if (count >= 1_000) return short(count / 1_000, count >= 10_000 ? 0 : 1, "k");
  return String(count);
}

/** What a connector asks for, by kind, once each: the card says "needs a token" before anything is typed. */
export function needsOf(entry: Pick<CatalogEntry, "fields">): FieldType[] {
  const kinds: FieldType[] = [];
  for (const field of entry.fields) {
    if (field.required && !kinds.includes(field.type)) kinds.push(field.type);
  }
  return kinds;
}

/** The categories the catalogue holds, in the order of first appearance (the popular ones come first, so the chips follow what most people look for). */
export function connectorCategories(entries: readonly CatalogEntry[]): string[] {
  const categories: string[] = [];
  for (const entry of sortConnectors(entries)) {
    if (entry.category && !categories.includes(entry.category)) categories.push(entry.category);
  }
  return categories;
}

/** Popular connectors first, then the ones not yet plugged in, then by name: what a person probably wants is at the top. */
export function sortConnectors(entries: readonly CatalogEntry[]): CatalogEntry[] {
  const rank = (entry: CatalogEntry): number => (entry.popular ? 0 : 2) + (entry.installed ? 1 : 0);
  return [...entries].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}

/** The « category » that keeps only the connectors picked by hand. */
export const POPULAR = "*popular";

/** The connectors that answer a query (every word in the name, the description or the category) and a category (or POPULAR); sorted for display. */
export function filterConnectors(entries: readonly CatalogEntry[], query: string, category: string | null): CatalogEntry[] {
  const words = query.toLowerCase().split(/\s+/).filter((word) => word !== "");
  return sortConnectors(entries).filter((entry) => {
    if (category === POPULAR ? !entry.popular : category !== null && entry.category !== category) return false;
    const text = (entry.name + " " + entry.description + " " + entry.category).toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** Whether a web address is one the page may link to: https only, so a link in the catalogue can never be a script or a file. */
export function safeLink(address: string): string {
  return /^https:\/\/[^\s"'<>]+$/.test(address) ? address : "";
}

export type StoreMode = "skills" | "connectors";

/** The side of the store named in the address (`#/extensions/store/connectors`): the skills unless the connectors are named. */
export function storeModeOf(hash: string): StoreMode {
  return hash.replace(/^#\/?/, "").split("/")[2] === "connectors" ? "connectors" : "skills";
}
