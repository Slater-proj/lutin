// Applies the events of a stream once per frame, not once per event. An answer arrives in many small pieces; drawing each one re-reads the
// whole answer (Markdown, colouring of the code blocks) and the thread, so a long answer slowed down as it grew. Here the pieces that arrive
// between two frames are applied together: the same text on screen, a fraction of the work. A hidden page gets no frames, so a short timer
// applies them too (an approval asked while the person is in another tab must still reach the title of the tab).

export type Batch<T> = {
  /** Keeps an event; it is applied at the next frame. */
  push(event: T): void;
  /** Applies what is kept now (the end of the stream, a stop): nothing stays behind. */
  flush(): void;
};

const HIDDEN_DELAY_MS = 250;

export function batched<T>(apply: (events: T[]) => void): Batch<T> {
  let kept: T[] = [];
  let waiting = false;

  const run = (): void => {
    if (!waiting) return; // the other one of the two (frame, timer) came first
    waiting = false;
    flush();
  };
  const flush = (): void => {
    waiting = false;
    if (kept.length === 0) return;
    const events = kept;
    kept = [];
    apply(events);
  };

  return {
    push(event: T): void {
      kept.push(event);
      if (waiting) return;
      waiting = true;
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
      setTimeout(run, typeof document !== "undefined" && document.hidden ? HIDDEN_DELAY_MS : 1000 / 20);
    },
    flush,
  };
}
