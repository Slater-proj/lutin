// The setting « Animations » (docs/v2/PLAN_2_2.md §3.8): full, reduced, none, or the system's wish. It is kept in this
// browser, like the theme: the same Lutin can be opened on its own screen and through a remote desktop, where every
// moving frame crosses the network, and each place keeps its own choice. The rules are in styles/base.css: the page
// carries data-motion="full|reduced|none" on <html>, and data-hidden while it is out of sight.
export type Motion = "system" | "full" | "reduced" | "none";
export type Effective = Exclude<Motion, "system">;
export const MOTIONS: readonly Motion[] = ["system", "full", "reduced", "none"];

const KEY = "lutin.motion";
const REDUCE = "(prefers-reduced-motion: reduce)";

export function readMotion(): Motion {
  try {
    const stored = localStorage.getItem(KEY);
    return stored === "full" || stored === "reduced" || stored === "none" ? stored : "system";
  } catch {
    return "system"; // storage refused (private window): the system decides
  }
}

/** What the page does for a choice: the system's wish gives « reduced » when it asks for less motion (Windows does in a
 *  remote session), « full » otherwise. */
export function effectiveMotion(choice: Motion, systemReduces: boolean): Effective {
  return choice === "system" ? (systemReduces ? "reduced" : "full") : choice;
}

function systemReduces(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(REDUCE).matches;
}

export function applyMotion(choice: Motion): void {
  document.documentElement.setAttribute("data-motion", effectiveMotion(choice, systemReduces()));
  try {
    if (choice === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, choice);
  } catch {
    // the choice still applies to this page
  }
}

/** Follows the system's wish while the choice is « system », and marks the page hidden while it is out of sight.
 *  Called once, before the application is mounted. */
export function watchMotion(): void {
  const root = document.documentElement;
  const hidden = (): void => {
    if (document.hidden) root.setAttribute("data-hidden", "");
    else root.removeAttribute("data-hidden");
  };
  hidden();
  document.addEventListener("visibilitychange", hidden);
  if (typeof window.matchMedia === "function") {
    window.matchMedia(REDUCE).addEventListener("change", () => {
      if (readMotion() === "system") applyMotion("system");
    });
  }
}
