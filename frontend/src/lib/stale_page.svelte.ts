// A page left open while Lutin restarted: its token belongs to the server of before, so every request is refused (403 `page_token`) until the page is
// loaded again. It loads itself again, once: what is being written in a conversation is kept for the tab (lib/kept_fields.ts). When something else was
// typed, or when the page has just done it, a banner offers the button instead (App.svelte), and nothing is lost nor turns in a circle.
const KEY = "lutin.reloaded-at";
const AGAIN_MS = 60_000;

/** `refused`: the page must be loaded again, and the person decides when. */
export const stalePage = $state({ refused: false });

const holders = new Set<() => boolean>();
/** Says when a screen holds something a reload would lose and that no field shows. Returns what ends it. */
export function holdsUnsaved(check: () => boolean): () => void {
  holders.add(check);
  return () => void holders.delete(check);
}

const typedIn = new WeakSet<Element>();
/** Notes the fields a person has changed. Returns what ends it. */
export function watchTyping(): () => void {
  const note = (event: Event): void => {
    if (event.target instanceof Element) typedIn.add(event.target);
  };
  addEventListener("input", note, true);
  return () => removeEventListener("input", note, true);
}

function somethingTyped(): boolean {
  // the message is kept by the Chat, a search is only typed again
  return [...document.querySelectorAll<HTMLInputElement>("input:not([type=search]), textarea:not(#message), select")].some((field) => typedIn.has(field) && (field.type === "checkbox" || field.type === "radio" || field.value.trim() !== ""));
}

/** Whether the page may load itself again now: not twice within a minute. A tab that cannot remember it does not. */
export function mayReload(storage: Pick<Storage, "getItem" | "setItem"> | null, now: number): boolean {
  try {
    if (!storage || now - Number(storage.getItem(KEY) ?? 0) < AGAIN_MS) return false;
    storage.setItem(KEY, String(now));
    return storage.getItem(KEY) === String(now);
  } catch {
    return false;
  }
}

let reloading = false;
/** The server refused the token of this page. */
export function pageRefused(): void {
  if (reloading || stalePage.refused || typeof document === "undefined") return;
  let storage: Storage | null = null;
  try {
    storage = sessionStorage;
  } catch {
    // blocked: the person reloads
  }
  if (somethingTyped() || [...holders].some((check) => check()) || !mayReload(storage, Date.now())) {
    stalePage.refused = true;
    return;
  }
  reloading = true;
  location.reload();
}
