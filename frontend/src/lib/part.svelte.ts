// The part of a screen named in the address (`#/<area>/<part>`), for the screens made of parts (Sections.svelte). To be called while the screen is set up.
import { pageOf } from "./address";
import { flatten, type MenuGroup } from "./menu_groups";

export function createPart<T extends string>(groups: readonly MenuGroup<T>[]) {
  const ids: readonly T[] = flatten(groups);
  let chosen = $state<T | null>(pageOf(location.hash, ids)); // null: the first one on a wide screen, the list on a phone
  $effect(() => {
    const onHash = (): void => void (chosen = pageOf(location.hash, ids));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
  return {
    ids,
    get chosen() { return chosen; },
    /** The part that is shown: the first one when the address names none. */
    get current(): T { return chosen ?? ids[0]; },
  };
}
