// Models and first launch (2.2 step 6.5, plan §3.8 point 5): the three screens of the welcome, the turns of the download ring, the share
// of the memory gauge and the one celebration of the first answer. Pure functions (tested in first_launch.test.ts).

/** The three screens of the welcome, in order: what Lutin is, what it never does without asking, what comes next. */
export const WELCOME = ["here", "asks", "choose"] as const;
export type WelcomeScreen = (typeof WELCOME)[number];

/** The screen after (`step` 1) or before (`step` -1) `screen`, staying within the three. */
export function welcomeStep(screen: WelcomeScreen, step: 1 | -1): WelcomeScreen {
  const index = Math.min(WELCOME.length - 1, Math.max(0, WELCOME.indexOf(screen) + step));
  return WELCOME[index];
}

/** A share between 0 and 1, or null when it is not known (no total, nothing measured yet). */
export function share(done: number | null | undefined, total: number | null | undefined): number | null {
  if (done == null || !total || total <= 0 || !Number.isFinite(done) || !Number.isFinite(total)) return null;
  return Math.min(1, Math.max(0, done / total));
}

/** The download ring is drawn with two halves that turn (transform only): the angle of the right half, then of the left one. */
export function ringTurns(fraction: number): { right: number; left: number } {
  const turned = Math.min(1, Math.max(0, fraction)) * 360;
  return { right: Math.min(turned, 180), left: Math.max(0, turned - 180) };
}

const CELEBRATED = "lutin.first_answer";

/** Whether the answer that just ended is the first one on this Lutin and has not been celebrated in this browser yet: it was written in
 * the only conversation there is, and that conversation held no answer before it. Read once, kept once. */
export function firstAnswer(conversationsBefore: number, answersBefore: number, storage: Pick<Storage, "getItem"> | null): boolean {
  if (conversationsBefore > 1 || answersBefore > 0) return false;
  try {
    return storage?.getItem(CELEBRATED) !== "1";
  } catch {
    return false; // storage refused: never celebrate twice, so never at all
  }
}

/** Notes that the first answer was celebrated: it never is again in this browser. */
export function celebrated(storage: Pick<Storage, "setItem"> | null): void {
  try {
    storage?.setItem(CELEBRATED, "1");
  } catch {
    // nothing kept: the answers that follow are no longer the first one anyway
  }
}
