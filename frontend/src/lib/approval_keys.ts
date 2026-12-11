// The approval card answered with the keyboard (2.2 step 6.2, plan §3.8, the maintainer's choice of 2026-12-11): Y or O approves once,
// N refuses, only while the focus is in the card (the card listens, never the page), and never in the first moments after the card appears:
// a key that was meant for the field of the message must not answer a security question. « For this conversation » and « always » stay
// buttons. Pure functions (tested in approval_keys.test.ts).

/** How long a new card ignores the keyboard. */
export const KEY_DELAY_MS = 400;

export interface KeyPress {
  key: string;
  ctrlKey?: boolean;
  altKey?: boolean;
  metaKey?: boolean;
  repeat?: boolean;
  isComposing?: boolean;
}

/** What a key pressed in the card means, `elapsed` milliseconds after the card appeared: approve once, refuse, or nothing. */
export function approvalKey(press: KeyPress, elapsed: number): "approve" | "refuse" | null {
  if (elapsed < KEY_DELAY_MS) return null;
  if (press.ctrlKey || press.altKey || press.metaKey || press.repeat || press.isComposing) return null;
  const key = press.key.toLowerCase();
  if (key === "y" || key === "o") return "approve";
  if (key === "n") return "refuse";
  return null;
}

/** The card takes the focus when it appears unless the person is writing in the field of the message. */
export function takesFocus(draft: string): boolean {
  return draft.trim() === "";
}
