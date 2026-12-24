// The two sides of a unified diff, line in front of line (components/ComparePanel.svelte): what was there on the left, what is there now on the right. In a
// line that was changed rather than replaced, the part that differs is named, so that the eye goes to it.

export interface Side {
  number: number;
  text: string;
  /** Where the part that differs starts and ends in `text`; absent when the whole line was added, removed or left as it was. */
  part?: [number, number];
}

export type Row = { gap: string } | { kind: "same" | "changed" | "added" | "removed"; before: Side | null; after: Side | null };

/** The part of each text that is not common to both, or null when they have too little in common to be the same line changed. */
export function difference(before: string, after: string): { before: [number, number]; after: [number, number] } | null {
  const short = Math.min(before.length, after.length);
  let start = 0;
  while (start < short && before[start] === after[start]) start++;
  let end = 0;
  while (end < short - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  const common = before.slice(0, start).trim().length + before.slice(before.length - end).trim().length;
  if (common < Math.max(before.trim().length, after.trim().length) / 3) return null;
  return { before: [start, before.length - end], after: [start, after.length - end] };
}

export function pairs(diff: string): Row[] {
  const rows: Row[] = [];
  let left = 0;
  let right = 0;
  let inside = false; // the lines before the first « @@ » name the files
  let gone: Side[] = [];
  let come: Side[] = [];

  function flush(): void {
    for (let index = 0; index < Math.max(gone.length, come.length); index++) {
      const before = gone[index] ?? null;
      const after = come[index] ?? null;
      const parts = before && after ? difference(before.text, after.text) : null;
      rows.push({
        kind: before && after ? "changed" : before ? "removed" : "added",
        before: before && parts ? { ...before, part: parts.before } : before,
        after: after && parts ? { ...after, part: parts.after } : after,
      });
    }
    gone = [];
    come = [];
  }

  for (const line of diff.replace(/\n$/, "").split("\n")) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/.exec(line);
    if (hunk) {
      flush();
      left = Number(hunk[1]);
      right = Number(hunk[2]);
      if (inside || left > 1 || right > 1) rows.push({ gap: hunk[3].trim() });
      inside = true;
    } else if (!inside || line.startsWith("\\")) continue; // « \ No newline at end of file »
    else if (line.startsWith("-")) gone.push({ number: left++, text: line.slice(1) });
    else if (line.startsWith("+")) come.push({ number: right++, text: line.slice(1) });
    else if (line && !line.startsWith(" ")) {
      flush();
      rows.push({ gap: line }); // what the server says of a diff too long to be shown whole
    } else {
      flush();
      const text = line.slice(1);
      rows.push({ kind: "same", before: { number: left++, text }, after: { number: right++, text } });
    }
  }
  flush();
  return rows;
}
