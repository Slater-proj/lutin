// An answer turned into what is read aloud: short sentences, without the marks of Markdown. A block of code, a table or a formula is not read letter by
// letter: it is named in two words. Pure functions, tested in spoken_text.test.ts.
import { parseMarkdown, type Block, type Inline } from "./markdown";

export type Skipped = "code" | "table" | "math";
/** The languages told apart here; another one is read as the language of the page. */
export type Spoken = "fr" | "en" | "es" | "de" | "it";

/** Chrome stops by itself in the middle of a long text, and a pause starts again at the beginning of its piece: the pieces stay short. */
const LONGEST = 220;

const COMMON: Record<Spoken, string> = {
  fr: "le la les des une est et dans pour que qui sur avec pas vous tu ce cette sont du au aux ou mais plus par ne se il elle nous",
  en: "the and of to is in that for with you this are not it as be on or have from can will your by an was which",
  es: "el los las una es y en para que con por no se del al como más pero su lo son este esta puede",
  de: "der die das und ist nicht ein eine mit für auf den dem zu von sie wir ich auch als bei oder werden kann",
  it: "il lo gli una è e di che per con non si del della sono come più ma nel questo questa può anche",
};
const WORDS = Object.entries(COMMON).map(([name, words]) => [name as Spoken, new Set(words.split(" "))] as const);

/** The language most of its common words belong to, or `other` when nothing tells. */
export function languageOf(text: string, other: Spoken): Spoken {
  const said = text.toLowerCase().match(/\p{L}+/gu)?.slice(0, 600) ?? [];
  let best = other;
  let most = 0;
  for (const [name, common] of WORDS) {
    const count = said.filter((word) => common.has(word)).length;
    if (count > most || (count === most && name === other && count > 0)) [best, most] = [name, count];
  }
  return most >= 2 ? best : other;
}

function words(parts: Inline[], skipped: (what: Skipped) => string): string {
  return parts
    .map((part) => {
      if (part.kind === "text" || part.kind === "code") return part.text;
      if (part.kind === "math") return ` ${skipped("math")} `;
      return part.kind === "cite" ? "" : words(part.children, skipped); // the number of a source means nothing to the ear
    })
    .join("");
}

function clean(text: string): string {
  return text
    .replace(/https?:\/\/([^\s/)]+)[^\s)]*/g, "$1") // an address: its site alone
    .replace(/[\p{Extended_Pictographic}\u{fe0f}\u{200d}]/gu, "")
    .replace(/\s+/g, " ")
    .replace(/ (?=[.,])/g, "") // what stood there is not read
    .trim();
}

function lines(blocks: Block[], skipped: (what: Skipped) => string): string[] {
  return blocks.flatMap((block): string[] => {
    if (block.kind === "paragraph" || block.kind === "heading") return [words(block.children, skipped)];
    if (block.kind === "list") return block.items.flatMap((item) => lines(item, skipped));
    if (block.kind === "quote") return lines(block.children, skipped);
    return block.kind === "rule" ? [] : [skipped(block.kind)];
  });
}

/** After each full stop followed by a space: « 3.5 » and « lutin.dev » stay whole. */
const sentences = (line: string): string[] => line.split(/(?<=[.!?…](?:\s?["»”)\]])*)\s+(?!["»”)\]])/u);

/** A sentence too long is cut at a comma, else between two words. */
function short(sentence: string): string[] {
  const out: string[] = [];
  let rest = sentence.trim();
  while (rest.length > LONGEST) {
    const room = rest.slice(0, LONGEST);
    const at = Math.max(room.lastIndexOf(", "), room.lastIndexOf("; "), room.lastIndexOf(": "));
    const cut = at > LONGEST / 3 ? at + 1 : room.lastIndexOf(" ") > 0 ? room.lastIndexOf(" ") : LONGEST;
    out.push(rest.slice(0, cut).trim());
    rest = rest.slice(cut).trim();
  }
  return rest ? [...out, rest] : out;
}

/** What is said of an answer, piece by piece, in its order. `skipped`: the words that stand for what is not read. */
export function spoken(markdown: string, skipped: (what: Skipped) => string): string[] {
  const said = lines(parseMarkdown(markdown), skipped).map(clean).filter((line) => /[\p{L}\p{N}]/u.test(line));
  return said.filter((line, i) => line !== said[i - 1]).flatMap((line) => sentences(line).flatMap(short)); // two blocks of code in a row are named once
}
