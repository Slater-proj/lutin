// The picture of a creation on its card (#/creations): what it says, set small, never its source. A page is not run and not even built: its text and two
// of its colours are read here from the first characters, and components/CreationPreview.svelte draws them as plain elements. Nothing written by a model
// becomes markup, a script or an address. Pure functions, tested in creation_preview.test.ts.
import type { CreationKind } from "./creations";
import { parseMarkdown, type Block, type Inline } from "./markdown";

export type PreviewLine =
  | { kind: "title" | "text" | "item" | "quote" | "button" | "field"; text: string }
  | { kind: "tick"; text: string; done: boolean }
  | { kind: "row"; cells: string[] }
  | { kind: "picture" };
export type Tone = "comment" | "string" | "number" | "keyword" | "plain";
export interface Preview {
  lines: PreviewLine[];
  /** A page: the colour of its background, the ink that reads on it and the colour of its buttons. Only « #rrggbb », checked here. */
  paper: { background: string; ink: string; accent: string; onAccent: string } | null;
  /** A diagram: the first boxes, or the slices of a pie with their share. */
  boxes: { label: string; share: number | null }[];
  /** Code: its first lines, cut in coloured pieces. */
  code: { text: string; tone: Tone }[][];
}

const MOST_LINES = 9;
const LONGEST = 160;
const short = (text: string): string => {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > LONGEST ? clean.slice(0, LONGEST - 1).trimEnd() + "…" : clean;
};
const same = (a: string, b: string): boolean => a.trim().toLowerCase() === b.trim().toLowerCase();

/** What the card of a creation shows, from the beginning of its text. `title` is written under the picture: it is not said twice. */
export function previewOf(kind: CreationKind, start: string, title: string): Preview {
  const nothing: Preview = { lines: [], paper: null, boxes: [], code: [] };
  if (kind === "document") return { ...nothing, lines: ofDocument(start, title) };
  if (kind === "page") return { ...nothing, lines: ofPage(start), paper: colours(start) };
  if (kind === "diagram") return { ...nothing, boxes: ofDiagram(start) };
  return { ...nothing, code: ofCode(start) };
}

const words = (nodes: Inline[]): string => nodes.map((node) => ("children" in node ? words(node.children) : node.text)).join("");

function ofDocument(start: string, title: string): PreviewLine[] {
  const out: PreviewLine[] = [];
  const add = (blocks: Block[], as: "text" | "item" | "quote", done?: boolean | null): void => {
    for (const block of blocks) {
      if (out.length >= MOST_LINES) return;
      if (block.kind === "heading") out.push({ kind: "title", text: short(words(block.children)) });
      else if (block.kind === "paragraph") {
        const text = short(words(block.children));
        if (text) out.push(typeof done === "boolean" ? { kind: "tick", text, done } : { kind: as, text });
      } else if (block.kind === "list") block.items.forEach((item, at) => add(item, "item", block.ticks?.[at]));
      else if (block.kind === "quote") add(block.children, "quote");
      else if (block.kind === "table") for (const row of [block.head, ...block.rows].slice(0, 4)) out.push({ kind: "row", cells: row.slice(0, 4).map((cell) => short(words(cell))) });
      else if (block.kind === "code" || block.kind === "math") out.push({ kind: "quote", text: short(block.text) });
    }
  };
  add(parseMarkdown(start), "text");
  const first = out[0];
  if (first && "text" in first && same(first.text, title)) out.shift();
  return out.slice(0, MOST_LINES);
}

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0", eacute: "é", egrave: "è", agrave: "à", ccedil: "ç", laquo: "«", raquo: "»", hellip: "…", mdash: "—", ndash: "–", rarr: "→", copy: "©" };
const decoded = (text: string): string =>
  text.replace(/&(?:#(\d{1,7})|#x([0-9a-f]{1,6})|([a-z]{2,8}));/gi, (whole, decimal: string, hexa: string, name: string) => {
    if (name) return ENTITIES[name] ?? whole;
    const point = decimal ? Number(decimal) : Number.parseInt(hexa, 16);
    return point > 31 && point <= 0x10ffff ? String.fromCodePoint(point) : "";
  });

/** What is never on the screen of a page: its scripts, its styles and its head, even when the text stops before their end. */
const shownPart = (source: string): string =>
  source
    .replace(/<!--[\s\S]*?(?:-->|$)|<![a-z][^>]*(?:>|$)/gi, " ")
    .replace(/<(script|style|template|noscript|title)\b[\s\S]*?(?:<\/\1\s*>|$)/gi, " ")
    .replace(/<(svg|canvas|video|iframe|picture)\b[\s\S]*?(?:<\/\1\s*>|$)/gi, "<img>")
    .replace(/<(?:[/!]?(?:[a-z](?:"[^"]*"|'[^']*'|[^'">])*(?:"[^"]*|'[^']*)?)?)$/i, ""); // the tag the text stops in

/** The name of the element, its attributes, whether it closes. A « < » that opens no element stays text. */
const TAG = /<(\/?)([a-z][a-z0-9-]*)((?:"[^"]*"|'[^']*'|[^'">])*)>/gi;
const INSIDE = new Set(["b", "strong", "i", "em", "span", "small", "code", "u", "s", "sub", "sup", "mark", "abbr", "time", "label", "kbd", "br", "wbr", "a"]);

function ofPage(source: string): PreviewLine[] {
  const page = shownPart(source);
  const out: PreviewLine[] = [];
  let cells: string[] | null = null;
  let as: "title" | "text" | "item" | "quote" | "button" = "text";
  let text = "";
  const flush = (): void => {
    const said = short(decoded(text));
    text = "";
    if (!said) return;
    if (cells) cells.push(said);
    else out.push({ kind: as, text: said });
  };
  let from = 0;
  for (const tag of page.matchAll(TAG)) {
    text += page.slice(from, tag.index);
    from = tag.index + tag[0].length;
    const [name, closes] = [tag[2].toLowerCase(), tag[1] === "/"];
    const button = name === "button" || (name === "a" && /\b(?:btn|button|cta)\b/i.test(tag[3]));
    if (INSIDE.has(name) && !button && !(name === "a" && as === "button")) {
      if (name === "br") text += " ";
      continue;
    }
    flush();
    if (name === "tr") {
      if (closes && cells?.length) out.push({ kind: "row", cells: cells.slice(0, 4) });
      cells = closes ? null : [];
    } else if (name === "table" && closes) cells = null;
    if (!closes && name === "img") out.push({ kind: "picture" });
    if (!closes && (name === "input" || name === "textarea") && !/type\s*=\s*["']?(?:hidden|checkbox|radio|submit)/i.test(tag[3])) out.push({ kind: "field", text: short(decoded(/placeholder\s*=\s*(?:"([^"]*)"|'([^']*)')/i.exec(tag[3])?.slice(1).find(Boolean) ?? "")) });
    as = closes ? "text" : button ? "button" : /^h[1-4]$/.test(name) ? "title" : name === "li" ? "item" : name === "blockquote" ? "quote" : "text";
    if (out.length >= MOST_LINES) return out.slice(0, MOST_LINES);
  }
  text += page.slice(from);
  flush();
  return out.slice(0, MOST_LINES);
}

/** « #abc », « #aabbcc », « white » as « #rrggbb », or null for anything else. */
function hex(value: string): string | null {
  const name = value.trim().toLowerCase();
  if (name === "white") return "#ffffff";
  if (name === "black") return "#000000";
  const found = /^#([0-9a-f]{3}|[0-9a-f]{6})(?:[0-9a-f]{2})?$/.exec(name)?.[1];
  if (!found) return null;
  return "#" + (found.length === 3 ? [...found].map((digit) => digit + digit).join("") : found);
}

/** Black or white, whichever reads better on this colour (WCAG 2.2). */
export function inkOn(background: string): string {
  const [r, g, b] = [1, 3, 5].map((at) => Number.parseInt(background.slice(at, at + 2), 16) / 255).map((part) => (part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4));
  const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return 1.05 / (light + 0.05) >= (light + 0.05) / 0.05 ? "#ffffff" : "#000000";
}

function colours(source: string): Preview["paper"] {
  const css = [...source.matchAll(/<style\b[^>]*>([\s\S]*?)(?:<\/style\s*>|$)/gi)].map((found) => found[1]).join("\n").replace(/\/\*[\s\S]*?\*\//g, "");
  const names = new Map([...css.matchAll(/(--[\w-]+)\s*:\s*([^;}]+)/g)].map((found) => [found[1], found[2]] as const).reverse());
  /** The first plain colour of a value: itself, what its variable holds, or the first of a gradient. */
  const plain = (value: string, depth = 0): string | null => {
    const variable = /var\(\s*(--[\w-]+)/.exec(value)?.[1];
    if (variable) return depth < 3 && names.has(variable) ? plain(names.get(variable)!, depth + 1) : null;
    return hex(value.split(/\s+/)[0]) ?? hex(/#[0-9a-f]{3,8}\b/i.exec(value)?.[0] ?? "");
  };
  const background = (selector: RegExp): string | null => {
    for (const rule of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (!selector.test(rule[1].trim())) continue;
      const found = /(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)/i.exec(rule[2]);
      const colour = found && plain(found[1]);
      if (colour) return colour;
    }
    return null;
  };
  const paper = background(/(?:^|[\s,])(?:body|html|:root)\s*(?:,|$)/);
  const accent = background(/(?:^|[\s,])(?:button|\.btn|\.button|\.cta|a\.btn|header|\.hero)\s*(?:,|$)/);
  if (!paper && !accent) return null;
  const sheet = paper ?? "#ffffff";
  const lead = accent && accent !== sheet ? accent : inkOn(sheet);
  return { background: sheet, ink: inkOn(sheet), accent: lead, onAccent: inkOn(lead) };
}

const MOST_BOXES = 5;

function ofDiagram(source: string): Preview["boxes"] {
  const lines = source.split("\n").map((line) => line.trim()).filter((line) => line && !line.startsWith("%%") && line !== "---");
  const type = lines[0]?.split(/\s/)[0].toLowerCase() ?? "";
  if (type === "pie") {
    const slices = lines.flatMap((line) => {
      const found = /^"([^"]+)"\s*:\s*([\d.]+)/.exec(line);
      return found ? [{ label: short(found[1]), value: Number(found[2]) }] : [];
    });
    const total = slices.reduce((sum, slice) => sum + slice.value, 0);
    return slices.slice(0, MOST_BOXES).map((slice) => ({ label: slice.label, share: total > 0 ? slice.value / total : 0 }));
  }
  const labels = new Map<string, string>(); // by the name of the box: named once, reused by its links
  const add = (name: string, label = ""): void => void (labels.has(name) && !label ? 0 : labels.set(name, short(label || labels.get(name) || name)));
  for (const line of lines.slice(1)) {
    if (/^(?:style|class|classDef|linkStyle|click|subgraph|end|direction|title|section|dateFormat|axisFormat|autonumber|note|loop|alt|else|opt)\b/i.test(line)) continue;
    const actor = /^(?:participant|actor)\s+(\S+)(?:\s+as\s+(.+))?$/i.exec(line);
    if (actor) add(actor[1], actor[2]);
    else if (type === "mindmap" || type === "timeline" || type === "gantt") add(line, line.replace(/^\w*\(\((.+)\)\)$|^\w*[[({]+(.+?)[\])}]+$/, "$1$2").split(":")[0]);
    else {
      const bare = line.replace(/\|[^|]*\|/g, " ").replace(/(?:^|\s)--\s[^->]+(?=--)/g, " "); // what is written on a link is not a box
      const parts = type === "sequencediagram" ? bare.split(":")[0] : bare;
      for (const box of parts.matchAll(/([\p{L}\p{N}_]+)(?:\s*(?:\[+|\(+|\{+|>)\s*["/\\]?([^\])}"]+?)["/\\]?\s*(?:\]+|\)+|\}+))?/gu)) if (!/^(?:x|o)$/.test(box[1]) || box[2]) add(box[1], box[2]);
    }
    if (labels.size >= MOST_BOXES) break;
  }
  return [...labels.values()].slice(0, MOST_BOXES).map((label) => ({ label, share: null }));
}

const KEYWORDS = new Set(
  "as async await break case catch class const continue def default do elif else enum except export extends false finally fn for from func function if impl import in interface is lambda let match mut namespace new nil none not null or and package pass private public raise return self static struct super switch this throw true try type undefined use using var void while with yield begin end echo then fi done select where insert update delete create table".split(" "),
);
const PIECE = /(#(?![0-9a-f]{3,8}\b).*|\/\/.*|\/\*.*?(?:\*\/|$)|--\s.*)|("(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?|`(?:[^`\\]|\\.)*`?)|(\b\d[\d_.]*\b)|([A-Za-z_]\w*)/g;

function ofCode(source: string): Preview["code"] {
  return source.replace(/\t/g, "  ").split("\n").slice(0, 11).map((line) => {
    const pieces: { text: string; tone: Tone }[] = [];
    const put = (text: string, tone: Tone): void => {
      const last = pieces.at(-1);
      if (last?.tone === tone) last.text += text;
      else if (text) pieces.push({ text, tone });
    };
    const cut = line.slice(0, 90);
    let from = 0;
    for (const found of cut.matchAll(PIECE)) {
      put(cut.slice(from, found.index), "plain");
      put(found[0], found[1] ? "comment" : found[2] ? "string" : found[3] ? "number" : KEYWORDS.has(found[4].toLowerCase()) ? "keyword" : "plain");
      from = found.index + found[0].length;
    }
    put(cut.slice(from), "plain");
    return pieces;
  });
}
