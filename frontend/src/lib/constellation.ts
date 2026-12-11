// The map of a project drawn as a constellation (2.2 step 6.3, plan §3.8 point 3): the project at the centre, its topics around it, its
// conversations at the edge, each in the sector of its topic. The parts of a conversation are not drawn: they open with it. Pure functions:
// no DOM (tested in constellation.test.ts).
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
}

/** The drawing's half size: the view box goes from -EXTENT to EXTENT on both axes. */
export const EXTENT = 520;
const TOPIC_RING = 200;
const EDGE_RING = 380;
const STEP = 44; // the distance between two rows of conversations when a sector is crowded
const RADIUS = { project: 34, topic: 22, conversation: 13, part: 8 } as const;
const ROOM = 34; // the arc one conversation needs at the edge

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
    start += span;
  }
  return { stars, links };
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
