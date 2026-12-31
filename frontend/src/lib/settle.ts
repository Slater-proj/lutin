// A screen is shown once its first data is there, not built under the eyes of the person: its boxes read the server each on their own, and each answer
// used to push down the ones below it (fifteen screens moved that way while they opened). The part stays out of sight until nothing is being read, or for
// SETTLE_MOST_MS at most: past that it is shown as it is, with what its components say while they wait. Only its opacity changes (styles/base.css), so
// the focus, the assistive tools and the size of the page are those of the part from the start.
export const SETTLE_MOST_MS = 350;
const CALM_FRAMES = 2; // an answer often starts the next reading: two frames in a row without any

let reading = 0;

/** Counts a reading of the server until it ends, well or not (lib/api.ts). */
export async function counted<T>(read: () => Promise<T>): Promise<T> {
  reading += 1;
  try {
    return await read();
  } finally {
    reading -= 1;
  }
}

export const readingNow = (): number => reading;

/** The action of the element that holds a part: `use:settle={what names the part}`. Another name is another part, settled again. */
export function settle(node: HTMLElement, part: unknown): { update(next: unknown): void; destroy(): void } {
  let frame = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const stop = (): void => {
    cancelAnimationFrame(frame);
    clearTimeout(timer);
  };
  const show = (): void => {
    stop();
    node.removeAttribute("data-settling");
  };
  const begin = (): void => {
    stop();
    node.setAttribute("data-settling", "");
    timer = setTimeout(show, SETTLE_MOST_MS); // also what shows it in a page out of sight, which draws no frame
    let calm = 0;
    const look = (): void => {
      calm = reading === 0 ? calm + 1 : 0;
      if (calm >= CALM_FRAMES) show();
      else frame = requestAnimationFrame(look);
    };
    frame = requestAnimationFrame(look);
  };

  node.classList.add("settles");
  begin();
  return {
    update(next: unknown): void {
      if (next === part) return;
      part = next;
      begin();
    },
    destroy: stop,
  };
}
