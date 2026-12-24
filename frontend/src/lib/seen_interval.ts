/** `setInterval` that skips its turn while nobody sees the page: a tab left in the background asked the card, the disks and the engine for news all day.
 *  What must be known in the background (a turn that ends: the mark on the tab) keeps the plain one. Stopped by `clearInterval`. */
export function seenInterval(action: () => void, ms: number): ReturnType<typeof setInterval> {
  return setInterval(() => {
    if (!document.hidden) action();
  }, ms);
}
