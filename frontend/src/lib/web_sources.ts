// The web pages an answer rests on. The search and the reading of a page give each page a number for the turn (« [2] Title », src/lutin/web.py),
// the model writes that number after what it takes from the page, and the page shows it as a chip that opens the exact passage.
// Everything here comes from the results already kept in the conversation: nothing is fetched again. Pure functions (web_sources.test.ts).
import type { Block } from "./turn";

export interface WebSource {
  n: number;
  url: string;
  title: string;
  /** What Lutin read of it, word for word: the passages of a search, then the page itself when it was opened. */
  passages: string[];
  /** The summary the search engine gives, and its date: not read by Lutin on the page. */
  summary: string[];
}

const HEAD = /^\[(\d{1,3})\] (.+)$/;
const ADDRESS = /^https?:\/\/\S+$/;
const known = new WeakMap<object, WebSource[]>(); // the blocks of a turn keep their identity: a long result is read once

function ofSearch(result: string): WebSource[] {
  const out: WebSource[] = [];
  const lines = result.split("\n");
  for (let i = 0; i + 1 < lines.length; i += 1) {
    const head = HEAD.exec(lines[i]);
    const url = lines[i + 1].trim();
    if (!head || !lines[i + 1].startsWith("   ") || !ADDRESS.test(url)) continue;
    const source: WebSource = { n: Number(head[1]), url, title: head[2].trim(), passages: [], summary: [] };
    for (i += 2; i < lines.length && lines[i].startsWith("   "); i += 1) {
      const line = lines[i].trim();
      if (line.startsWith("» ")) source.passages.push(...line.slice(2).split(" […] "));
      else if (line) source.summary.push(line);
    }
    i -= 1;
    out.push(source);
  }
  return out;
}

function ofPage(result: string): WebSource[] {
  const lines = result.split("\n");
  const at = lines.slice(0, 4).findIndex((line) => HEAD.test(line) && ADDRESS.test((HEAD.exec(line) as RegExpExecArray)[2]));
  const blank = lines.indexOf("", at);
  if (at < 0 || blank < 0) return [];
  const [, n, url] = HEAD.exec(lines[at]) as RegExpExecArray;
  const title = blank - at > 2 ? lines[at + 1].replace(/^[^:]{1,12}: /, "") : "";
  return [{ n: Number(n), url, title, passages: lines.slice(blank + 1).map((line) => line.trim()).filter(Boolean), summary: [] }];
}

function ofBlock(block: Block): WebSource[] {
  if (block.kind !== "tool" || !block.result || (block.name !== "web_chercher" && block.name !== "web_lire")) return [];
  const read = known.get(block);
  if (read) return read;
  const found = block.name === "web_lire" ? ofPage(block.result) : ofSearch(block.result);
  known.set(block, found);
  return found;
}

/** The numbered pages of one answer. A page found twice keeps one entry, with everything that was read of it. */
export function webSources(blocks: Block[]): Map<number, WebSource> {
  const all = new Map<number, WebSource>();
  for (const block of blocks) {
    for (const source of ofBlock(block)) {
      const before = all.get(source.n);
      if (!before) all.set(source.n, source);
      else {
        all.set(source.n, {
          ...before,
          title: before.title || source.title,
          passages: [...before.passages, ...source.passages.filter((one) => !before.passages.includes(one))],
          summary: before.summary.length ? before.summary : source.summary,
        });
      }
    }
  }
  return all;
}

/** The numbers written in a citation (« [1] », « [1, 3] », « 【2】 », « [^2] »), or null when `text` does not start with one. */
export function citation(text: string): { numbers: number[]; length: number } | null {
  const match = /^(?:\[\^?(\d{1,3}(?:\s*[,;]\s*\d{1,3}){0,9})\](?![(:])|【(\d{1,3})(?:†[^】]*)?】)/.exec(text);
  return match ? { numbers: (match[1] ?? match[2]).split(/[,;]/).map(Number), length: match[0].length } : null;
}

/** The pages an answer cites, in the order of their first citation, and the ones Lutin read that it does not cite. */
export function webCited(blocks: Block[]): { cited: WebSource[]; others: WebSource[] } {
  const all = webSources(blocks);
  if (!all.size) return { cited: [], others: [] };
  const cited: WebSource[] = [];
  for (const block of blocks) {
    if (block.kind !== "text") continue;
    for (const match of block.text.matchAll(/[[【]/g)) {
      for (const n of citation(block.text.slice(match.index, match.index + 60))?.numbers ?? []) {
        const source = all.get(n);
        if (source && !cited.includes(source)) cited.push(source);
      }
    }
  }
  return { cited, others: [...all.values()].filter((source) => source.passages.length && !cited.includes(source)) };
}

const FIGURE = /\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)*/g;
const MOST_FIGURES = 6;
const bareFigure = (figure: string): string => figure.replace(/[ \u00a0\u202f]/g, "").replace(/,/g, ".");
/** « 1 240,50 » is 1240.5, « 03 » is 3. */
const plainFigure = (figure: string): string => bareFigure(figure).replace(/^0+(?=\d)/, "").replace(/^(\d+\.\d*?)0+$/, "$1").replace(/\.$/, "");

/** Every way to write a figure that a text allows: « 3.15.0 » also holds « 3.15 », « 1 240 » also « 240 ». */
function figuresOf(text: string, into: Set<string>): void {
  for (const [figure] of text.matchAll(FIGURE)) {
    const parts = bareFigure(figure).split(".");
    for (const run of figure.split(/\D/)) into.add(run).add(plainFigure(run));
    if (parts.length > 6) continue; // a row of numbers without spaces, not a figure
    parts.forEach((_, at) => {
      const start = parts.slice(0, at + 1);
      into.add(start.join(".")).add(start.join("")).add(plainFigure(start.slice(0, -1).join("") + "." + start[at])); // a version, 1,240 and 1.240,50
    });
  }
}

/** The figures of an answer that rests on web pages and that nothing read in the turn holds, nor what the person wrote: made up, computed or
 *  remembered by the model. Each with the word after it (« 25 octobre »). One digit alone says nothing. Nothing without a page read. */
export function unreadFigures(blocks: Block[], asked: () => string): string[] {
  if (![...webSources(blocks).values()].some((source) => source.passages.length)) return [];
  const known = new Set<string>();
  figuresOf(asked(), known);
  for (const block of blocks) if (block.kind === "tool" && block.result) figuresOf(block.result, known);
  const out: string[] = [];
  for (const block of blocks) {
    if (block.kind !== "text") continue;
    const said = block.text
      .replace(/```[\s\S]*?(?:```|$)|`[^`\n]*`|https?:\/\/\S+/g, " ")
      .replace(/\[\^?\d{1,3}(?:\s*[,;]\s*\d{1,3})*\]|【[^】]*】/g, " ")
      .replace(/^\s*\d{1,3}[.)]\s/gm, " ")
      .replace(/\*\*|__/g, "");
    for (const match of said.matchAll(FIGURE)) {
      const figure = plainFigure(match[0]);
      if (figure.replace(".", "").length < 2 || known.has(figure) || known.has(bareFigure(match[0]).replaceAll(".", ""))) continue;
      const after = /^[ \u00a0\u202f]?(?:%|°\w?|[€$]|\p{L}{1,14}(?!\p{L}))/u.exec(said.slice(match.index + match[0].length));
      const shown = match[0] + (after?.[0] ?? "");
      if (!out.includes(shown)) out.push(shown);
    }
  }
  return out.slice(0, MOST_FIGURES);
}

/** The name of the site, as a person reads it. */
export function siteOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

const fold = (text: string): string => text.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
const words = (text: string): string[] => (fold(text).match(/[\p{L}\p{N}]+/gu) ?? []).filter((word) => /^\p{N}+$/u.test(word) || word.length > 3).map((word) => (/^\p{N}+$/u.test(word) ? word : word.slice(0, 6)));

/** The sentence that ends where a citation stands: what the person wants to check. */
export function sentenceBefore(text: string): string {
  const clean = text.replace(/(?:\s*(?:\[[\d,;\s]+\]|【[^】]*】))+\s*$/, "").trimEnd();
  const parts = clean.split(/(?<=[.!?…])\s+(?=[\p{Lu}\p{N}«“"])/u);
  return (parts[parts.length - 1] ?? "").trim().slice(-400);
}

/** The sentence of the passages closest to what the answer says, by the words and the numbers they share; null when nothing is close enough.
 *  A help for the eye, never a proof: the panel says so. */
export function closest(claim: string, passages: string[]): { passage: number; from: number; to: number } | null {
  const wanted = new Set(words(claim));
  if (wanted.size < 2) return null;
  let best: { passage: number; from: number; to: number } | null = null;
  let top = 0;
  for (const [index, passage] of passages.entries()) {
    let from = 0;
    for (const sentence of passage.split(/(?<=[.!?…]\s)(?=[\p{Lu}\p{N}«“"])/u)) {
      const found = new Set(words(sentence));
      let score = 0;
      for (const word of wanted) if (found.has(word)) score += /^\p{N}/u.test(word) ? 2 : 1;
      const share = score / Math.sqrt(wanted.size * Math.max(4, found.size));
      if (score >= 2 && share > top) {
        top = share;
        best = { passage: index, from, to: from + sentence.trimEnd().length };
      }
      from += sentence.length;
    }
  }
  return top >= 0.3 ? best : null;
}
