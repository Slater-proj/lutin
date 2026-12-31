// The map of a project drawn as a constellation (2.2 step 6.3, plan §3.8 point 3): the project at the centre, its topics around it, its
// conversations at the edge, each in the sector of its topic. The parts of a conversation are not drawn: they open with it. Pure functions:
// no DOM (tested in constellation.test.ts). Since 3.0 the decisions are drawn beyond the conversation each comes from (lib/map_items.ts).
import type { MapNode } from "./project_map";

export interface Star {
  id: string;
  level: MapNode["level"];
  title: string;
  parent: string; // the star it hangs from ("" for the centre)
  x: number;
  y: number;
  r: number;
  node: MapNode | null; // null: the centre, when the project's own summary is not written yet
}

export interface Link {
  from: string;
  to: string;
  type?: "decided_in" | "replaces" | "changed_in"; // absent: the second is a part of the first
}

/** The least half size of the drawing: the view box goes from -EXTENT to EXTENT on both axes, further when the stars do (`extentOf`). */
export const EXTENT = 520;
const MARGIN = 40;

/** The half size that holds every star: the whole map is seen when it opens, however many there are. */
export const extentOf = (stars: Star[]): number => stars.reduce((most, star) => Math.max(most, Math.hypot(star.x, star.y) + star.r + MARGIN), EXTENT);
const TOPIC_RING = 200;
const EDGE_RING = 380;
const STEP = 44; // the distance between two rows of conversations when a sector is crowded
const RADIUS = { project: 34, topic: 22, conversation: 13, part: 8, decision: 11, file: 7 } as const;
const ROOM = 34; // the arc one conversation needs at the edge
const LOOSE_ROOM = 34;
const FILE_ROOM = 24;
const FILE_STEP = 26;
const ASIDE = 0.12; // a decision is a little beside its conversation, never on the line of its name
const LOOSE_RING = 105; // the decisions that come from no conversation of the map: near the centre

/** The stars and the links of a map. Deterministic: the same nodes give the same drawing. */
export function constellation(nodes: MapNode[], projectTitle: string): { stars: Star[]; links: Link[] } {
  const projectNode = nodes.find((node) => node.level === "project") ?? null;
  const centre: Star = { id: projectNode?.id ?? "project:", level: "project", title: projectNode?.title || projectTitle, parent: "", x: 0, y: 0, r: RADIUS.project, node: projectNode };
  const byTitle = (a: MapNode, b: MapNode): number => a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  const topics = nodes.filter((node) => node.level === "topic").sort(byTitle);
  const conversations = nodes.filter((node) => node.level === "conversation").sort(byTitle);
  // The conversations of each topic; those of no known topic share a last sector of their own.
  const groups = new Map<string, MapNode[]>(topics.map((topic) => [topic.id, []]));
  const loose: MapNode[] = [];
  for (const conversation of conversations) {
    const group = groups.get(conversation.parent);
    if (group) group.push(conversation);
    else loose.push(conversation);
  }
  const sectors: { topic: MapNode | null; members: MapNode[] }[] = [...topics.map((topic) => ({ topic, members: groups.get(topic.id) ?? [] })), ...(loose.length ? [{ topic: null, members: loose }] : [])];
  const weight = (members: MapNode[]): number => Math.max(1, members.length);
  const total = sectors.reduce((sum, sector) => sum + weight(sector.members), 0);
  const stars: Star[] = [centre];
  const links: Link[] = [];
  const decisions = nodes.filter((node) => node.level === "decision");
  const decided = new Map<string, MapNode[]>();
  for (const node of decisions) decided.set(node.parent, [...(decided.get(node.parent) ?? []), node]);
  // each time a decision was replaced puts one more beyond it: the files leave room for them
  const ids = new Set(decisions.map((node) => node.id));
  let depth = 0;
  for (let ring = decisions.filter((node) => !ids.has(node.parent)); (ring = ring.flatMap((node) => decided.get(node.id) ?? [])).length; ) depth++;
  const changed = new Map<string, MapNode[]>();
  const known = new Set(conversations.map((node) => node.id));
  const files = nodes.filter((node) => node.level === "file");
  for (const node of files) if (known.has(node.parent)) changed.set(node.parent, [...(changed.get(node.parent) ?? []), node]);
  // Rows of files on an arc, from the ring given outwards; how far out the last row is.
  const lay = (list: MapNode[], from: (node: MapNode) => string, ring: number, begin: number, span: number): number => {
    let row = ring;
    for (let index = 0; index < list.length; row += FILE_STEP) {
      const inRow = Math.min(list.length - index, Math.max(1, Math.floor((span * row) / FILE_ROOM)));
      for (let place = 0; place < inRow; place++, index++) {
        const node = list[index];
        const angle = begin + (span * (place + 0.5)) / inRow;
        stars.push({ id: node.id, level: "file", title: node.title, parent: from(node), x: row * Math.cos(angle), y: row * Math.sin(angle), r: RADIUS.file, node });
        links.push({ from: from(node), to: node.id, type: "changed_in" });
        // the other conversations that changed it: a file is where they meet
        for (const source of node.sources) if ("conv:" + source.conversation !== node.parent && known.has("conv:" + source.conversation)) links.push({ from: "conv:" + source.conversation, to: node.id, type: "changed_in" });
      }
    }
    return row;
  };
  let edge = EDGE_RING;
  const placed = new Set<string>();
  const decide = (node: MapNode, from: string, ring: number, angle: number, type?: Link["type"]): void => {
    placed.add(node.id);
    stars.push({ id: node.id, level: "decision", title: node.title, parent: from, x: ring * Math.cos(angle), y: ring * Math.sin(angle), r: RADIUS.decision, node });
    links.push({ from, to: node.id, type });
  };
  let start = -Math.PI / 2; // the first topic at the top, then clockwise
  for (const sector of sectors) {
    const span = (2 * Math.PI * weight(sector.members)) / total;
    const middle = start + span / 2;
    let hub = centre;
    if (sector.topic) {
      hub = { id: sector.topic.id, level: "topic", title: sector.topic.title, parent: centre.id, x: TOPIC_RING * Math.cos(middle), y: TOPIC_RING * Math.sin(middle), r: RADIUS.topic, node: sector.topic };
      stars.push(hub);
      links.push({ from: centre.id, to: hub.id });
    }
    // As many conversations on one row as its arc holds; the next ones on a row further out, so that two never overlap.
    const perRow = Math.max(1, Math.floor((span * EDGE_RING) / ROOM));
    sector.members.forEach((member, index) => {
      const row = Math.floor(index / perRow);
      const inRow = Math.min(perRow, sector.members.length - row * perRow);
      const angle = start + (span * ((index % perRow) + 0.5)) / inRow;
      const ring = EDGE_RING + row * STEP;
      stars.push({ id: member.id, level: "conversation", title: member.title, parent: hub.id, x: ring * Math.cos(angle), y: ring * Math.sin(angle), r: RADIUS.conversation, node: member });
      links.push({ from: hub.id, to: member.id });
    });
    // The decisions of these conversations, on rows of their own beyond them, in the order of the conversations.
    const taken = sector.members.flatMap((member) => decided.get(member.id) ?? []);
    const first = EDGE_RING + Math.ceil(sector.members.length / perRow) * STEP + 8;
    taken.forEach((node, index) => {
      const inRow = Math.min(perRow, taken.length - Math.floor(index / perRow) * perRow);
      decide(node, node.parent, first + Math.floor(index / perRow) * STEP, start + (span * ((index % perRow) + 0.5)) / inRow + ASIDE, "decided_in");
    });
    const beyond = first + Math.ceil(taken.length / perRow) * STEP + depth * STEP * 0.75;
    edge = Math.max(edge, lay(sector.members.flatMap((member) => changed.get(member.id) ?? []), (node) => node.parent, beyond, start, span));
    start += span;
  }
  // the files of a conversation the map does not have: all around, beyond the rest
  edge = lay(files.filter((node) => !known.has(node.parent)), () => centre.id, edge, -Math.PI / 2, 2 * Math.PI);
  const replaced = decisions.filter((node) => ids.has(node.parent));
  const unattached = decisions.filter((node) => !placed.has(node.id) && !ids.has(node.parent));
  // around the centre when one ring holds them; else all around the map, as far out as it takes
  const near = unattached.length * LOOSE_ROOM <= 2 * Math.PI * LOOSE_RING;
  for (let index = 0, row = 0; index < unattached.length; row++) {
    const ring = near ? LOOSE_RING : edge + (row + 1) * STEP;
    const here = unattached.slice(index, index + Math.floor((2 * Math.PI * ring) / LOOSE_ROOM));
    here.forEach((node, place) => decide(node, centre.id, ring, -Math.PI / 2 + (2 * Math.PI * (place + 0.5)) / here.length));
    index += here.length;
  }
  // One that was replaced sits just beyond what replaced it, however many times that happened.
  for (let left = replaced; left.length; ) {
    const next = left.filter((node) => placed.has(node.parent));
    if (!next.length) break; // a ring of replacements: impossible to draw from the centre, and to make by hand
    for (const node of next) {
      const from = stars.find((star) => star.id === node.parent)!;
      const beside = stars.filter((star) => star.parent === from.id).length;
      decide(node, from.id, Math.hypot(from.x, from.y) + STEP * 0.75, Math.atan2(from.y, from.x) + 0.07 * beside, "replaces");
    }
    left = left.filter((node) => !placed.has(node.id));
  }
  return { stars, links };
}

/** Where the name of a star is written: under it, or, at the edge, on the side away from the centre, so that two names do not meet. */
export function labelAt(star: Star): { x: number; y: number; anchor: "start" | "middle" | "end" } {
  if (star.level === "project" || star.level === "topic") return { x: 0, y: star.r + 30, anchor: "middle" };
  if (Math.abs(star.x) < 12) return { x: 0, y: star.y > 0 ? star.r + 30 : -star.r - 14, anchor: "middle" };
  return star.x > 0 ? { x: star.r + 10, y: 8, anchor: "start" } : { x: -star.r - 10, y: 8, anchor: "end" };
}

/** The stars from `id` up to the centre: what lights up when a star is pointed at. */
export function pathToRoot(stars: Star[], id: string): Set<string> {
  const byId = new Map(stars.map((star) => [star.id, star]));
  const path = new Set<string>();
  for (let star = byId.get(id); star && !path.has(star.id); star = byId.get(star.parent)) path.add(star.id);
  return path;
}

/** The nodes written since the last reading (`before`: id → date it was written): those bloom, once. Nothing blooms at the first reading. */
export function freshlyWritten(before: Map<string, string> | null, nodes: MapNode[]): Set<string> {
  if (before === null) return new Set();
  return new Set(nodes.filter((node) => node.summary && before.get(node.id) !== node.updated).map((node) => node.id));
}

export interface ViewState {
  k: number; // the zoom
  x: number; // the pan, in units of the view box
  y: number;
}

export const ZOOM_MIN = 0.5;
export const ZOOM_MAX = 4;

/** The view zoomed by `factor` around the point (cx, cy) of the drawing, within the bounds. */
export function zoomed(view: ViewState, factor: number, cx = 0, cy = 0): ViewState {
  const k = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, view.k * factor));
  const ratio = k / view.k;
  return { k, x: cx - (cx - view.x) * ratio, y: cy - (cy - view.y) * ratio };
}

/** The view moved by (dx, dy), never so far that the drawing leaves the frame. */
export function panned(view: ViewState, dx: number, dy: number, extent = EXTENT): ViewState {
  const limit = extent * view.k;
  const clamp = (value: number): number => Math.min(limit, Math.max(-limit, value));
  return { k: view.k, x: clamp(view.x + dx), y: clamp(view.y + dy) };
}

/** How far a throw goes on after the pointer is released: a velocity (units per ms) that slows to nothing within `duration` ms. */
export function glide(velocity: number, duration: number): number {
  return (velocity * duration) / 2; // a linear slowdown: half of what the same speed would cover
}
