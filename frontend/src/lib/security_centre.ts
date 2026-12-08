// The security overview (V2 UI-005): what the routes say about network access, offline mode, approval rules and connectors, put in words.
// Pure functions (tested in security_centre.test.ts); nothing here is a status the server did not give.

export interface Rule {
  effect: string;
}

export interface Tool {
  name: string;
  read_only: boolean;
  allowed: boolean;
}

export interface ConnectorView {
  id: string;
  name: string;
  kind: "command" | "http";
  active: boolean;
  connected: boolean;
  error: string;
  tools: Tool[];
}

/** How many rules refuse, ask and allow. A rule with another effect is not counted under a word it does not mean. */
export function ruleCounts(rules: Rule[]): { deny: number; ask: number; allow: number } {
  const counts = { deny: 0, ask: 0, allow: 0 };
  for (const rule of rules) if (rule.effect === "deny" || rule.effect === "ask" || rule.effect === "allow") counts[rule.effect] += 1;
  return counts;
}

/** What a connector lets the model do: how many of its tools are allowed, which of those can write (a tool not declared read-only), and the
 *  names allowed. Nothing is allowed until the person allowed it, so an unread connector counts none. */
export function toolSummary(connector: Pick<ConnectorView, "tools">): { total: number; allowed: string[]; writing: string[] } {
  const allowed = connector.tools.filter((tool) => tool.allowed);
  return { total: connector.tools.length, allowed: allowed.map((tool) => tool.name), writing: allowed.filter((tool) => !tool.read_only).map((tool) => tool.name) };
}

/** The state of a connector in one word key: off, an error, connected, or not connected (never « on » for one that is not). */
export function connectorState(connector: Pick<ConnectorView, "active" | "connected" | "error">): "off" | "error" | "connected" | "not_connected" {
  if (!connector.active) return "off";
  if (connector.error) return "error";
  return connector.connected ? "connected" : "not_connected";
}
