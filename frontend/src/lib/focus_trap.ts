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
