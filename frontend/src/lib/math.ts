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

const BUDGET = 8; // milliseconds of drawing in one image of the page: what comes after waits for the next one, and the page stays alive

/** Runs each piece of work at once while the image under way has time left, then in order over the next ones. What it returns gives up the work. */
export function takeTurns(now: () => number, nextImage: (run: () => void) => void): (work: () => void) => () => void {
  const waiting = new Set<() => void>();
  let spent = 0;
  let asked = false;
  const run = (work: () => void): void => {
    const start = now();
    try {
      work();
    } finally {
      spent += now() - start;
    }
  };
  const ask = (): void => {
    if (asked) return;
    asked = true;
    nextImage(() => {
      asked = false;
      spent = 0;
      for (const work of waiting) {
        if (spent >= BUDGET) break;
        waiting.delete(work);
        run(work);
      }
      if (waiting.size) ask();
    });
  };
  return (work) => {
    ask(); // the next image starts a new count
    if (waiting.size || spent >= BUDGET) waiting.add(work);
    else run(work);
    return () => void waiting.delete(work);
  };
}

/** Draws in turn with the other formulas: an answer that brings a hundred of them does not freeze the page. */
export const inTurn = takeTurns(() => performance.now(), (run) => void requestAnimationFrame(run));
