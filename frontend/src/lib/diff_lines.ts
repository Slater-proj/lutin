// The lines of a unified diff and what each one is, for the tint of the added and removed ones (components/Diff.svelte).
export type DiffKind = "add" | "del" | "hunk" | "head" | "";

export function kindOf(line: string): DiffKind {
  if (line.startsWith("+++") || line.startsWith("---")) return "head";
  if (line.startsWith("@@")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "";
}

/** The lines of a diff, without the empty one a final line break would leave. */
export function diffLines(text: string): { line: string; kind: DiffKind }[] {
  return text.replace(/\n$/, "").split("\n").map((line) => ({ line, kind: kindOf(line) }));
}
