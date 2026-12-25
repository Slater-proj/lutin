// What a person grants to one project ahead of time (2.2, ADR 0044): the exact commands that run without asking in its
// main folder, and whether edits there are allowed. The server checks every command again; this only shapes the form.
import { firstCharacters } from "./format";

export type PermissionsView = {
  project: string;
  commands: string[];
  edits: boolean;
  granted: number;
  applies: boolean;
  proposed: string[];
};

export type Choice = { command: string; ticked: boolean };

// what a shell could read as another command, a redirection, an expansion or a pattern (as the server refuses)
const OPERATORS = /[*?;&|<>`\r\n\0]|\$\(/;

/** The commands to tick: the granted ones ticked, then the proposed ones not ticked, each once. */
export function choices(view: PermissionsView): Choice[] {
  const seen = new Set<string>();
  const out: Choice[] = [];
  for (const [list, ticked] of [[view.commands, true], [view.proposed, false]] as const) {
    for (const command of list) {
      if (!seen.has(command)) {
        seen.add(command);
        out.push({ command, ticked });
      }
    }
  }
  return out;
}

/** The command typed, its spaces collapsed, or "" when it cannot be granted (empty, a pattern, a chain). */
export function cleanCommand(text: string): string {
  if (OPERATORS.test(text)) return "";
  return firstCharacters(text.split(/\s+/).filter(Boolean).join(" "), 300);
}

/** The body of `PUT /projects/{id}/permissions`. */
export function body(list: Choice[], edits: boolean): { commands: string[]; edits: boolean } {
  return { commands: list.filter((choice) => choice.ticked).map((choice) => choice.command), edits };
}
