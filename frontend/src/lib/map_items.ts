// What the map of a project shows and how one finds one's way in it (3.0): the summaries the server wrote (lib/project_map.ts), the decisions of the
// project drawn beside the conversation each comes from, the typed links between them, and the filters. Pure functions, tested in map_items.test.ts.
import type { MapNode } from "./project_map";

/** A decision as GET /projects/{id}/decisions gives it: a current one, or (`?replaced=1`) one that another took the place of. */
export type Decision = {
  id: string;
  text: string;
  date: string;
  source: { conversation?: string; first?: number; last?: number };
  replaces?: string;
  replaced_by?: string;
  replaced_on?: string;
};

/** A memory that was forgotten (GET /memories?status=deleted): a decision the person revoked is one. */
export type Forgotten = { id: string; kind: string; text: string; updated_at: string };

export const MAP_KINDS = ["topic", "conversation", "decision", "part"] as const;
export type MapKind = (typeof MAP_KINDS)[number];

const TITLE_MAX = 70;
const PREFIX = "decision:";

const cut = (text: string): string => (text.length > TITLE_MAX ? text.slice(0, TITLE_MAX - 1).trimEnd() + "…" : text);

/** The decisions as nodes of the map. One hangs from its conversation when the map has it, a replaced one from what replaced it, else from the project. */
export function decisionNodes(project: string, current: Decision[], replaced: Decision[], forgotten: Forgotten[], nodes: MapNode[]): MapNode[] {
  const known = new Set(nodes.map((node) => node.id));
  const live = new Set(current.map((item) => item.id));
  const gone = new Set(replaced.map((item) => item.id));
  const centre = nodes.find((node) => node.level === "project")?.id ?? "project:" + project;
  const made = (item: Decision, state: NonNullable<MapNode["decision"]>["state"], day: string): MapNode => {
    const conversation = item.source.conversation ?? "";
    const parent = item.replaced_by && live.has(item.replaced_by) ? PREFIX + item.replaced_by : known.has("conv:" + conversation) ? "conv:" + conversation : centre;
    return {
      id: PREFIX + item.id,
      level: "decision",
      parent,
      title: cut(item.text),
      summary: item.text,
      sources: conversation ? [{ conversation, first: item.source.first, last: item.source.last }] : [],
      model: "",
      updated: day,
      fresh: true,
      decision: { memory: item.id, state, replaces: item.replaces ?? "", replacedBy: item.replaced_by ?? "" },
    };
  };
  return [
    ...current.map((item) => made(item, "current", item.date)),
    ...replaced.map((item) => made(item, "replaced", item.replaced_on || item.date)),
    ...forgotten
      .filter((memory) => memory.kind === "decision" && !live.has(memory.id) && !gone.has(memory.id))
      .map((memory) => made({ id: memory.id, text: memory.text, date: memory.updated_at, source: {} }, "revoked", memory.updated_at.slice(0, 10))),
  ];
}

export type LinkType = "part_of" | "contains" | "decided_in" | "decides" | "replaces" | "replaced_by";
export type MapLink = { type: LinkType; node: MapNode };

/** What an element is tied to, and how: above it first, then what it replaces or was replaced by, then below it. */
export function linksOf(node: MapNode, nodes: MapNode[]): MapLink[] {
  const byId = new Map(nodes.map((item) => [item.id, item]));
  const out: MapLink[] = [];
  const add = (type: LinkType, other: MapNode | undefined): void => {
    if (other && other.id !== node.id) out.push({ type, node: other });
  };
  const above = byId.get(node.parent);
  if (node.level !== "decision") add("part_of", above);
  else if (above?.level === "decision") add("replaced_by", above);
  else add(above?.level === "conversation" ? "decided_in" : "part_of", above);
  if (node.decision?.replaces) add("replaces", byId.get(PREFIX + node.decision.replaces));
  const below = nodes.filter((item) => item.parent === node.id && item.id !== node.id && !(node.level === "decision" && item.level === "decision"));
  for (const item of below.sort((a, b) => a.title.localeCompare(b.title))) add(item.level === "decision" ? "decides" : "contains", item);
  return out;
}

export type MapFilter = {
  /** The kinds taken off the map. */
  hidden: ReadonlySet<MapKind>;
  /** Words an element must hold, in its title or its text. */
  words: string;
  /** Only this element and what it is tied to ("" for all). */
  focus: string;
  /** Also the decisions that were replaced or revoked. */
  past: boolean;
};

export const NO_FILTER: MapFilter = { hidden: new Set<MapKind>(["part"]), words: "", focus: "", past: false };

/** The elements the filter leaves on the map. The project itself always stays: everything hangs from it. */
export function onTheMap(nodes: MapNode[], filter: MapFilter): MapNode[] {
  return nodes.filter((node) => node.level === "project" || (!filter.hidden.has(node.level) && (filter.past || !node.decision || node.decision.state === "current")));
}

const plain = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** The elements the words and the « only its links » choice point at; null when neither is used (nothing is set back then). */
export function pointedAt(nodes: MapNode[], filter: MapFilter): Set<string> | null {
  const words = plain(filter.words).split(/\s+/).filter(Boolean);
  const centre = filter.focus ? nodes.find((node) => node.id === filter.focus) : undefined;
  if (!words.length && !centre) return null;
  const tied = centre ? new Set([centre.id, ...linksOf(centre, nodes).map((link) => link.node.id)]) : null;
  return new Set(
    nodes
      .filter((node) => (!tied || tied.has(node.id)) && (!words.length || words.every((word) => plain(node.title + " " + node.summary).includes(word))))
      .map((node) => node.id),
  );
}

export type MapColumn = "title" | "kind" | "links" | "updated";
export type MapRow = { node: MapNode; links: number };

/** The rows of the list, sorted by a column; the same order for two readings of the same map. */
export function rowsOf(nodes: MapNode[], filter: MapFilter, column: MapColumn, descending: boolean): MapRow[] {
  const shown = onTheMap(nodes, filter);
  const pointed = pointedAt(shown, filter);
  const rank = (node: MapNode): number => (node.level === "project" ? -1 : MAP_KINDS.indexOf(node.level));
  const byTitle = (a: MapRow, b: MapRow): number => a.node.title.localeCompare(b.node.title) || a.node.id.localeCompare(b.node.id);
  const order: Record<MapColumn, (a: MapRow, b: MapRow) => number> = {
    title: byTitle,
    kind: (a, b) => rank(a.node) - rank(b.node),
    links: (a, b) => a.links - b.links,
    updated: (a, b) => a.node.updated.localeCompare(b.node.updated),
  };
  return shown
    .filter((node) => !pointed || pointed.has(node.id))
    .map((node) => ({ node, links: linksOf(node, shown).length }))
    .sort((a, b) => (descending ? -1 : 1) * order[column](a, b) || byTitle(a, b));
}

/** About how many tokens a text costs a model: four characters each, as the rest of the interface counts. */
export const aboutTokens = (text: string): number => Math.ceil(text.length / 4);
