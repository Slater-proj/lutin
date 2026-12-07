import { describe, expect, it } from "vitest";

/** Svelte drops the whitespace at the start of a block: `{#if x} · {y}` shows « ·y » glued to what comes before. 2.0.0rc1
 * showed « 07:45· prochaine » and « Erreur (dependency).what is missing ». A space that must show is written `{" "}`. */
const BLOCK_START = /\{(?:#if|:else(?: if)?|#each|:then|#key)\b[^}]*\} (?=\S)/g;

const SOURCES: Record<string, string> = import.meta.glob("../**/*.svelte", { query: "?raw", import: "default", eager: true });

describe("spaces in the templates", () => {
  it("reads the components", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(50);
  });

  it("no block starts with a space that Svelte would drop", () => {
    const found: string[] = [];
    for (const [file, source] of Object.entries(SOURCES)) {
      source.split("\n").forEach((line: string, index: number) => {
        if (line.trimStart().startsWith("<!--")) return;
        for (const match of line.matchAll(BLOCK_START)) found.push(`${file}:${index + 1}: ${match[0]}`);
      });
    }
    expect(found).toEqual([]);
  });
});
