<script lang="ts">
  // The menu of an element: opened where the pointer is (right click, long press) or beside the element (Shift+F10, the Menu key, its « … » button).
  // The focus goes back to the element, and what was chosen is done after that: a dialog it opens knows where to give the focus back.
  import { DropdownMenu } from "bits-ui";
  import type { MenuLine } from "./Menu.svelte";
  import MenuLines from "./MenuLines.svelte";
  import type { MenuPlace } from "../lib/menu_place";

  let { place, label, lines, onclose }: { place: MenuPlace; label: string; lines: readonly MenuLine[]; onclose: () => void } = $props();

  let chosen: (() => void) | null = null;
  let open = $state(true);
  // Beside the pointer, where it slides up as a menu of the system does; on a phone there is no room beside: under it.
  const side = innerWidth > 700 ? "right" : "bottom";
  const anchor = $derived({ getBoundingClientRect: () => DOMRect.fromRect({ x: place.x, y: place.y, width: 0, height: 0 }) });

  function closed(event: Event): void {
    event.preventDefault();
    place.from?.focus({ preventScroll: true });
    const act = chosen;
    chosen = null;
    onclose();
    act?.();
  }
</script>

<DropdownMenu.Root bind:open>
  <DropdownMenu.Portal>
    <DropdownMenu.Content class="menu-box" align="start" {side} sideOffset={2} collisionPadding={8} customAnchor={anchor} aria-label={label}
      onCloseAutoFocus={closed} oncontextmenu={(event: MouseEvent) => event.preventDefault()}>
      <p class="menu-heading menu-of">{label}</p>
      <MenuLines {lines} onchoose={(line) => (chosen = () => { line.onselect?.(); if (line.href) location.hash = line.href; })} />
    </DropdownMenu.Content>
  </DropdownMenu.Portal>
</DropdownMenu.Root>

<style>
  :global(.menu-of) {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
