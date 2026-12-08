// The task tree (V2 RUNTIME-007): the nodes of GET /task-tree nested under their parents, with the words for their budget, their dependencies and
// their history. Pure functions (tested in task_tree.test.ts); a state is the word the server gave, never one guessed here.

export type TreeNode = {
  id: string;
  kind: string;
  title: string;
  goal: string;
  criteria: string;
  parent: string;
  depends: string[];
  waiting_for: string[];
  children: string[];
  progress: { done: number; total: number };
  state: string;
  reason: string;
  budget: { attempts?: number; hours?: number };
  attempts: number;
  result: string;
  created: string;
};
export type TreeEvent = { id: number; time: string; type: string; from_state: string; to_state: string; detail: Record<string, unknown> };
export type Branch = { node: TreeNode; children: Branch[] };

/** The nodes nested under their parent, in the order given. A node whose parent is not in the list (another kind of task, or a loop that the
 *  server refuses anyway) is a root, so that nothing is lost from the page. */
export function nest(nodes: TreeNode[]): Branch[] {
  const known = new Set(nodes.map((node) => node.id));
  const branches = new Map<string, Branch>(nodes.map((node) => [node.id, { node, children: [] }]));
  const roots: Branch[] = [];
  const placed = new Set<string>();
  for (const node of nodes) {
    const branch = branches.get(node.id) as Branch;
    const parent = node.parent && node.parent !== node.id && known.has(node.parent) ? branches.get(node.parent) : undefined;
    if (parent && !reaches(branches, node.id, node.parent)) {
      parent.children.push(branch);
      placed.add(node.id);
    }
  }
  for (const node of nodes) if (!placed.has(node.id)) roots.push(branches.get(node.id) as Branch);
  return roots;
}

/** Whether going up from `from` through the parents meets `target`: a node cannot be put under one of its own descendants. */
function reaches(branches: Map<string, Branch>, target: string, from: string): boolean {
  for (let step = 0, cursor: string | undefined = from; cursor && step <= branches.size; step += 1) {
    if (cursor === target) return true;
    cursor = branches.get(cursor)?.node.parent;
  }
  return false;
}

/** The title of a node by its id (the id itself when it is not in the list: a mission or a task of another kind). */
export function titleOf(id: string, nodes: Pick<TreeNode, "id" | "title" | "goal">[]): string {
  const node = nodes.find((entry) => entry.id === id);
  return node ? node.title || node.goal || id : id;
}

/** The attempts of a node against its budget: « 1 of 3 », or the count alone when the budget names none. */
export function attemptsOf(node: Pick<TreeNode, "attempts" | "budget">): { made: number; of: number | null } {
  const of = node.budget.attempts && node.budget.attempts > 0 ? node.budget.attempts : null;
  return { made: node.attempts, of };
}

/** The number of nodes under the roots, and how many of them are at work. */
export function counts(nodes: Pick<TreeNode, "state">[]): { total: number; working: number } {
  return { total: nodes.length, working: nodes.filter((node) => node.state === "running" || node.state === "planning" || node.state === "retrying").length };
}

/** How soon to read the tree again: every 3 s while a node is at work, every 15 s otherwise. */
export function treeDelay(nodes: Pick<TreeNode, "state">[]): number {
  return counts(nodes).working > 0 ? 3000 : 15000;
}

/** One event of a history as a sentence made of parts: the key says which sentence, the values fill it (the component translates). */
export function eventLine(event: TreeEvent): { key: "created" | "state" | "attempt_started" | "attempt_failed" | "edited" | "recovered" | "other"; values: string[] } {
  const detail = event.detail ?? {};
  if (event.type === "created") return { key: "created", values: [] };
  if (event.type === "state") return { key: "state", values: [event.from_state, event.to_state] };
  if (event.type === "attempt") {
    const values = [String(detail.attempt ?? ""), String(detail.of ?? "")];
    return detail.event === "failed" ? { key: "attempt_failed", values: [...values, String(detail.error ?? "")] } : { key: "attempt_started", values };
  }
  if (event.type === "edited") return { key: "edited", values: Array.isArray(detail.fields) ? [detail.fields.join(", ")] : [""] };
  if (event.type === "recovered") return { key: "recovered", values: [] };
  return { key: "other", values: [event.type] };
}
