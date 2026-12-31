// Where the menu of an element opens: at the pointer, or beside the element when the keyboard asked (a menu key gives no useful position).
export type MenuPlace = { x: number; y: number; from: HTMLElement | SVGElement | null };

/** Whether this key asks for the menu of what has the focus: the Menu key, or Shift+F10. */
export function asksMenu(event: { key: string; shiftKey: boolean }): boolean {
  return event.key === "ContextMenu" || (event.shiftKey && event.key === "F10");
}

export function placeAt(event: { clientX: number; clientY: number }, from: MenuPlace["from"]): MenuPlace {
  return { x: event.clientX, y: event.clientY, from };
}

export function placeBeside(element: HTMLElement | SVGElement): MenuPlace {
  const box = element.getBoundingClientRect();
  return { x: box.left + Math.min(box.width, 48) / 2, y: box.bottom, from: element };
}
