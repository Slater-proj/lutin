// The Map tab of a project (2.2, ADR 0038): the nodes the server gives, nested for the page.

export type MapSource = { conversation: string; first?: number; last?: number };

export type MapNode = {
  id: string;
  level: "part" | "conversation" | "topic" | "project" | "decision" | "file";
  parent: string;
  title: string;
  summary: string;
  sources: MapSource[];
  model: string;
  updated: string;
  fresh: boolean;
  /** Only on a decision, which the page adds to what the server gives (lib/map_items.ts). */
  decision?: { memory: string; state: "current" | "replaced" | "revoked"; replaces: string; replacedBy: string };
};

export type MapView = { project: string; state: "off" | "paused" | "on"; pending: number; nodes: MapNode[] };

export type MapBranch = { node: MapNode; children: MapBranch[] };

// Parts in their order in the conversation (part:c1:10 after part:c1:2), the rest by title.
function order(a: MapBranch, b: MapBranch): number {
  if (a.node.level === "part" && b.node.level === "part") {
    const index = (branch: MapBranch) => Number(branch.node.id.slice(branch.node.id.lastIndexOf(":") + 1));
    return index(a) - index(b);
  }
  return a.node.title.localeCompare(b.node.title) || a.node.id.localeCompare(b.node.id);
}

export function buildTree(nodes: MapNode[]): MapBranch[] {
  const branches = new Map(nodes.map((node) => [node.id, { node, children: [] as MapBranch[] }]));
  const roots: MapBranch[] = [];
  for (const branch of branches.values()) {
    const parent = branch.node.parent ? branches.get(branch.node.parent) : undefined;
    (parent ? parent.children : roots).push(branch);
  }
  const sort = (list: MapBranch[]) => {
    list.sort(order);
    list.forEach((branch) => sort(branch.children));
  };
  sort(roots);
  // the project first: a node whose parent is not written yet comes after it
  roots.sort((a, b) => Number(b.node.level === "project") - Number(a.node.level === "project"));
  return roots;
}

// The conversation a node comes from, when it comes from one (a part, a conversation, a decision): "" otherwise.
export function conversationOf(node: MapNode): string {
  return node.sources.length === 1 && (node.level === "part" || node.level === "conversation" || node.level === "decision") ? node.sources[0].conversation : "";
}

// The messages of a part or a conversation: [first, last], or null.
export function rangeOf(node: MapNode): [number, number] | null {
  const source = node.sources.length === 1 ? node.sources[0] : null;
  return source && typeof source.first === "number" && typeof source.last === "number" ? [source.first, source.last] : null;
}
