// The lines of a unified diff and what each one is, for the tint of the added and removed ones (components/Diff.svelte).
export type DiffKind = "add" | "del" | "hunk" | "head" | "";

export function kindOf(line: string): DiffKind {
  if (line.startsWith("+++") || line.startsWith("---")) return "head";
  if (line.startsWith("@@")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "";
}

/** The lines of a diff as a person reads them, without the empty one a final line break would leave. The marks made for programs go: the two headings
 *  that name the file (what shows a diff names it already; kept when there are several files) and the line numbers of a hunk, « ⋯ » between two hunks. */
export function diffLines(text: string): { line: string; kind: DiffKind }[] {
  const raw = text.replace(/\n$/, "").split("\n");
  const heading = (at: number): boolean => raw[at]?.startsWith("--- ") && !!raw[at + 1]?.startsWith("+++ ");
  const several = raw.filter((_, at) => heading(at)).length > 1;
  const shown: { line: string; kind: DiffKind }[] = [];
  for (let at = 0; at < raw.length; at += 1) {
    const line = raw[at];
    if (heading(at)) {
      if (several) shown.push({ line, kind: "head" }, { line: raw[at + 1], kind: "head" });
      at += 1;
    } else if (/^@@ .* @@/.test(line)) {
      if (shown.length && shown[shown.length - 1].kind !== "head") shown.push({ line: "⋯", kind: "hunk" });
    } else {
      shown.push({ line, kind: line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "" });
    }
  }
  return shown;
}
