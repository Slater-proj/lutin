// Formulas of an answer: KaTeX (ADR 0058) draws them, fetched with the first one (math_engine.ts, with its style and its fonts). components/Formula.svelte
// shows the source until then, and for good when the formula cannot be read: what KaTeX does not know is never guessed.

/** The formula as an element ready to be put in the page, or null when it cannot be read. */
export type Draw = (source: string, display: boolean) => Element | null;

let ready: Draw | null = null;
let coming: Promise<Draw | null> | null = null;

/** What draws formulas, when it is already here. */
export function mathNow(): Draw | null {
  return ready;
}

/** Fetches what draws formulas. Null when it cannot be had (the server has stopped): the next formula asks again. */
export function loadMath(): Promise<Draw | null> {
  coming ??= import("./math_engine")
    .then(async (engine) => {
      await engine.fonts();
      return (ready = engine.draw);
    })
    .catch(() => {
      coming = null;
      return null;
    });
  return coming;
}
