// What left this machine (ADR 0048, S-3): the entries of GET /outbound/log told to a person, and where each one sits on the rings of the Log screen.
// Pure functions: no DOM, no network (tested in outbound.test.ts).

/** From the nearest to the farthest; `this_machine` never has an entry. */
export const PLACES = ["paired_machine", "local_network", "internet"] as const;
export type Place = (typeof PLACES)[number];
export const KINDS = ["model", "search", "page", "connector", "notification", "extension", "agent"] as const;
export type Kind = (typeof KINDS)[number];

export interface SendEntry {
  id: string; // empty for a web search: it has no text of its own to open
  at: string;
  kind: Kind;
  place: Place;
  service: string;
  status: "done" | "failed" | "stopped" | "unfinished";
  text: boolean; // the exact text is still kept
  host?: string;
  model?: string;
  project?: string;
  project_name?: string;
  conversation?: string;
  purpose?: string;
  consent?: string;
  masked?: number;
  hidden?: number; // personal data replaced
  cost?: number; // in dollars, a paid service only
  removed?: string[];
  detail?: string;
  tokens_in?: number;
  tokens_out?: number;
  seconds?: number;
  bytes?: number;
  sha256?: string;
}
export type SendLog = { entries: SendEntry[]; more: boolean };

export interface Policy {
  project: string; // « - » : what belongs to no project
  name: string;
  local_network: boolean;
  internet: boolean;
  hide_personal?: boolean;
}
export type Policies = { policies: Policy[]; engine: { name: string; place: Place | "this_machine"; host: string } };
export const NO_PROJECT = "-";

export type Filter = { place: Place | ""; kind: Kind | ""; project: string };
export const NO_FILTER: Filter = { place: "", kind: "", project: "" };

export function filtered(entries: readonly SendEntry[], filter: Filter): SendEntry[] {
  return entries.filter(
    (entry) => (!filter.place || entry.place === filter.place) && (!filter.kind || entry.kind === filter.kind) && (!filter.project || (entry.project || NO_PROJECT) === filter.project),
  );
}

export function countByPlace(entries: readonly SendEntry[]): Record<Place, number> {
  const counts: Record<Place, number> = { paired_machine: 0, local_network: 0, internet: 0 };
  for (const entry of entries) if (entry.place in counts) counts[entry.place] += 1;
  return counts;
}

/** The projects that have a line, by name; what belongs to none comes first. */
export function projectsOf(entries: readonly SendEntry[]): { id: string; name: string }[] {
  const names = new Map<string, string>();
  for (const entry of entries) names.set(entry.project || NO_PROJECT, entry.project_name || "");
  return [...names].map(([id, name]) => ({ id, name })).sort((a, b) => Number(b.id === NO_PROJECT) - Number(a.id === NO_PROJECT) || a.name.localeCompare(b.name));
}

export const DAYS = 30; // one turn of the rings
export const RADIUS: Record<Place, number> = { paired_machine: 46, local_network: 74, internet: 102 };
const DAY = 86_400_000;

export const recent = (entries: readonly SendEntry[], now: number): SendEntry[] => entries.filter((entry) => now - Date.parse(entry.at) < DAYS * DAY);

export type Dot = { key: string; place: Place; x: number; y: number };
const DOTS = 240; // beyond that the rings are full, and each more dot costs without saying more

/** A dot for each send of the last 30 days, on the ring of its place, around a centre at 0,0. Now is at the top and time goes back clockwise, one turn
 *  for 30 days. Sends close in time are spread a little around the ring, so that ten in a minute do not look like one. */
export function dots(entries: readonly SendEntry[], now: number): Dot[] {
  return recent(entries, now)
    .slice(0, DOTS)
    .map((entry, index) => {
      const angle = (Math.max(0, now - Date.parse(entry.at)) / (DAYS * DAY)) * 2 * Math.PI;
      const radius = RADIUS[entry.place] + ((index * 5) % 13) - 6;
      return { key: entry.id || entry.at + index, place: entry.place, x: round(radius * Math.sin(angle)), y: round(-radius * Math.cos(angle)) };
    });
}
const round = (value: number): number => Math.round(value * 10) / 10;

export type Said = { role: string; text: string };

/** The messages of a request that left, to be read as a conversation; null when it is not one (meanings to compute, a body this page does not know): the
 *  text is then shown as it left. */
export function readable(text: string): Said[] | null {
  try {
    const body = JSON.parse(text) as { messages?: unknown; system?: unknown; tools?: unknown };
    if (!Array.isArray(body.messages) || !body.messages.length) return null;
    // some providers take the instructions and the tools apart from the messages: they left too
    const system = plain(body.system);
    const tools = Array.isArray(body.tools) ? body.tools.map((tool: { name?: unknown; function?: { name?: unknown } }) => String(tool?.name ?? tool?.function?.name ?? "")).filter(Boolean) : [];
    const before = [...(system ? [{ role: "system", text: system }] : []), ...(tools.length ? [{ role: "tools", text: tools.join(", ") }] : [])];
    const said = body.messages.map((message: { role?: unknown; content?: unknown; tool_calls?: unknown; images?: unknown }) => ({
      role: String(message.role ?? ""),
      text: [plain(message.content), message.tool_calls ? JSON.stringify(message.tool_calls, null, 1) : "", plain(message.images)].filter(Boolean).join("\n\n"),
    }));
    return [...before, ...said];
  } catch {
    return null;
  }
}

function plain(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.map((part) => (typeof part === "string" ? part : typeof part?.text === "string" ? part.text : JSON.stringify(part))).join("\n");
}

/** Where an answer came from, when it did not come from this machine: the field `sent_to` of its message, or the event `sent`. */
export type SentTo = { id: string; place: Place; service: string; model: string; host: string };

/** The address of the line of a send in the Log. */
export const sendAddress = (id: string): string => "#/journal/sends/" + encodeURIComponent(id);
