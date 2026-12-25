// The width of the panels, kept by the server for each device (GET and PATCH /layout). A device that may not write keeps what it chose while the page is open.
import { api } from "./api";

export type Panel = "list" | "map" | "side" | "creation" | "compare" | "projects";
type Layout = { widths: Partial<Record<Panel, number>>; bounds: Record<string, [number, number]> };

const BOUNDS: Record<Panel, [number, number]> = { list: [200, 480], map: [280, 760], side: [320, 1100], creation: [360, 1600], compare: [480, 2000], projects: [200, 480] };

let widths = $state<Partial<Record<Panel, number>>>({});
let asked = false;
let saving: Promise<unknown> = Promise.resolve();

/** Read once, by the first panel shown; the usual widths until then. */
export function readLayout(): void {
  if (asked) return;
  asked = true;
  api<Layout>("GET", "/layout").then((answer) => (widths = { ...answer.widths, ...widths }), () => undefined);
}

export const widthOf = (panel: Panel): number | undefined => widths[panel];
export const boundsOf = (panel: Panel): [number, number] => BOUNDS[panel];

export function clampWidth(panel: Panel, width: number): number {
  const [low, high] = BOUNDS[panel];
  return Math.round(Math.min(high, Math.max(low, width)));
}

/** While it is dragged: shown, not kept. */
export function showWidth(panel: Panel, width: number): void {
  widths = { ...widths, [panel]: clampWidth(panel, width) };
}

/** Kept for this device; undefined gives the usual width back. */
export function keepWidth(panel: Panel, width: number | undefined): void {
  const kept = width === undefined ? undefined : clampWidth(panel, width);
  widths = { ...widths, [panel]: kept };
  // one after the other: the last width chosen is the one the server ends with
  saving = saving.then(() => api("PATCH", "/layout", { [panel]: kept ?? null })).catch(() => undefined);
}

/** The width as CSS gives it to a grid or a panel: the kept one, else `usual`. */
export const widthCss = (panel: Panel, usual: string): string => (widths[panel] === undefined ? usual : widths[panel] + "px");
