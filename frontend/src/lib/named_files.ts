// The files an answer names (the project's own, on this machine), made links that open them: `[page](file:///…)`, `[page](game/index.html)`, or
// `game/index.html` between backquotes when a tool of the conversation read or wrote it. The server looks for the file in the folder of the
// conversation and opens nothing else (POST /conversations/{id}/open-named). Pure functions, tested in named_files.test.ts.
import type { Block } from "./turn";

const KNOWN = /\.(?:html?|pdf|md|txt|csv|json|xml|ya?ml|toml|docx?|xlsx?|pptx?|od[tsp]|rtf|png|jpe?g|gif|webp|svg|mp4|webm|mov|mkv|wav|mp3|flac|ogg|m4a|zip|m?js|ts|css|svelte|vue|py|java|c|h|cpp|cs|go|rs|rb|php|sh|bat|ps1|sql|ini|cfg|log)$/i;

/** The path a link of an answer gives when it names a file and not a page of the web, else "". */
export function fileOfLink(href: string): string {
  if (/^file:/i.test(href)) return href;
  if (/^[a-z][a-z0-9+.-]+:/i.test(href) || /^(?:\/api\/|\/\/|#)/i.test(href)) return "";
  return KNOWN.test(href.split(/[?#]/)[0]) ? href : "";
}

const plain = (path: string): string => path.replace(/\\/g, "/").replace(/^\.?\//, "");

/** The files the tools of these blocks read or wrote, by path and by name. */
export function filesOf(blocks: Iterable<Block>, into: Set<string> = new Set()): Set<string> {
  const add = (path: unknown): void => {
    if (typeof path !== "string" || !KNOWN.test(path)) return;
    into.add(plain(path));
    into.add(plain(path).split("/").pop() as string);
  };
  for (const block of blocks) {
    if (block.kind !== "tool") continue;
    for (const file of block.produced.files) add(file.path || file.name);
    if (typeof block.result === "string" && /^(?:Erreur|Error)/.test(block.result)) continue;
    if (block.arguments && typeof block.arguments === "object") {
      const given = block.arguments as Record<string, unknown>;
      add(given.chemin ?? given.path);
    }
  }
  return into;
}

/** True when a piece of code of an answer is one of these files. */
export const isNamed = (text: string, files: ReadonlySet<string> | undefined): boolean => !!files?.has(plain(text.trim()));

const WORD = /[^\s"'`«»()[\]{}<>*,;|]+\.[A-Za-z0-9]{1,6}(?![A-Za-z0-9])/g;

/** A sentence cut around the files it names: a model often writes « open game/index.html » without any mark. */
export function cutAtFiles(text: string, files: ReadonlySet<string> | undefined): { text: string; file: boolean }[] {
  const cut: { text: string; file: boolean }[] = [];
  let from = 0;
  for (const found of files?.size ? text.matchAll(WORD) : []) {
    if (!isNamed(found[0], files)) continue;
    if (found.index > from) cut.push({ text: text.slice(from, found.index), file: false });
    cut.push({ text: found[0], file: true });
    from = found.index + found[0].length;
  }
  if (from < text.length || !cut.length) cut.push({ text: text.slice(from), file: false });
  return cut;
}
