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
  type?: "decided_in" | "replaces"; // absent: the second is a part of the first
}

/** The drawing's half size: the view box goes from -EXTENT to EXTENT on both axes. */
export const EXTENT = 520;
const TOPIC_RING = 200;
const EDGE_RING = 380;
const STEP = 44; // the distance between two rows of conversations when a sector is crowded
const RADIUS = { project: 34, topic: 22, conversation: 13, part: 8, decision: 11 } as const;
const ROOM = 34; // the arc one conversation needs at the edge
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
    const taken = sector.members.flatMap((member) => decisions.filter((node) => node.parent === member.id));
    const first = EDGE_RING + Math.ceil(sector.members.length / perRow) * STEP + 8;
    taken.forEach((node, index) => {
      const inRow = Math.min(perRow, taken.length - Math.floor(index / perRow) * perRow);
      decide(node, node.parent, first + Math.floor(index / perRow) * STEP, start + (span * ((index % perRow) + 0.5)) / inRow + ASIDE, "decided_in");
    });
    start += span;
  }
  const replaced = decisions.filter((node) => decisions.some((other) => other.id === node.parent));
  const unattached = decisions.filter((node) => !placed.has(node.id) && !replaced.includes(node));
  unattached.forEach((node, index) => decide(node, centre.id, LOOSE_RING, -Math.PI / 2 + (2 * Math.PI * (index + 0.5)) / unattached.length));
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
export function panned(view: ViewState, dx: number, dy: number): ViewState {
  const limit = EXTENT * view.k;
  const clamp = (value: number): number => Math.min(limit, Math.max(-limit, value));
  return { k: view.k, x: clamp(view.x + dx), y: clamp(view.y + dy) };
}

/** How far a throw goes on after the pointer is released: a velocity (units per ms) that slows to nothing within `duration` ms. */
export function glide(velocity: number, duration: number): number {
  return (velocity * duration) / 2; // a linear slowdown: half of what the same speed would cover
}
