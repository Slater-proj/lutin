// The sources an answer cites (2.2 step 6.2, plan §3.8): the ids that `carte`, `rappeler`, `lire_source` and `sous_question` give
// (conv:<id>, part:<id>:<n>, file:<path>, the same forms as src/lutin/source_reading.py), shown as chips that open the exact passage in a side
// panel (GET /api/v1/sources). Pure functions: no DOM, no network (tested in sources.test.ts).
import type { Block } from "./turn";
import type { WebSource } from "./web_sources";

export interface SourceRef {
  id: string;
  from?: number; // message positions or file lines, as `lire_source` was called
  to?: number;
  /** A web page the answer rests on (« web:<n> »): what was read of it is in the conversation, nothing is asked again. */
  web?: WebSource;
  /** The sentence of the answer it was opened from. */
  claim?: string;
}

/** A chip or a number of a web page, for the side panel. */
export const webRef = (web: WebSource, claim = ""): SourceRef => ({ id: `web:${web.n}`, web, claim });

/** The tools whose arguments and results name sources. */
export const SOURCE_TOOLS = new Set(["carte", "rappeler", "lire_source", "sous_question"]);
/** The most chips one block shows: a map node may list many conversations. */
export const MAX_CHIPS = 8;

// What the server accepts (source_reading.parse): not glued to a word before it, and the punctuation of a sentence after it is not part of it.
const CANDIDATE = /(?<![\w/:])(?:conv|part|file):(?!\/\/)[^\s,;\]]+/g;
const TRAILING = /[.:!?)»"'`*]+$/;

function valid(id: string): boolean {
  if (id.startsWith("conv:")) return id.length > 5 && !id.slice(5).includes(":");
  if (id.startsWith("part:")) return /^part:[^:\s]+:\d+$/.test(id);
  return id.startsWith("file:") && id.slice(5).trim().length > 0;
}

/** The source ids written in `text`, in order, each once. */
export function sourceIds(text: string): string[] {
  const out: string[] = [];
  for (const match of text.matchAll(CANDIDATE)) {
    const id = match[0].replace(TRAILING, "");
    if (valid(id) && !out.includes(id)) out.push(id);
  }
  return out;
}

/** The sources written in `text`; a file cited with its lines (« file:src/a.py:12-40 », what `rappeler` gives) opens on them. */
export function sourceRefs(text: string): SourceRef[] {
  return sourceIds(text).map((id) => {
    const lines = id.startsWith("file:") ? /^(.+):(\d+)-(\d+)$/.exec(id) : null;
    return lines ? { id: lines[1], from: Number(lines[2]), to: Number(lines[3]) } : { id };
  });
}

const whole = (value: unknown): number | undefined => (typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : typeof value === "string" && /^\d+$/.test(value) ? Number(value) : undefined);

/** The sources a tool card cites: the passage `lire_source` read (with its range), the ids a `sous_question` was given, the ids a result names. */
export function sourcesOfTool(name: string, args: unknown, result: string | null): SourceRef[] {
  if (!SOURCE_TOOLS.has(name)) return [];
  const given = (args && typeof args === "object" ? args : {}) as Record<string, unknown>;
  const refs: SourceRef[] = [];
  const add = (ref: SourceRef): void => {
    if (valid(ref.id) && !refs.some((known) => known.id === ref.id)) refs.push(ref);
  };
  if (name === "lire_source" && typeof given.id === "string") {
    add({ id: given.id.trim(), from: whole(given.debut), to: whole(given.fin) });
  }
  if (name === "sous_question" && Array.isArray(given.ids)) {
    for (const id of given.ids) if (typeof id === "string") add({ id: id.trim() });
  }
  if (name !== "lire_source") for (const ref of sourceRefs(result ?? "")) add(ref);
  return refs.slice(0, MAX_CHIPS);
}

/** The sources the text of an answer cites. */
export function sourcesOfAnswer(blocks: Block[]): SourceRef[] {
  const text = blocks.filter((block) => block.kind === "text").map((block) => (block as { text: string }).text).join("\n");
  return sourceRefs(text)
    .filter((ref, at, all) => all.findIndex((one) => one.id === ref.id) === at)
    .slice(0, MAX_CHIPS);
}

/** The chips of the tool at `index` in one answer: each source is shown once, under the text of the answer when it cites it (what the answer
 *  rests on), else under the first tool that names it. */
export function toolChips(blocks: Block[], index: number): SourceRef[] {
  const seen = new Set(sourcesOfAnswer(blocks).map((ref) => ref.id));
  for (const [at, block] of blocks.entries()) {
    if (block.kind !== "tool") continue;
    const fresh = sourcesOfTool(block.name, block.arguments, block.result).filter((ref) => !seen.has(ref.id));
    if (at === index) return fresh;
    for (const ref of fresh) seen.add(ref.id);
  }
  return [];
}

/** What a chip says: the kind of source and its short name (a conversation id is long and says little). */
export function sourceLabel(id: string): { kind: "conversation" | "part" | "file"; name: string } {
  if (id.startsWith("file:")) {
    const path = id.slice(5);
    return { kind: "file", name: path.split(/[\\/]/).filter(Boolean).pop() ?? path };
  }
  if (id.startsWith("part:")) {
    const [, conversation, part] = id.split(":");
    return { kind: "part", name: conversation.slice(0, 8) + " · " + (Number(part) + 1) };
  }
  return { kind: "conversation", name: id.slice(5, 13) };
}

/** The address that reads the passage, under /api/v1. */
export function sourcePath(ref: SourceRef, conversation: string): string {
  const query = new URLSearchParams({ id: ref.id });
  if (conversation) query.set("conversation", conversation);
  if (ref.from !== undefined) query.set("from", String(ref.from));
  if (ref.to !== undefined) query.set("to", String(ref.to));
  return "/sources?" + query.toString();
}
