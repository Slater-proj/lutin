// The list of the « / » commands from the keyboard, while the focus stays in the field: the arrows move in it, Tab writes the command, Enter writes it or, when
// it takes nothing after its name, runs it at once, Escape closes it. The decision is a pure function, tested in slash_list.test.ts.
import { plainName, suggest, type Suggestion } from "./slash";

export type ListKey = { kind: "move"; at: number } | { kind: "pick"; run: boolean } | { kind: "close" } | null;

/** What a key does to the open list: `at` is the marked line, `typed` what is written after « / », `moved` whether the person chose the line with the arrows. */
export function listKey(key: string, list: readonly Suggestion[], at: number, typed: string, moved: boolean): ListKey {
  if (!list.length) return null;
  if (key === "ArrowDown") return { kind: "move", at: (at + 1) % list.length };
  if (key === "ArrowUp") return { kind: "move", at: (at - 1 + list.length) % list.length };
  if (key === "Escape") return { kind: "close" };
  if (key === "Tab") return { kind: "pick", run: false };
  if (key !== "Enter") return null;
  // the name is written whole: Enter sends it as it is (« /model » alone says which one is used), even when it could take an argument
  if (!moved && plainName(typed) === plainName(list[at].name)) return null;
  return { kind: "pick", run: list[at].command !== null && !list[at].arg };
}

/** The line marked when the list appears: the command written whole, else the first. */
export function firstLine(list: readonly Suggestion[], typed: string): number {
  return Math.max(0, list.findIndex((entry) => plainName(entry.name) === plainName(typed)));
}

/** What the field holds once a line is chosen: ready for what comes after the name, when something can. */
export function written(entry: Suggestion): string {
  return "/" + entry.name + (entry.arg || entry.command === null ? " " : "");
}

export function createSlashList(options: { draft: () => string; project: () => readonly string[]; lang: "en" | "fr"; write: (text: string) => void }) {
  let closed = $state(""); // the text Escape closed the list on: another letter opens it again
  let chosen = $state<{ draft: string; at: number } | null>(null); // the line the arrows marked, for that text
  const list = $derived(options.draft() && options.draft() === closed ? [] : suggest(options.draft(), options.project(), options.lang));
  const typed = $derived(options.draft().trimStart().slice(1));
  const moved = $derived(chosen !== null && chosen.draft === options.draft() && chosen.at < list.length);
  const at = $derived(moved ? chosen!.at : firstLine(list, typed));

  return {
    get list() { return list; },
    get at() { return at; },
    /** true: the key was for the list. A command to run at once is written in the field and false is returned: Enter goes on and sends it. */
    onKey(event: KeyboardEvent): boolean {
      if (event.isComposing || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return false;
      const does = listKey(event.key, list, at, typed, moved);
      if (!does) return false;
      if (does.kind === "pick" && does.run) {
        options.write(written(list[at]));
        return false;
      }
      event.preventDefault();
      event.stopPropagation();
      if (does.kind === "move") chosen = { draft: options.draft(), at: does.at };
      else if (does.kind === "close") closed = options.draft();
      else options.write(written(list[at]));
      return true;
    },
  };
}
