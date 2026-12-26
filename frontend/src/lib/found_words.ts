// The extract of a conversation found by the search. The server puts « » right against each word it found (SQLite, `snippet`); the page draws those words
// highlighted instead. The quotes of a text are something else: they hold a space, or words nobody looked for, and stay. Tested in found_words.test.ts.
import { fold } from "./palette";

export function foundWords(extract: string, asked: string): { text: string; found: boolean }[] {
  const words = fold(asked).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const out: { text: string; found: boolean }[] = [];
  let from = 0;
  for (const mark of extract.matchAll(/«([^\s«»](?:[^«»]*[^\s«»])?)»/g)) {
    if (!words.some((word) => fold(mark[1]).startsWith(word) || word.startsWith(fold(mark[1])))) continue;
    if (mark.index > from) out.push({ text: extract.slice(from, mark.index), found: false });
    out.push({ text: mark[1], found: true });
    from = mark.index + mark[0].length;
  }
  if (from < extract.length) out.push({ text: extract.slice(from), found: false });
  return out;
}
