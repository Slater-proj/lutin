// ↑ in an empty message box brings back what the person sent before, ↓ goes forward again (as a terminal does).
import type { StoredMessage } from "./types";

const LIMIT = 50;

/** What was sent in the open conversation, oldest first: the messages the conversation stores, then what only this page knows (a « / » command is
 * never stored). The same text twice in a row is one entry. */
export function sentHistory(stored: readonly StoredMessage[], local: readonly string[]): string[] {
  const texts = stored.filter((message) => message.role === "user" && typeof message.content === "string").map((message) => (message.content ?? "").trim());
  const known = new Set(texts);
  const all = [...texts, ...local.filter((text) => !known.has(text))].filter((text) => text !== "");
  return all.filter((text, index) => text !== all[index - 1]).slice(-LIMIT);
}

/** Keys that move in the field or change a modifier: they do not leave the recall (any other key edits the text). */
const NAVIGATION = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown", "Shift", "Control", "Alt", "Meta", "CapsLock"]);

export function leavesRecall(key: string): boolean {
  return !NAVIGATION.has(key);
}

export interface Field {
  value: string;
  start: number; // the selection of the field
  end: number;
}

/** Does the arrow belong to the recall, rather than to the field? Always in an empty box. Inside a recalled message (it may have several lines) only
 * once the caret is on its first line for ↑, on its last line for ↓: before that the arrow moves the caret. A box with text of the person's own keeps it. */
export function takesArrow(key: string, modified: boolean, field: Field, recalling: boolean, count: number): boolean {
  if (modified || count === 0) return false;
  if (key === "ArrowUp") {
    if (field.value === "") return true;
    return recalling && field.start === field.end && !field.value.slice(0, field.start).includes("\n");
  }
  if (key === "ArrowDown") {
    return recalling && field.start === field.end && !field.value.slice(field.end).includes("\n");
  }
  return false;
}
