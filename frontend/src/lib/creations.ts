// The creations of a conversation (ADR 0062): what the page knows of them. The server keeps them with their versions (src/lutin/creations.py); the
// text goes to a view of its own kind (components/CreationPanel.svelte). Tested in creations.test.ts.
import type { IconName } from "../components/Icon.svelte";
import { api, ApiError } from "./api";
import type { Block } from "./turn";

export type CreationKind = "document" | "page" | "diagram" | "code";
export interface CreationVersion {
  n: number;
  author: "lutin" | "person";
  request: string;
  created: string;
  size: number;
}
export interface CreationEntry {
  id: string;
  conversation: string;
  kind: CreationKind;
  language: string;
  title: string;
  created: string;
  updated: string;
  version: number;
}
export interface Creation extends CreationEntry {
  content: string;
  versions: CreationVersion[];
  /** The deep research it is the report of, "" for any other. */
  research: string;
}

export const KIND_ICON: Record<CreationKind, IconName> = { document: "text", page: "web", diagram: "git", code: "code" };

/** The creation a call of the tool made or changed, from what the tool answered; null when it failed or only read it. */
export function madeBy(block: Block): { id: string; title: string; version: number } | null {
  if (block.kind !== "tool" || !["creation", "creer_document"].includes(block.name) || !block.result) return null;
  const found = /^creation:([0-9a-f]{8}) [«“] ?(.*?) ?[»”], version (\d+)/.exec(block.result);
  return found ? { id: found[1], title: found[2], version: Number(found[3]) } : null;
}

/** What a code block becomes when it is opened beside. */
export function kindOfCode(language: string, text: string): { kind: CreationKind; language: string } {
  const name = language.toLowerCase();
  if (name === "mermaid") return { kind: "diagram", language: "" };
  if (name === "html" || (name === "" && /^\s*<!doctype html/i.test(text)) || name === "svg") return { kind: "page", language: "" };
  if (name === "markdown" || name === "md") return { kind: "document", language: "" };
  return { kind: "code", language: /^[\w+#.-]{0,24}$/.test(name) ? name : "" };
}

/** A block worth a place of its own: something to look at, or too long to read in the thread. */
export const worthOpening = (language: string, text: string): boolean => kindOfCode(language, text).kind !== "code" || text.split("\n").length >= 12;

/** A title for what is opened from an answer: its first heading, the title of the page, the name of a function, or its first words. */
export function titleOf(kind: CreationKind, text: string, fallback: string): string {
  const found =
    kind === "page"
      ? /<title[^>]*>([^<]+)<\/title>/i.exec(text)?.[1] ?? /<h1[^>]*>([^<]+)<\/h1>/i.exec(text)?.[1]
      : kind === "document"
        ? (/^#{1,3}\s+(.+)$/m.exec(text)?.[1] ?? text.split("\n").find((line) => line.trim()))
        : kind === "code"
          ? /(?:function|def|class|fn|func|interface|struct)\s+(\w+)/.exec(text)?.[1]
          : undefined;
  const clean = (found ?? "").replace(/[*_`#[\]]/g, "").replace(/\s+/g, " ").trim();
  return clean ? (clean.length > 70 ? clean.slice(0, 69).trimEnd() + "…" : clean) : fallback;
}

const LINES_MAX = 4000;

/** The lines added and removed between two versions, as a unified diff with three lines around each change ("" when nothing changed).
 *  Two texts too long to compare line by line are given whole, one after the other. */
export function unified(before: string, after: string, around = 3): string {
  if (before === after) return "";
  const [a, b] = [before.split("\n"), after.split("\n")];
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let end = 0;
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end += 1;
  const [left, right] = [a.slice(start, a.length - end), b.slice(start, b.length - end)];
  type Line = { sign: " " | "-" | "+"; text: string };
  const lines: Line[] = a.slice(0, start).map((text) => ({ sign: " ", text }));
  if (left.length * right.length > LINES_MAX * LINES_MAX / 4) {
    lines.push(...left.map((text): Line => ({ sign: "-", text })), ...right.map((text): Line => ({ sign: "+", text })));
  } else {
    // the longest common lines, from the end
    const width = right.length + 1;
    const table = new Uint16Array((left.length + 1) * width);
    for (let i = left.length - 1; i >= 0; i -= 1) {
      for (let j = right.length - 1; j >= 0; j -= 1) {
        table[i * width + j] = left[i] === right[j] ? table[(i + 1) * width + j + 1] + 1 : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
      }
    }
    let [i, j] = [0, 0];
    while (i < left.length || j < right.length) {
      if (i < left.length && j < right.length && left[i] === right[j]) lines.push({ sign: " ", text: left[(i++, j++, i - 1)] });
      else if (j >= right.length || (i < left.length && table[(i + 1) * width + j] >= table[i * width + j + 1])) lines.push({ sign: "-", text: left[i++] });
      else lines.push({ sign: "+", text: right[j++] });
    }
  }
  lines.push(...a.slice(a.length - end).map((text): Line => ({ sign: " ", text })));
  const near = lines.map((_, at) => lines.slice(Math.max(0, at - around), at + around + 1).some((line) => line.sign !== " "));
  const out: string[] = [];
  let [from, to, open] = [1, 1, false];
  for (const [at, line] of lines.entries()) {
    if (near[at]) {
      if (!open) out.push(`@@ -${from} +${to} @@`);
      out.push(line.sign + line.text);
    }
    open = near[at];
    if (line.sign !== "+") from += 1;
    if (line.sign !== "-") to += 1;
  }
  return out.join("\n");
}

/** A passage that holds one mark of a pair (« ** », « * », « ~~ », « ` ») takes the other one too: replaced without it, the text would keep a mark
 *  alone and lose its look. The pairs are looked for in the paragraphs the passage is in. */
function withMarks(source: string, from: number, to: number): { from: number; to: number } {
  const start = source.lastIndexOf("\n\n", from) + 1;
  const after = source.indexOf("\n\n", to);
  const open: Record<string, number> = {};
  const wide = { from, to };
  for (const mark of source.slice(start, after < 0 ? source.length : after).matchAll(/\*\*|~~|`+|\*(?![ \t])|(?<=\S)\*/g)) {
    const [name, at] = [mark[0], start + mark.index];
    if (!(name in open)) {
      open[name] = at;
      continue;
    }
    const [first, last] = [open[name], at + name.length];
    delete open[name];
    const inside = (place: number): boolean => place >= from && place < to;
    if (inside(first) !== inside(at)) {
      wide.from = Math.min(wide.from, first);
      wide.to = Math.max(wide.to, last);
    }
  }
  return wide;
}

/** Where a text selected in the drawn document is in its Markdown: the exact place, or the one it has once the marks (« ** », « # », « - »…) are
 *  set aside. Null when it is not there, or more than once: the person then selects in the text itself. */
export function locate(source: string, selected: string): { from: number; to: number } | null {
  const wanted = selected.trim();
  if (wanted.length < 2) return null;
  const exact = source.indexOf(wanted);
  if (exact >= 0 && source.indexOf(wanted, exact + 1) < 0) return withMarks(source, exact, exact + wanted.length);
  if (exact >= 0) return null;
  const at: number[] = [];
  let plain = "";
  const keep = (character: string, index: number): void => {
    plain += character;
    at.push(index);
  };
  let atStart = true; // only spaces since the start of the line
  for (let i = 0; i < source.length; i += 1) {
    const character = source[i];
    const opens = atStart;
    atStart = character === "\n" || (atStart && (character === " " || character === "\t"));
    if (/\s/.test(character)) {
      if (plain && !plain.endsWith(" ")) keep(" ", i);
      continue;
    }
    if ("*_`~|".includes(character)) continue;
    if (opens) {
      const mark = /^(?:#{1,6}|[-+>]|\d{1,3}[.)])(?=\s)/.exec(source.slice(i, i + 8)); // the mark of a heading, a list, a quote
      if (mark) {
        i += mark[0].length - 1;
        continue;
      }
    }
    if (character === "[" || (character === "]" && source[i + 1] === "(")) {
      if (character === "]") i = Math.max(i, source.indexOf(")", i));
      continue;
    }
    keep(character, i);
  }
  const needle = wanted.replace(/[*_`~|[\]]/g, "").replace(/\s+/g, " ");
  const found = plain.indexOf(needle);
  if (!needle || found < 0 || plain.indexOf(needle, found + 1) >= 0) return null;
  return withMarks(source, at[found], at[found + needle.length - 1] + 1);
}

/** Writes a version by the person, from version `base`. When a newer one exists, it goes after it, and `after` is the number of that newer one. */
export async function saved(path: string, content: string, base: number): Promise<{ made: Creation; after: number }> {
  try {
    return { made: await api<Creation>("PATCH", path, { content, base }), after: 0 };
  } catch (cause) {
    if (!(cause instanceof ApiError && cause.code === "changed")) throw cause;
    const latest = (await api<Creation>("GET", path)).version;
    return { made: await api<Creation>("PATCH", path, { content, base: latest }), after: latest };
  }
}

/** A proposal in the place of the passage, or null when the text changed under it. */
export function placed(content: string, passage: { from: number; to: number; text: string }, proposal: string): string | null {
  return content.slice(passage.from, passage.to) === passage.text ? content.slice(0, passage.from) + proposal + content.slice(passage.to) : null;
}
