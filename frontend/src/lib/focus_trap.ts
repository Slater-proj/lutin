// A modal dialog keeps the keyboard inside it: Tab after its last control goes back to its first, Shift+Tab before its first goes to its last
// (otherwise the focus walks into the page hidden behind the backdrop).

const FOCUSABLE =
  "button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])";

/** Which of `items` takes the focus when Tab (`backwards`: Shift+Tab) would leave them; null when the move stays inside. */
export function wrapTarget<T>(items: readonly T[], active: T | null, backwards: boolean): T | null {
  if (!items.length) return null;
  const at = active === null ? -1 : items.indexOf(active);
  if (at === -1) return backwards ? items[items.length - 1] : items[0];
  if (backwards && at === 0) return items[items.length - 1];
  if (!backwards && at === items.length - 1) return items[0];
  return null;
}

/** Where the keyboard goes when a dialog or a field that held it is gone: to what opened it, else to the first of these places that is still there. Nothing
 *  moves when the focus is already somewhere else (the person clicked there). */
export function giveFocusBack(opener: Element | null, ...places: string[]): void {
  setTimeout(() => {
    if (document.activeElement && document.activeElement !== document.body) return;
    const to = opener instanceof HTMLElement && opener.isConnected && opener !== document.body ? opener : places.map((place) => document.querySelector<HTMLElement>(place)).find((place) => place);
    to?.focus({ preventScroll: true });
  });
}

/** For the keydown of a modal dialog: a Tab that would leave `container` wraps around inside it. */
export function keepFocusInside(container: HTMLElement | null, event: KeyboardEvent): void {
  if (!container || event.key !== "Tab") return;
  const items = [...container.querySelectorAll<HTMLElement>(FOCUSABLE)];
  const target = wrapTarget(items, document.activeElement as HTMLElement | null, event.shiftKey);
  if (target) {
    event.preventDefault();
    target.focus();
  }
}
