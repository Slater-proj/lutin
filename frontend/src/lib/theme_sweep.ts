// The theme changes in a circle from where it was chosen (2.2 step 6.4, plan §3.8 point 4). A disc of the new background grows
// from the click (transform), the theme changes under it, then the disc fades (opacity): nothing but transform and opacity moves,
// once, within 320 ms each. With « Animations » reduced or off, or without a place to start from, the theme simply changes.
import { applyTheme, type Theme } from "./theme";

export interface Point {
  x: number;
  y: number;
}

/** The disc that covers the whole window from `from`: its box (a square) and nothing else. */
export function sweepBox(from: Point, width: number, height: number): { left: number; top: number; size: number } {
  const radius = Math.ceil(Math.max(Math.hypot(from.x, from.y), Math.hypot(width - from.x, from.y), Math.hypot(from.x, height - from.y), Math.hypot(width - from.x, height - from.y)));
  return { left: from.x - radius, top: from.y - radius, size: 2 * radius };
}

/** Where a choice was made: the pointer of a click, else the middle of the control (its card when it is a choice in a label), as
 * when it is chosen with the keyboard. */
export function originOf(event: Event | undefined): Point | null {
  if (!event) return null;
  if (event instanceof MouseEvent && event.detail > 0 && (event.clientX || event.clientY)) return { x: event.clientX, y: event.clientY };
  const target = event.currentTarget instanceof Element ? event.currentTarget : event.target instanceof Element ? event.target : null;
  if (!target) return null;
  const box = (target.closest("label") ?? target).getBoundingClientRect();
  return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
}

/** The background of a theme, read from the tokens: what the disc is filled with. */
function backgroundOf(theme: Theme): string {
  const dark = theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  const probe = document.createElement("div");
  probe.dataset.scheme = dark ? "dark" : "light"; // the tokens declared again under that scheme (styles/tokens.css)
  probe.style.cssText = "position:fixed;width:0;height:0;background:var(--color-bg)";
  document.body.append(probe);
  const colour = getComputedStyle(probe).backgroundColor;
  probe.remove();
  return colour;
}

/** Waits for the end of the disc's animation, or for `most` ms if it never comes (an animation turned off on the way). */
function ended(layer: HTMLElement, most: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, most);
    layer.addEventListener(
      "animationend",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

let wanted: Theme | null = null; // while a disc grows: the last theme asked for, applied when it has grown

/** Applies `theme`, with the disc when « Animations » is full and the choice has a place. A choice made while a disc grows is the
 * one applied: the last click wins. */
export async function sweepTheme(theme: Theme, event?: Event): Promise<void> {
  if (wanted !== null) {
    wanted = theme;
    return;
  }
  const from = originOf(event);
  if (!from || document.documentElement.dataset.motion !== "full") {
    applyTheme(theme);
    return;
  }
  wanted = theme;
  const box = sweepBox(from, window.innerWidth, window.innerHeight);
  const layer = document.createElement("div");
  layer.className = "theme-sweep";
  layer.setAttribute("aria-hidden", "true");
  Object.assign(layer.style, { left: box.left + "px", top: box.top + "px", width: box.size + "px", height: box.size + "px", backgroundColor: backgroundOf(theme) });
  document.body.append(layer);
  try {
    await ended(layer, 400);
    const applied = wanted;
    applyTheme(applied);
    layer.classList.add("fading");
    await ended(layer, 300);
    if (wanted !== applied) applyTheme(wanted);
  } finally {
    layer.remove();
    wanted = null;
  }
}
